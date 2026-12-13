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
import protocol


def compare(old, new):
    a, b = old['files'], new['files']
    changes = sorted(k for k, v in b.items() if a.get(k, {}).get('raw_sha256') != v['raw_sha256'])
    removed = sorted(a.keys() - b.keys())
    have = {v['raw_sha256'] for v in a.values()}
    need = {v['raw_sha256']: v['size'] for v in b.values() if v['raw_sha256'] not in have}
    counts = Counter(k.split('/')[0] for k in changes + removed)
    prior = Counter(k.split('/')[0] for k in a)
    reasons = []
    if not a or not b: reasons.append('empty generation')
    if sum(need.values()) > 25 * 1024**2: reasons.append('over 25 MiB')
    if len(changes) + len(removed) > .20 * len(a): reasons.append('statewide component churn')
    for layer, count in counts.items():
        if count > max(5, prior[layer]*.25): reasons.append(layer + ' churn')
    if len(removed) > max(4, len(a)*.01): reasons.append('unexpected deletions')
    return dict(changed=changes, removed=removed, by_layer=dict(counts), reasons=reasons,
                payload_bytes=sum(need.values()), objects=len(need),
                skipped_files=sum(v['raw_sha256'] in have for v in b.values()))


def previous(public=None):
    import requests
    api='https://api.github.com/repos/Gayb0iiiii/wa-maps-data'
    # A transient 404 on latest alone must not reset the release sequence.
    def lookup(path):
        for n in range(3):
            try:
                with requests.Session() as s:
                    s.auth=lambda r:r
                    r=s.get(api+path, timeout=(8,25),allow_redirects=False)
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
        return json.loads((ROOT/'baseline-inventory.json').read_bytes()),None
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
    report=compare(old,inv)
    report['sources']=dict(osm=osm,ga=ga)
    target=work/'restored'
    restore.restore(feed,target)
    qa.validate(target)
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
