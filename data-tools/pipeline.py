"""Single-flight, temporary, read-only build. No signing credentials are used here."""
import argparse
from copy import deepcopy
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import os
import importlib.metadata
from functools import partial
import timezones, turn_probe

import download_ga, upstream, regions, restore, qa

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/'client'))
import protocol, manifest, audit, tracks, migration, object_delta
from graph_build import build_graph, native_executor
from atlas_identity import verified_atlas


from change_plan import compare


def previous(public=None):
    import requests
    api='https://api.github.com/repos/Gayb0iiiii/wa-maps-data'
    # GitHub-hosted runners can share a depleted anonymous REST limit. Scope
    # the ephemeral read-only job token to these fixed API requests only.
    token=os.environ.pop('WA_REPO_METADATA_TOKEN',None)
    meta_headers={'Accept':'application/vnd.github+json'}
    if token:
        meta_headers['Authorization']='Bearer '+token
    # A transient 404 on latest alone must not reset the release sequence.
    def lookup(path):
        for n in range(3):
            try:
                with requests.Session() as s:
                    s.auth=lambda r:r
                    r=s.get(api+path, headers=meta_headers, timeout=(8,25),allow_redirects=False)
                    if r.status_code!=200:raise OSError(f'GitHub read status {r.status_code}')
                    return r.json()
            except (requests.RequestException,OSError,ValueError):
                if n==2:raise
                import time
                time.sleep(2**n)
    repo=lookup('')
    qa.check(repo['id']==1495134299 and repo['full_name']=='Gayb0iiiii/wa-maps-data'
             and repo['visibility']=='public' and not repo['archived'],'repository changed')
    if lookup('/releases?per_page=1')==[]:
        base=json.loads((ROOT/'baseline-inventory.json').read_bytes())
        bodies=json.loads((ROOT/'history/baseline-tile-bodies.json').read_bytes())
        protocol.check_files(base['files'])
        qa.check(set(bodies)=={k[6:] for k in base['files'] if k.startswith('tiles/')},
                 'incomplete starter graph body inventory')
        for path,body in bodies.items():
            qa.check(protocol.HASH.fullmatch(body),'invalid starter graph body hash')
            base['files']['tiles/'+path]['semantic_sha256']=body
        return base,None
    qa.check(public is not None,'Existing releases require a pinned verification key')
    latest=lookup('/releases/latest')
    transport=protocol.HTTP()
    data=transport.fetch(protocol.CHANNEL)
    channel=protocol.channel(data,public)
    qa.check(latest['immutable'] and latest['tag_name']==f"wa-{channel['sequence']}-channel",'latest tag mismatch')
    raw=transport.fetch(channel['manifest_url'],channel['manifest_size'])
    return protocol.manifest(raw,channel,public),protocol.sha(data)


def execute(args, cwd, timeout=1800):
    subprocess.run(list(map(str,args)), cwd=cwd,check=True,timeout=timeout)


def graph_config(tiles, *, timezone):
    import valhalla
    config = deepcopy(valhalla.get_config(tile_dir=str(tiles), tile_extract=''))
    qa.check(config['mjolnir']['tile_dir'] == str(tiles) and config['mjolnir']['tile_extract'] == '',
             'unexpected native graph output path')
    qa.check(timezone.is_absolute() and timezone.is_file() and not timezone.is_symlink()
             and timezone.stat().st_size>0,'missing routing timezones')
    config['mjolnir']['timezone']=str(timezone)
    return protocol.canonical(config)


