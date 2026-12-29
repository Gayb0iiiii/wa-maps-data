"""Immutable full targets. No live keys, network writes or edits to native tiles."""
import base64
import datetime as dt
import gzip
import json
import math
from pathlib import Path
import sys
import re
import shutil
import tempfile

import atlas_archive
from change_plan import compare, signed_objects
import object_delta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
from protocol import ASSET, COMMON, MIB, Refused, canonical, check_files, sha, require, manifest, channel, verify_object

CREDITS=[
    '© OpenStreetMap contributors via Geofabrik. https://www.openstreetmap.org/copyright',
    'OSM derivative and joint directory under ODbL 1.0. https://opendatacommons.org/licenses/odbl/1-0/',
    '© Commonwealth of Australia (Geoscience Australia) 2016. TOPO250K Roads 434, WA Track selection, reprojected, rounded and grouped. Historical reference only. https://creativecommons.org/licenses/by/4.0/',
    'Geoscape Roads © Geoscape Australia, via Geoscience Australia. https://geoscape.com.au/legal/data-copyright-and-disclaimer/',
    'The Commissioner of Main Roads is the creator and owner of the data and Licenced Material, which is accessed pursuant to a Creative Commons (Attribution) Licence, which has a disclaimer of warranties and limitation of liability.',
    'National Roads, Main Roads WA and additional historical TOPO250K roads selected, reprojected, rounded, matched and indexed. https://creativecommons.org/licenses/by/4.0/',
    'Overture Maps Foundation transportation, TomTom, © OpenStreetMap contributors (ODbL). https://docs.overturemaps.org/attribution/ · Wikidata contributors (CC0).',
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


# Independent signer checks for the reviewed input set. These floors mirror
# track-library/refresh.py without loading any downloader in the signing job.
# A zero revision is an edition without a live revision clock.
TRACK_FLOORS = {
    'NR': (1797481136546, 160000), 'PAVE': (1798045369000, 100),
    'MRWA': (1798492660808, 150000), 'GA_EXTRA': (0, 8000),
    'OV': (0, 32), 'WD': (0, 2),
}


def track_timestamp(value):
    require(isinstance(value, str) and re.fullmatch(
        r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)',
        value), 'invalid track retrieval timestamp')
    try:
        return dt.datetime.fromisoformat(value)
    except ValueError:
        raise Refused('invalid track retrieval timestamp') from None


def check_track_sources(old, extra, *, signed=False):
    """Validate input supplement, audit record or compact signed watermark."""
    previous = old.get('sources', {}).get('tracks')
    if previous is None and extra is None:
        return
    if previous is not None:
        require(type(previous) is dict and type(previous.get('sources')) is dict
                and previous['sources'].keys() == TRACK_FLOORS.keys(), 'invalid prior track sources')
    require(type(extra) is dict and type(extra.get('sources')) is dict
            and extra['sources'].keys() == TRACK_FLOORS.keys(), 'missing track source')
    fields = {'sources', 'sha256', 'stale'}
    if not signed:
        fields.add('retrieved')
    if signed or 'archive' in extra:
        fields.add('archive')
        archive = extra.get('archive')
        require(type(archive) is dict and set(archive) == {'sha256', 'size'}
                and isinstance(archive['sha256'], str) and re.fullmatch('[0-9a-f]{64}', archive['sha256'])
                and type(archive['size']) is int and 0 < archive['size'] <= atlas_archive.MAX_ZIP,
                'invalid track atlas archive')
    require(set(extra) == fields, 'unexpected track watermark fields')
    records = extra['sources']
    pins = json.loads((Path(__file__).resolve().parents[1]/'track-library/snapshot.json').read_bytes())
    latest = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5)
    identity = {}
    stamps = {}
    for code, row in records.items():
        pinned = code in ('OV', 'WD')
        keys = {'retrieved', 'edition', 'objects', 'revision', 'stale', 'sha256'}
        if pinned:
            keys.add('pinned')
        require(type(row) is dict and set(row) == keys, 'invalid track source fields')
        floor, count = TRACK_FLOORS[code]
        revision = row['revision']
        stamps[code] = track_timestamp(row['retrieved'])
        require(type(revision) is int and floor <= revision <= latest.timestamp()*1000
                and (floor > 0 or revision == 0) and stamps[code] <= latest
                and type(row['objects']) is int and count <= row['objects'] < 2**53
                and type(row['stale']) is bool and isinstance(row['edition'], str)
                and row['edition'].strip() and row['edition'].isprintable()
                and isinstance(row['sha256'], str) and re.fullmatch('[0-9a-f]{64}', row['sha256']),
                'invalid track source')
        if pinned:
            require(row['pinned'] is True and not row['stale'] and row['objects'] == count,
                    'invalid pinned track source')
        if revision == floor:
            require(row['sha256'] == pins[code], 'unreviewed track source')
        identity[code] = [row['sha256'], row['edition'], revision, row['objects']]
        if previous is not None:
            prior = previous['sources'][code]
            require(type(prior) is dict and type(prior.get('revision')) is int
                    and {'retrieved', 'sha256', 'objects'} <= prior.keys(), 'invalid prior track source')
            require(revision >= prior['revision'] and stamps[code] >= track_timestamp(prior['retrieved']),
                    'track source rollback')
            if (revision and revision == prior['revision']) or row['sha256'] == prior['sha256']:
                require(row['sha256'] == prior['sha256'] and row['objects'] == prior['objects'],
                        'conflicting track source revision')
    # Match the refresh cache identity exactly, independent of acquisition times.
    require(extra['sha256'] == sha(json.dumps(identity, sort_keys=True).encode()),
            'track generation digest mismatch')
    stamp = max(stamps.values()) if signed else track_timestamp(extra['retrieved'])
    require(extra['stale'] is any(row['stale'] for row in records.values())
            and all(stamps[k] <= stamp if row['stale'] else stamps[k] == stamp
                    for k, row in records.items()), 'inconsistent track freshness')


def verify_track_archive(objects, files, sources):
    """Recreate the exact proposed download before any signing operation."""
    if 'tracks' in sources:
        with tempfile.TemporaryDirectory() as temp:
            rebuilt = atlas_archive.build(objects, files, Path(temp)/'atlas.zip')
        require(rebuilt == sources['tracks']['archive'], 'track atlas archive mismatch')


def watermarks(report):
    sources=report['sources']
    osm,ga=sources['osm'],sources['ga']
    # The pointer includes the effective watermarks, with the aggregate
    # acquisition time recorded separately in the audit.
    result = dict(osm={k:osm[k] for k in ('timestamp','sequence','sha256')},
                ga={k:ga.get(k) for k in ('retrieved','sha256','survey_date','stale')},
                dbca='unknown',main_roads='unknown')
    if 'tracks' in sources:
        extra = sources['tracks']
        require(type(extra) is dict and 'archive' in extra, 'missing track atlas archive')
        check_track_sources({}, extra)
        result['tracks'] = dict(sha256=extra['sha256'], archive=extra['archive'],
                                stale=extra['stale'], sources=extra['sources'])
    return result


def layout(inv, prev, sources, commit, recipes):
    """Share URL allocation and deduplication between projection and assembly."""
    check_track_sources(prev, sources.get('tracks'), signed=True)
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
    # Local assembly only stages new compressed objects. Its feed still has
    # every original, including logical files reused from a prior generation.
    verify_track_archive(feed/'objects', inv['files'], sources)
    return seal(body,bundle,sign,public)
