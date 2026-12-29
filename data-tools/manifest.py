"""Immutable full targets. No live keys, network writes or edits to native tiles."""
import base64
import gzip
import json
import math
from pathlib import Path
import sys
import re
import shutil

from change_plan import compare, signed_objects
import object_delta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from protocol import ASSET, COMMON, MIB, canonical, check_files, sha, require, manifest, channel, verify_object

CREDITS=[
    '© OpenStreetMap contributors via Geofabrik. https://www.openstreetmap.org/copyright',
    'OSM derivative and joint directory under ODbL 1.0. https://opendatacommons.org/licenses/odbl/1-0/',
    '© Commonwealth of Australia (Geoscience Australia) 2016. TOPO250K Roads 434, WA Track selection, reprojected, rounded and grouped. Historical reference only. https://creativecommons.org/licenses/by/4.0/',
    'Timezone Boundary Builder 2026f, OpenStreetMap contributors, ODbL 1.0. https://github.com/evansiroky/timezone-boundary-builder/releases/tag/2026f',
    'Guide names and links only. Access and road conditions unknown unless separately verified.',
    'Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI)'
]


def graph_details(path, build_id):
    from valhalla import _valhalla as native
    data=path.read_bytes()
    h=native.GraphTileHeader.from_bytes(data)
    offset=h.byte_size()
    require(offset==272 and h.version=='3.9.3' and h.end_offset==len(data)
            and h.graphid==native.GraphId.from_tile_path(str(path))
            and h.build_id==build_id and h.to_bytes()==data[:offset], 'incoherent native tile')
    west,south=native.get_tile_base_lon_lat(h.graphid)
    step=(4.,1.,.25)[h.graphid.level()]
    body=sha(data[offset:])
    # The prefix is copied verbatim from the validated target. Never rewrite,
    # mask, patch or synthesise Valhalla fields. The entire target hash wins.
    return dict(bounds=[west,south,west+step,south+step],
                semantic_sha256=body, native_tile_checksum=h.tile_checksum,
                reuse_body=dict(prefix_b64=base64.b64encode(data[:offset]).decode(),
                                body_sha256=body)),h.dataset_id


def spatial(raw,layer):
    from shapely import from_wkb
    w,s,e,n=180.,90.,-180.,-90.
    for line in raw.splitlines():
        row=json.loads(line)
        if layer=='search':
            y=Y=float(row[1]); x=X=float(row[2])
        else:
            x,X,y,Y=row[:4] if layer=='land' else row[-4:]
            if layer=='land':
                shape=from_wkb(base64.b64decode(row[-1],validate=True))
                require(shape.is_valid and not shape.is_empty,'land geometry')
            else:
                coords=json.loads(row[4])
                require(len(coords)>=(1 if row[1]=='place' else 2) and
                        all(-90<=a<=90 and -180<=b<=180 for a,b in coords),'feature geometry')
        require(-180<=x<=X<=180 and -90<=y<=Y<=90,'component coordinates')
        w,s,e,n=min(w,x),min(s,y),max(e,X),max(n,Y)
    require(w<=e and s<=n,'empty component')
    return [w,s,e,n]


def describe(feed,stage):
    from valhalla import _valhalla as native
    inv=json.loads((feed/'inventory.json').read_bytes())
    check_files(inv['files'])
    tiles=stage/'pack/tiles'
    build=native.compute_tileset_build_id(str(tiles))
    datasets=set()
    index=json.loads((stage/'web/atlas/index.json').read_bytes())
    for name,entry in inv['files'].items():
        layer=name.split('/')[0]
        if layer=='tiles':
            info,dataset=graph_details(stage/'pack'/name,build)
            datasets.add(dataset)
            entry.update(info)
            require(sha((stage/'pack'/name).read_bytes())==entry['raw_sha256'],'staged graph changed')
            continue
        data=gzip.decompress((feed/'objects'/(entry['sha256']+'.gz')).read_bytes())
        require(sha(data)==entry['raw_sha256'],'object changed after restoration')
        if layer=='atlas':
            code=Path(name).stem
            if code in ('overview','index'):
                # Shared files include border spill from the WA extract.
                box=[-180,-90,180,90]
            else:
                south,west,north,east=index['tiles'][code]
                box=[west,south,east,north]
            atlas=json.loads(data)
            if code=='index':
                atlas['groups'].sort(key=lambda g:g['id'])
            elif code=='overview':
                for rows in atlas.values():rows.sort(key=canonical)
            else:
                atlas.sort(key=canonical)
            entry['semantic_sha256']=sha(canonical(atlas))
        else:
            box=spatial(data,layer)
            # regions.py canonicalises rows and sorts them independently of SQLite rowids.
            entry['semantic_sha256']=entry['raw_sha256']
        entry['bounds']=box
    require(len(datasets)==1,'mixed graph datasets')
    inv['graph']=dict(build_id=build,dataset_id=str(datasets.pop()))
    return inv


def envelope(value,sign):
    return canonical(dict(signed=value,signature=base64.b64encode(sign(canonical(value))).decode()))


def watermarks(report):
    sources=report['sources']
    osm,ga=sources['osm'],sources['ga']
    # The tiny pointer includes effective watermarks only. Full provenance is recorded separately.
    from timezones import SOURCE
    require(sources['timezones']==SOURCE,'unverified timezone source')
    return dict(timezones=SOURCE, osm={k:osm[k] for k in ('timestamp','sequence','sha256')},
                ga={k:ga.get(k) for k in ('retrieved','sha256','survey_date','stale')},
                dbca='unknown',main_roads='unknown')