def build(cache, work, old):
    qa.check(sys.version_info[:2]==(3,12) and importlib.metadata.version('pyvalhalla')=='3.9.3','incompatible runtime')
    qa.check(shutil.disk_usage(work).free>5*1024**3, 'building requires 5 GiB free')
    with tempfile.TemporaryDirectory(dir=work) as probe:
        turn_probe.probe(Path(probe))
    timezone=timezones.prepare(cache,work)
    zone_digest=upstream.sha_file(timezone)
    configure=partial(graph_config,timezone=timezone)
    osm=upstream.run(cache/'osm', predecessor=old['sources']['osm'] if 'sequence' in old else None)
    ga_root,ga=download_ga.refresh(cache/'ga')
    print(json.dumps(dict(osm=osm,ga=ga,timezones=timezones.SOURCE),sort_keys=True),flush=True)
    qa.check(osm['timestamp'][:10]>=old['osm'],'OSM rollback')
    if 'sequence' in old:
        qa.check(osm['timestamp']>=old['sources']['osm']['timestamp'],'source rollback')
    pbf=cache/'osm/wa.osm.pbf'
    execute(['bash',HERE/'core.sh',pbf,osm['timestamp'][:10]],work)
    run_tiles=native_executor(execute)
    config_bytes=build_graph(work,pbf,configure,work/'pack/tiles',run_tiles)
    qa.check(upstream.sha_file(pbf)==osm['sha256'],'base changed during build')
    for part in ('geo','gaids'):
        (work/part).symlink_to(ga_root/part)
    (work/'web').mkdir()
    # Optional baseline bytes are not a new comparison baseline. Verify them
    # against the existing starter inventory or signed predecessor first.
    donors=cache/('sequence-'+str(old['sequence']) if 'sequence' in old else 'starter')
    prior=donors/'atlas'
    atlas_args=[sys.executable,HERE/'catalogue.py','pack/map.db','web/atlas']
    if prior.exists() or prior.is_symlink():
        verified_atlas(prior,old['files'])
        atlas_args.append(prior)
    else:
        prior=None
    execute(atlas_args,work)
    qa.check(download_ga.digest(ga_root)==ga['sha256'],'GA data changed during build')
    feed=work/'feed'
    regions.build(work,feed)
    inv=json.loads((feed/'inventory.json').read_bytes())
    protocol.check_files(inv['files'])
    target=work/'restored'
    restore.restore(feed,target)
    qa.validate(target)
    desc=manifest.describe(feed,target)
    (work/'described.json').write_bytes(protocol.canonical(desc))
    report=compare(old,desc,pack=target/'pack')
    # Measure verified transport separately, retaining the whole-object gate.
    recipes, report['delta_projection'] = object_delta.prepare(old, desc, report, donors, feed)
    report['sources']=dict(osm=osm,ga=ga,timezones=timezones.SOURCE)
    manifest.account_transfer(desc, old, report, recipes)
    report['baseline_sha256']=protocol.sha(protocol.canonical(old))
    report['baseline_sequence']=old.get('sequence')
    if prior is not None:
        verified_atlas(prior,old['files'])
        report['tracks']=tracks.compare(prior,target/'web/atlas')
        starter = 'sequence' not in old
        report['atlas_changes'] = migration.atlas_changes(
            prior, target/'web/atlas', work/'roads' if starter else None)
        if starter:
            report['feature_starter_projection'] = migration.feature_projection(
                feed/'objects', old['files'], desc['files'], report['changed'])
    else:
        report['tracks']='prior atlas unavailable'
        if any(k.startswith('atlas/') for k in report['changed']+report['removed']):
            report['reasons'].append('prior atlas bytes unavailable for identity stabilization')
    if any(k.startswith('tiles/') for k in report['changed']+report['removed']):
        # Build twice from the exact same input. A different graph is never promoted.
        again=work/'repeat'
        build_graph(work,pbf,configure,again,run_tiles,expected_config=config_bytes)
        result=audit.repeat(target/'pack/tiles',again)
        result['config_sha256']=protocol.sha(config_bytes)
        report['repeat']=result
        if result['exact']!=result['total']:
            report['reasons'].append('non-reproducible routing graph')
    import zone_audit
    def control(tiles):
        import valhalla
        cfg=deepcopy(valhalla.get_config(tile_dir=str(tiles),tile_extract=''))
        absent=tiles.parent/'control-no-timezone.sqlite'
        qa.check(not absent.exists() and not absent.is_symlink(),'control file conflict')
        cfg['mjolnir']['timezone']=str(absent)
        return protocol.canonical(cfg)
    ref=work/'control'
    build_graph(work,pbf,control,ref,run_tiles)
    zone_audit.audit(work,ref)
    qa.check(upstream.sha_file(timezone)==zone_digest,'timezone database changed during build')
    qa.check(upstream.sha_file(pbf)==osm['sha256'],'input changed before validation finished')
    execute([sys.executable,HERE/'test_change.py',target,feed/'inventory.json'],work)
    report['inventory_sha256']=upstream.sha_file(feed/'inventory.json')
    return report


@contextmanager
def locked(cache):
    cache=cache.resolve()
    qa.check(not cache.is_relative_to(ROOT),'cache must be outside Git')
    cache.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (cache/'pipeline.lock').open('a') as fp:
        fcntl.flock(fp,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=cache,prefix='build-') as temp:
            yield Path(temp)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--cache',required=True,type=Path)
    cli.add_argument('--public-key',type=Path)
    args=cli.parse_args()
    cache=args.cache.resolve()
    with locked(cache) as work:
        pub=args.public_key.read_bytes() if args.public_key else None
        if pub is None and (ROOT/'publisher.pub.hex').is_file():
            pub=bytes.fromhex((ROOT/'publisher.pub.hex').read_text().strip())
        old,predecessor=previous(pub)
        print('Prior signed release',old.get('sequence','none, comparing to starter baseline'),flush=True)
        if 'sequence' in old:
            from publish import hydrate
            hydrate(cache,old)
        report=build(cache,work,old)
        report['previous_channel_sha256']=predecessor
        summary={k:v for k,v in report.items() if k not in ('changed','removed','sources','component_diagnostics')}
        summary.update(changed_files=len(report['changed']),removed_files=len(report['removed']))
        print(json.dumps(summary,sort_keys=True),flush=True)
        (cache/'report.json').write_text(json.dumps(report,sort_keys=True))
        # Hosted job logs outlive RUNNER_TEMP. Keep per-component evidence without
        # payloads, secrets, or a new artifact-upload dependency.
        for name, detail in report['component_diagnostics'].items():
            if detail['transfer'] != 'local-body':
                print('COMPONENT '+json.dumps(dict(path=name,**detail),sort_keys=True),flush=True)
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as fp:
                fp.write('## Unpublished candidate\n\n' + json.dumps(summary,sort_keys=True)+'\n')
        if report['reasons']:
            raise SystemExit('HOLD — ' + ', '.join(report['reasons']))
        print('Validated in isolation. No publication or device contact.')


if __name__=='__main__':
    main()
