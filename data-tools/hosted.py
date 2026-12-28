"""GitHub-hosted publisher. Local files only between the three trust domains."""
import argparse
import base64
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import manifest
import protocol
import publish
from protocol import canonical, parse, require, sha, verify_object

ROOT = Path(__file__).resolve().parents[1]
MAX = 768 * protocol.MIB
META = {'audit.json', 'target.json'}
SIGNED = {'channel.json', 'manifest.json'}


def unpack(path, dest, metadata):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= MAX, 'bad checkpoint')
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        require(len(entries) <= 60004 and sum(i.file_size for i in entries) <= MAX, 'checkpoint size')
        (dest/'objects').mkdir()
        for i in entries:
            name = i.filename
            require((name in metadata or re.fullmatch(r'objects/[a-f0-9]{64}\.gz', name))
                    and i.orig_filename == name and i.compress_type == zipfile.ZIP_STORED
                    and 0 < i.file_size == i.compress_size <= 128*protocol.MIB, 'unsafe checkpoint member')
            with (dest/name).open('xb') as f:
                f.write(archive.read(i))
    require(all((dest/name).is_file() for name in metadata), 'incomplete checkpoint')


def pack(folder, path, metadata):
    with zipfile.ZipFile(path, 'x') as z:
        for f in sorted([folder/n for n in metadata] + list((folder/'objects').iterdir())):
            name = f.relative_to(folder).as_posix()
            require(name in metadata or re.fullmatch(r'objects/[a-f0-9]{64}\.gz',name), 'unexpected file')
            z.writestr(zipfile.ZipInfo(name), publish.read(f,128*protocol.MIB))
    require(path.stat().st_size <= MAX, 'checkpoint too large')
    return sha(path.read_bytes())


def validate(folder, body, commit, seq):
    require(body['sequence'] == seq and body['commit'] == commit and body['attribution'] == manifest.CREDITS,
            'candidate identity')
    protocol.check_common(body)
    protocol.check_files(body['files'], seq)
    protocol.check_deltas(body.get('deltas',{}), body['files'], seq)
    require(sha((folder/'audit.json').read_bytes()) == body['audit_sha256'], 'audit changed')
    report = parse((folder/'audit.json').read_bytes())
    require(report['reasons'] == [] and (report['changed'] or report['removed']), 'held candidate')
    prev = body['previous_channel_sha256']
    require((seq == 1 and prev is None) or (seq > 1 and protocol.HASH.fullmatch(prev or '')), 'predecessor')
    if any(k.startswith('tiles/') for k in report['changed'] + report['removed']):
        repeat = report['repeat']
        count = sum(k.startswith('tiles/') for k in body['files'])
        require(repeat['exact'] == repeat['total'] == repeat['equal_bodies'] == count
                and repeat['header_classes'] == {'equal':count} and not repeat['body_differences'],
                'graph mismatch')
    assets = list(body['files'].values()) + [d['patch'] for d in body.get('deltas',{}).values()]
    expected = {r['sha256']+'.gz' for r in assets}
    require(expected == {p.name for p in (folder/'objects').iterdir()}, 'checkpoint object set')
    for row in assets:
        verify_object(folder/'objects'/(row['sha256']+'.gz'), row)
    return max(1, len({row['url'].rsplit('/',1)[0] for row in assets
                       if row['url'].startswith(f'{protocol.ASSET}{seq}-')}))


def require_receipt(path, seq, previous):
    receipt = parse(publish.read(path,4096))
    require(receipt['sequence'] == seq-1 and receipt['channel_sha256'] == previous
            and protocol.HASH.fullmatch(receipt['checkpoint_sha256']), 'missing confirmed predecessor')


def build(cache, dest, commit, seq, pin):
    import pipeline, runner, starter_archive
    require(runner.identity() == commit, 'checkout changed')
    old, prev = pipeline.previous(pin)
    require(old.get('sequence',0)+1 == seq, 'wrong next sequence')
    if seq == 1:
        starter_archive.stage(cache)
    else:
        require_receipt(cache.parent/'prior.json',seq,prev)
        publish.hydrate(cache, old)
    with pipeline.locked(cache) as work:
        report = pipeline.build(cache, work, old)
        if not runner.changes_allowed(report):
            return None
        inv = parse((work/'described.json').read_bytes())
        computed = pipeline.compare(old, inv)
        require(not computed['reasons'] and all(v == report[k] for k,v in computed.items()), 'plan changed')
        folder = work/'candidate'
        donors = cache/('starter' if seq == 1 else f'sequence-{seq-1}')
        body = manifest.plan(inv, old, runner.watermarks(report), commit, work/'feed', folder,
                             donors=donors, expected_deltas=report['delta_projection'])
        for row in body['files'].values():
            name = row['sha256']+'.gz'
            if not (folder/'objects'/name).exists():
                shutil.copyfile(donors/'objects'/name, folder/'objects'/name)
        audit = canonical(report)
        (folder/'audit.json').write_bytes(audit)
        body.update(previous_channel_sha256=prev, audit_sha256=sha(audit))
        (folder/'target.json').write_bytes(canonical(body))
        validate(folder, body, commit, seq)
        require(runner.identity() == commit, 'build changed checkout')
        return pack(folder, dest, META)