def layout(inv, prev, sources, commit, recipes):
    """Share URL allocation and deduplication between projection and assembly."""
    seq = prev.get('sequence', 0)+1
    prior=signed_objects(prev)
    by_raw={}
    rows={}
    for name,row in sorted(inv['files'].items()):
        rec=dict(row)
        key=rec['raw_sha256']
        existing=prior.get(key) or by_raw.get(key)
        if existing:
            require(existing['raw_size']==rec['raw_size'],'inconsistent size')
            for k in ('sha256','size','url','version'):rec[k]=existing[k]
        else:
            file=rec['sha256']+'.gz'
            shard=len(by_raw)//800+1
            rec.update(url=f'{ASSET}{seq}-{shard}/{file}',version=seq)
            by_raw[key]=rec
        rows[name]=rec
    check_files(rows,seq)
    common=dict(schema='wa-regions-v1',valhalla='3.9.3',sequence=seq,osm=inv['osm'],sources=sources)
    body=dict(common,files=rows,graph=inv['graph'],commit=commit,attribution=CREDITS)
    if recipes:
        body['deltas'] = recipes
    return body, by_raw


def pointer(body, size, digest):
    common = {k: body[k] for k in COMMON}
    return dict(common, manifest_size=size, manifest_url=f"{ASSET}{body['sequence']}/manifest.json",
                manifest_sha256=digest)


def envelope_size(value):
    # A 64-byte Ed25519 signature always takes 88 unescaped Base64 characters.
    return len(canonical(dict(signed=value, signature=''))) + 88


def account_transfer(inv, prev, report, recipes):
    """Count response bodies for an uncached target manifest. No signatures or writes."""
    if not report['changed'] and not report['removed']:
        report['transfer'] = None
        return
    # Fixed-width identifiers give exact encoded lengths before the release commit is known.
    body, _ = layout(inv, prev, watermarks(report), '0'*40, recipes)
    measure_transfer(body, report)


def measure_transfer(body, report):
    target = envelope_size(body)
    channel_bytes = envelope_size(pointer(body, target, '0'*64))
    metadata = target + channel_bytes
    total = metadata + report['payload_bytes']
    report['transfer'] = dict(manifest_bytes=target, channel_bytes=channel_bytes,
        ordinary_bytes=total, delta_bytes=metadata+report['delta_projection']['payload_bytes'],
        fallback_bytes=metadata+report['fallback_payload_bytes'],
        empty_cache_bytes=metadata+report['unique_target_bytes'])
    if target > 8*MIB:
        report['reasons'].append('oversized manifest')
    if channel_bytes > 65536:
        report['reasons'].append('oversized channel')
    if total > 500_000_000:
        report['reasons'].append('over 500 MB including metadata')


def plan(inv,prev,sources,commit,feed,bundle, *, donors=None, expected_deltas=None):
    """Called only by the private release runner after gates and change checks."""
    require(re.fullmatch('[0-9a-f]{40}',commit),'commit required')
    check_files(inv['files'])
    seq=prev.get('sequence',0)+1
    require((donors is None) == (expected_deltas is None),'incomplete delta plan')
    recipes = {}
    if donors is not None:
        # Recompute from authenticated full inputs immediately before assembly.
        # No recipe can replace the ordinary comparison or waive a hold.
        report = compare(prev, inv)
        require(not report['reasons'], 'held delta plan')
        recipes, stats = object_delta.prepare(prev, inv, report, donors, feed)
        require(stats == expected_deltas, 'delta plan changed')
    body, by_raw = layout(inv, prev, sources, commit, recipes)
    (bundle/'objects').mkdir(parents=True)
    for rec in by_raw.values():
        file=rec['sha256']+'.gz'
        src=feed/'objects'/file
        verify_object(src,rec)
        shutil.copyfile(src,bundle/'objects'/file)
    if recipes:
        for recipe in recipes.values():
            patch = recipe['patch']
            file = patch['sha256']+'.gz'
            shutil.copyfile(feed/'objects'/file, bundle/'objects'/file)
            verify_object(bundle/'objects'/file, patch)
    return body


def seal(body,bundle,sign,public):
    seq=body['sequence']
    by_raw={r['sha256']:r for r in body['files'].values() if r['version']==seq}
    recipes=body.get('deltas',{})
    target=envelope(body,sign)
    ptr=envelope(pointer(body,len(target),sha(target)),sign)
    manifest(target,channel(ptr,public),public)
    (bundle/'manifest.json').write_bytes(target)
    (bundle/'channel.json').write_bytes(ptr)
    return dict(sequence=seq,manifest_bytes=len(target),pointer_bytes=len(ptr),
                new_objects=len(by_raw)+len(recipes),
                new_compressed_bytes=(sum(v['size'] for v in by_raw.values())+
                                      sum(r['patch']['size'] for r in recipes.values())))


def assemble(inv,prev,sources,commit,feed,bundle,sign,public, *, donors=None, expected_deltas=None):
    body=plan(inv,prev,sources,commit,feed,bundle,donors=donors,expected_deltas=expected_deltas)
    return seal(body,bundle,sign,public)
