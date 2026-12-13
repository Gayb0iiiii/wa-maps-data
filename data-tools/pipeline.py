"""Single-flight, temporary, read-only build. No signing credentials are used here."""
import argparse
from collections import Counter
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

import download_ga, upstream, regions, restore, qa

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/'client'))
import protocol, manifest, audit, tracks


def compare(old, new):
    a, b = old['files'], new['files']
    changes = sorted(k for k, v in b.items() if a.get(k, {}).get('raw_sha256') != v['raw_sha256'])
    removed = sorted(a.keys() - b.keys())
    have = {v['raw_sha256'] for v in a.values()}
    local = {k for k in changes if k.startswith('tiles/') and 'reuse_body' in b[k]
             and b[k]['reuse_body']['body_sha256']==a.get(k,{}).get('semantic_sha256')}
    need = {v['raw_sha256']:v['size'] for k,v in b.items()
            if k not in local and v['raw_sha256'] not in have}
    relevant = [k for k in changes if k not in local]
    counts = Counter(k.split('/')[0] for k in relevant + removed)
    prior = Counter(k.split('/')[0] for k in a)
    reasons = []
    if not a or not b: reasons.append('empty generation')
    if sum(need.values()) > 25 * 1024**2: reasons.append('over 25 MiB')
    if len(relevant) + len(removed) > .20 * len(a): reasons.append('statewide component churn')
    for layer, count in counts.items():
        if count > max(5, prior[layer]*.25): reasons.append(layer + ' churn')
    if len(removed) > max(4, len(a)*.01): reasons.append('unexpected deletions')
    return dict(changed=changes, removed=removed, by_layer=dict(counts), reasons=reasons,
                payload_bytes=sum(need.values()), objects=len(need), local_tiles=len(local),
                skipped_files=len(b)-len(need), raw_changed=len(changes),
                equivalent=sum(b[k].get('semantic_sha256')==a.get(k,{}).get('semantic_sha256')
                               and 'semantic_sha256' in b[k] for k in changes))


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
        for path,body in bodies.items():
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


def build(cache, work, old):
    qa.check(sys.version_info[:2]==(3,12) and importlib.metadata.version('pyvalhalla')=='3.9.3','incompatible runtime')
    qa.check(shutil.disk_usage(work).free>5*1024**3, 'building requires 5 GiB free')
    osm=upstream.run(cache/'osm')
    ga_root,ga=download_ga.refresh(cache/'ga')
    print(json.dumps(dict(osm=osm,ga=ga),sort_keys=True),flush=True)
    qa.check(osm['timestamp'][:10]>=old['osm'],'OSM rollback')
    if 'sequence' in old:
        qa.check(osm['timestamp']>=old['sources']['osm']['timestamp'],'source rollback')
    pbf=cache/'osm/wa.osm.pbf'
    execute(['bash',HERE/'core.sh',pbf,osm['timestamp'][:10]],work)
    qa.check(upstream.sha_file(pbf)==osm['sha256'],'base changed during build')
    for part in ('geo','gaids'):
        (work/part).symlink_to(ga_root/part)
    (work/'web').mkdir()
    execute([sys.executable,HERE/'catalogue.py','pack/map.db','web/atlas'],work)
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
    report=compare(old,desc)
    report['sources']=dict(osm=osm,ga=ga)
    if 'sequence' in old:
        prior=cache/('sequence-'+str(old['sequence']))/'atlas'
        if prior.is_dir():
            # Verify the historical atlas against the previous signed manifest.
            for k,v in old['files'].items():
                if k.startswith('atlas/'):
                    qa.check(upstream.sha_file(prior/Path(k).name)==v['raw_sha256'],'old atlas cache changed')
            report['tracks']=tracks.compare(prior,target/'web/atlas')
        else:
            report['tracks']='prior atlas unavailable'
    if any(k.startswith('tiles/') for k in report['changed']+report['removed']):
        # Build twice from the exact same input. A different graph is never promoted.
        again=work/'repeat'
        (again/'tiles').mkdir(parents=True)
        config=json.loads((work/'build.json').read_bytes())
        config['mjolnir']['tile_dir']=str(again/'tiles')
        (again/'build.json').write_text(json.dumps(config))
        execute(['valhalla_build_tiles','-c','build.json','-j','1',pbf],again)
        result=audit.repeat(target/'pack/tiles',again/'tiles')
        report['repeat']=result
        if result['exact']!=result['total']:
            report['reasons'].append('non-reproducible routing graph')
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
        report=build(cache,work,old)
        report['previous_channel_sha256']=predecessor
        summary={k:v for k,v in report.items() if k not in ('changed','removed','sources')}
        summary.update(changed_files=len(report['changed']),removed_files=len(report['removed']))
        print(json.dumps(summary,sort_keys=True),flush=True)
        (cache/'report.json').write_text(json.dumps(report,sort_keys=True))
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as fp:
                fp.write('## Unpublished candidate\n\n' + json.dumps(summary,sort_keys=True)+'\n')
        if report['reasons']:
            raise SystemExit('HOLD — ' + ', '.join(report['reasons']))
        print('Validated in isolation. No publication or device contact.')


if __name__=='__main__':
    main()