def sign(src, dest, expected, commit, seq, pin):
    # expected comes from the trusted build job output, never from the bucket.
    require('WA_PUBLISH_TOKEN' not in os.environ and src.stat().st_size <= MAX
            and sha(src.read_bytes()) == expected, 'untrusted input or upload token')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        unpack(src, folder, META)
        body = parse((folder/'target.json').read_bytes())
        validate(folder, body, commit, seq)
        key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ.pop('WA_SIGN_SEED'), validate=True))
        require(key.public_key().public_bytes_raw() == pin, 'key does not match pin')
        manifest.seal(body, folder, key.sign, pin)
        return pack(folder, dest, SIGNED | {'audit.json'})


def resume(src, commit, seq, pin, phase, shard=None):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        unpack(src, folder, SIGNED | {'audit.json'})
        pointer = protocol.channel((folder/'channel.json').read_bytes(),pin)
        body = protocol.manifest((folder/'manifest.json').read_bytes(),pointer,pin)
        count = validate(folder, body, commit, seq)
        if phase == 'inspect':
            return count
        require(phase in ('stage','finish','confirm'), 'bad phase')
        return publish.publish(folder, body['previous_channel_sha256'], commit, pin, phase=phase, shard=shard)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('phase',choices=('build','sign','inspect','stage','finish','confirm'))
    parser.add_argument('--shard',type=int)
    args = parser.parse_args()
    commit = os.environ['GITHUB_SHA']
    seq = int(os.environ['WA_SEQUENCE'])
    require(os.environ['GITHUB_REF_PROTECTED']=='true' and os.environ['WA_APPROVED_COMMIT']==commit,
            'unapproved or unprotected commit')
    require(os.environ['GITHUB_REPOSITORY'] == publish.REPO and os.environ['GITHUB_REF'] == 'refs/heads/main'
            and os.environ['GITHUB_EVENT_NAME'] == 'workflow_dispatch' and 0 < seq < 2**53
            and subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip() == commit
            and not subprocess.check_output(['git','status','--porcelain']), 'wrong job or checkout')
    require(('WA_SIGN_SEED' in os.environ) == (args.phase == 'sign')
            and ('WA_PUBLISH_TOKEN' in os.environ) == (args.phase in ('stage','finish','confirm')),
            'credential separation')
    pin = bytes.fromhex((ROOT/'publisher.pub.hex').read_text().strip())
    require(len(pin)==32 and sha(pin)==os.environ['WA_PIN_SHA256'], 'independent pin mismatch')
    tmp = Path(os.environ['RUNNER_TEMP'])
    src, pending = tmp/'candidate.zip', tmp/'pending.zip'
    if args.phase == 'build':
        digest = build(tmp/'wa-cache',src,commit,seq,pin)
        with open(os.environ['GITHUB_OUTPUT'],'a') as out:
            print('digest='+(digest or ''),file=out)
    elif args.phase == 'sign':
        sign(src,pending,os.environ['WA_EXPECTED'],commit,seq,pin)
    else:
        result = resume(pending,commit,seq,pin,args.phase,args.shard)
        if args.phase == 'inspect':
            with open(os.environ['GITHUB_OUTPUT'],'a') as out:
                print('indices='+canonical(list(range(1,result))).decode(),file=out)
        else:
            if args.phase in ('finish','confirm'):
                with zipfile.ZipFile(pending) as z:
                    receipt = dict(sequence=seq,commit=commit,channel_sha256=sha(z.read('channel.json')),
                                   checkpoint_sha256=sha(pending.read_bytes()), release=result)
                (tmp/'receipt.json').write_bytes(canonical(receipt))
            print(result)


if __name__ == '__main__':
    main()
