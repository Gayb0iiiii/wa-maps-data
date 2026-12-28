"""Separate private publisher. Never invoked by the public Actions validator."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import manifest
import pipeline
import protocol
import publish
from qa import check


def identity():
    def git(*args):
        return subprocess.check_output(['git','-C',str(pipeline.ROOT),*args],text=True).strip()
    check(git('remote','get-url','origin') in ('https://github.com/Gayb0iiiii/wa-maps-data.git',
          'https://github.com/Gayb0iiiii/wa-maps-data'),'unexpected checkout')
    check(not git('status','--porcelain','--untracked-files=normal'),'publish only from a clean checkout')
    return git('rev-parse','HEAD')


def changes_allowed(report):
    check(not report['reasons'],'blocked build: '+', '.join(report['reasons']))
    return bool(report['changed'] or report['removed'])


def watermarks(report):
    sources=report['sources']
    osm,ga=sources['osm'],sources['ga']
    # The tiny pointer includes effective watermarks only. Full provenance is recorded separately.
    return dict(osm={k:osm[k] for k in ('timestamp','sequence','sha256')},
                ga={k:ga.get(k) for k in ('retrieved','sha256','survey_date','stale')},
                dbca='unknown',main_roads='unknown')


def sign_plan(cache,work,commit,public,key_path,old,prev_hash,report):
    if not changes_allowed(report):
        print('No change. No new sequence.')
        return
    check(not key_path.is_symlink() and key_path.is_file() and
          not key_path.resolve().is_relative_to(pipeline.ROOT),'unsafe key location')
    st=key_path.stat()
    check(st.st_uid==os.getuid() and not stat.S_IMODE(st.st_mode)&0o077 and st.st_size==32,
          'expected protected raw signing key')
    key=Ed25519PrivateKey.from_private_bytes(key_path.read_bytes())
    check(key.public_key().public_bytes_raw()==public,'wrong signing key')
    check(identity()==commit,'checkout changed')
    waters=watermarks(report)
    target=json.loads((work/'described.json').read_bytes())
    computed=pipeline.compare(old,target)
    check(all(v==report[k] for k,v in computed.items() if k!='reasons') and not computed['reasons'],'plan changed')
    bundle=work/'bundle'
    donors=cache/('sequence-'+str(old['sequence']) if 'sequence' in old else 'starter')
    result=manifest.assemble(target,old,waters,commit,work/'feed',bundle,key.sign,public,
                             donors=donors,expected_deltas=report['delta_projection'])
    (bundle/'predecessor.json').write_bytes(protocol.canonical({'sha256':prev_hash,'commit':commit}))
    (bundle/'audit.json').write_bytes(protocol.canonical(report))
    shutil.copytree(work/'restored/web/atlas',bundle/'atlas')
    dest=cache/'pending'
    check(not dest.exists(),'unresolved publication')
    bundle.rename(dest)
    protocol.fsync_dir(cache)
    print(json.dumps(result,sort_keys=True))


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=('prepare','publish'))
    cli.add_argument('--cache',required=True,type=Path)
    cli.add_argument('--public-key',required=True,type=Path)
    cli.add_argument('--key-file',type=Path)
    args=cli.parse_args()
    os.umask(0o077)
    public=args.public_key.read_bytes()
    check(len(public)==32,'bad pin')
    commit=identity()
    cache=args.cache.resolve()
    with pipeline.locked(cache) as work:
        check(cache.stat().st_uid==os.getuid() and not cache.stat().st_mode&0o077,'private cache required')
        pending=cache/'pending'
        if args.action=='prepare':
            check(args.key_file and 'WA_PUBLISH_TOKEN' not in os.environ,'prepare without upload credentials')
            check(not pending.exists(),'pending bundle must be reconciled first')
            old,previous=pipeline.previous(public)
            report=pipeline.build(cache,work,old)
            return sign_plan(cache,work,commit,public,args.key_file,old,previous,report)
        check(args.key_file is None,'do not expose signing material to uploader')
        prev=json.loads((pending/'predecessor.json').read_bytes())
        check(commit==prev['commit'],'checkout changed')
        check(changes_allowed(json.loads((pending/'audit.json').read_bytes())),'unchanged')
        pointer=protocol.channel((pending/'channel.json').read_bytes(),public)
        receipt=cache/('sequence-'+str(pointer['sequence']))
        check(not receipt.exists(),'already recorded')
        result=publish.publish(pending,prev['sha256'],commit,public)
        pending.rename(receipt)
        protocol.fsync_dir(cache)
        print(result)


if __name__=='__main__':
    main()
