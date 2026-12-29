"""GitHub-hosted publisher. Local files only between the three trust domains."""
import argparse
import datetime as dt
import base64
import os
from pathlib import Path
import re
import shutil
import sys
import subprocess
import tempfile
import time
import change_plan
import object_delta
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


def regional_watermark(source):
    """Independently validate the public builder's claims in the networkless signer."""
    require(type(source) is dict and type(source.get('sequence')) is int
            and 0 <= source['sequence'] <= 999999999
            and isinstance(source.get('sha256'),str) and protocol.HASH.fullmatch(source['sha256'])
            and isinstance(source.get('timestamp'),str)
            and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',source['timestamp']),
            'invalid regional watermark')
    try:
        stamp = dt.datetime.fromisoformat(source['timestamp'])
    except ValueError:
        raise protocol.Refused('invalid regional watermark') from None
    require(stamp <= dt.datetime.now(dt.UTC)+dt.timedelta(minutes=5), 'future regional watermark')
    return source['sequence'], stamp


def validate(folder, body, commit, seq):
    require(body['sequence'] == seq and body['commit'] == commit and body['attribution'] == manifest.CREDITS,
            'candidate identity')
    protocol.check_common(body)
    protocol.check_files(body['files'], seq)
    protocol.check_deltas(body.get('deltas',{}), body['files'], seq)
    require(sha((folder/'audit.json').read_bytes()) == body['audit_sha256'], 'audit changed')
    report = parse((folder/'audit.json').read_bytes())
    require(report['reasons'] == [] and (report['changed'] or report['removed']), 'held candidate')
    regional_watermark(body['sources']['osm'])
    require(canonical(manifest.watermarks(report)) == canonical(body['sources'])
            and body['osm'] == report['sources']['osm']['timestamp'][:10], 'audit source mismatch')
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


def receipt_bytes(seq, commit, channel_hash, checkpoint_hash):
    return canonical(dict(sequence=seq,commit=commit,channel_sha256=channel_hash,
                          checkpoint_sha256=checkpoint_hash,release=publish.WEB+f'tag/wa-{seq}-channel'))


def recovery_record(pending, seq, commit, digest):
    require(sha(pending.read_bytes())==digest, 'pending changed')
    with zipfile.ZipFile(pending) as z:
        channel_hash = sha(z.read('channel.json'))
    return canonical(dict(sequence=seq, commit=commit, pending=digest,
                          receipt=sha(receipt_bytes(seq,commit,channel_hash,digest))))


def require_receipt(path, seq, previous):
    data = publish.read(path,4096)
    require(sha(data)==os.environ.get('WA_PRIOR_RECEIPT'), 'unapproved prior receipt')
    receipt = parse(data)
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
        body = manifest.plan(inv, old, manifest.watermarks(report), commit, work/'feed', folder,
                             donors=donors, expected_deltas=report['delta_projection'])
        for row in body['files'].values():
            name = row['sha256']+'.gz'
            if not (folder/'objects'/name).exists():
                shutil.copyfile(donors/'objects'/name, folder/'objects'/name)
        # The final audit hash has a fixed length. Budget the two hosted fields
        # before hashing the report so the projection is exact without recursion.
        body.update(previous_channel_sha256=prev,audit_sha256='0'*64)
        manifest.measure_transfer(body,report)
        require(not report['reasons'],'hosted transfer limit')
        audit = canonical(report)
        (folder/'audit.json').write_bytes(audit)
        body.update(previous_channel_sha256=prev, audit_sha256=sha(audit))
        (folder/'target.json').write_bytes(canonical(body))
        validate(folder, body, commit, seq)
        require(runner.identity() == commit, 'build changed checkout')
        return pack(folder, dest, META)


def recheck(folder, body, old, previous, donors):
    """Use the independently retrieved baseline, never the builder's choice of changed paths."""
    report = parse((folder/'audit.json').read_bytes())
    require(previous == body['previous_channel_sha256']
            and old.get('sequence',0)+1 == body['sequence']
            and report['baseline_sequence'] == old.get('sequence')
            and report['baseline_sha256'] == sha(canonical(old))
            and body['osm'] >= old['osm'], 'wrong signing baseline')
    manifest.check_track_sources(old, body['sources'].get('tracks'), signed=True)
    if previous is not None:
        # Regional replication and signed release numbers are independent.
        # A fresh snapshot and a replay may have different PBF header bytes.
        n, stamp = regional_watermark(body['sources']['osm'])
        prior, before = regional_watermark(old['sources']['osm'])
        require((n == prior and stamp == before) or (n > prior and stamp > before),
                'conflicting or regressed regional watermark')
    with tempfile.TemporaryDirectory() as tmp:
        pack = Path(tmp)
        for name, row in body['files'].items():
            if name.startswith('tiles/'):
                raw = verify_object(folder/'objects'/(row['sha256']+'.gz'),row)
                if 'semantic_sha256' in row:
                    require(sha(raw[272:]) == row['semantic_sha256'], 'bad tile body')
                tile = pack/name
                tile.parent.mkdir(parents=True,exist_ok=True)
                tile.write_bytes(raw)
        computed = change_plan.compare(old,body,pack=pack)
    require(not computed['reasons'] and (computed['changed'] or computed['removed'])
            and all(canonical(report[k])==canonical(v) for k,v in computed.items()), 'independent plan mismatch')
    recipes, stats = object_delta.prepare(old,body,computed,donors,folder)
    require(recipes == body.get('deltas',{}) and stats == report['delta_projection'],
            'delta binding mismatch')
    manifest.verify_track_archive(folder/'objects', body['files'], body['sources'])


def verify_budget(body, report):
    actual = dict(report,reasons=[])
    manifest.measure_transfer(body,actual)
    require(not actual['reasons'] and canonical(actual['transfer'])==canonical(report.get('transfer')),
            'hosted transfer mismatch')


def signed_files(seq):
    return SIGNED | {'audit.json'} | ({'initial.json'} if seq==1 else set())


def initial_offer(folder,body,key):
    # Fixed expiry supplied by the protected environment keeps retries byte-identical.
    until = int(os.environ['WA_INITIAL_UNTIL'])
    now = int(time.time())
    require(now < until <= now+7*86400,'initial authorisation must expire within seven days')
    with tempfile.TemporaryDirectory() as tmp:
        _, digest, size = publish.database(folder,body,(folder/'manifest.json').read_bytes(),Path(tmp))
    require(size <= 500_000_000,'initial download over budget')
    auth = {k:body[k] for k in protocol.COMMON}
    auth.update(purpose='wa-initial-v1',expires=until,archive_sha256=digest,archive_size=size,
                channel=base64.b64encode((folder/'channel.json').read_bytes()).decode())
    (folder/'initial.json').write_bytes(manifest.envelope(auth,key.sign))


def isolated():
    forbidden = ('AWS_', 'BACKUP_', 'R2_', 'RECOVERY_', 'GITHUB_TOKEN', 'GH_TOKEN', 'GITHUB_ACTIONS',
                 'WA_SIGN_SEED', 'WA_PUBLISH_TOKEN', 'WA_CONFIRM_TOKEN', 'WA_REPO_METADATA_TOKEN')
    require(not any(k.startswith(forbidden) for k in os.environ), 'credential separation')


def sign(src, dest, expected, commit, seq, pin, old, previous, seed_stream):
    def acquire():
        with seed_stream as stream:
            key = Ed25519PrivateKey.from_private_bytes(stream.read(33))
        require(key.public_key().public_bytes_raw() == pin, 'key does not match pin')
        return key
    return seal_checked(src,dest,expected,commit,seq,pin,old,previous,acquire)


def seal_checked(src, dest, expected, commit, seq, pin, old, previous, acquire):
    isolated()
    require('WA_PUBLISH_TOKEN' not in os.environ and src.stat().st_size <= MAX
            and sha(src.read_bytes()) == expected == os.environ['WA_APPROVED_CANDIDATE'], 'untrusted input or upload token')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        unpack(src, folder, META)
        body = parse((folder/'target.json').read_bytes())
        validate(folder, body, commit, seq)
        donors = src.parent/'donors'/('starter' if seq==1 else f'sequence-{seq-1}')
        recheck(folder,body,old,previous,donors)
        verify_budget(body,parse((folder/'audit.json').read_bytes()))
        # Do not request a key or signature before the independent recheck.
        key = acquire()
        manifest.seal(body, folder, key.sign, pin)
        if seq == 1:
            initial_offer(folder,body,key)
            protocol.verify((folder/'initial.json').read_bytes(),pin)
        return pack(folder, dest, signed_files(seq))


def resume(src, commit, seq, pin, phase, shard=None):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        unpack(src, folder, signed_files(seq))
        pointer = protocol.channel((folder/'channel.json').read_bytes(),pin)
        body = protocol.manifest((folder/'manifest.json').read_bytes(),pointer,pin)
        count = validate(folder, body, commit, seq)
        verify_budget(body,parse((folder/'audit.json').read_bytes()))
        if phase == 'inspect':
            return count
        require(phase in ('stage','finish','confirm'), 'bad phase')
        return publish.publish(folder, body['previous_channel_sha256'], commit, pin, phase=phase, shard=shard)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('phase',choices=('build','baseline','sign','inspect','stage','finish','confirm'))
    parser.add_argument('--shard',type=int)
    args = parser.parse_args()
    if args.phase == 'sign':
        isolated()
    require('WA_SIGN_SEED' not in os.environ, 'environment seed forbidden')
    commit = os.environ['GITHUB_SHA']
    seq = int(os.environ['WA_SEQUENCE'])
    require(os.environ['GITHUB_REF_PROTECTED']=='true' and os.environ['WA_APPROVED_COMMIT']==commit,
            'unapproved or unprotected commit')
    require(os.environ['GITHUB_REPOSITORY'] == publish.REPO and os.environ['GITHUB_REF'] == 'refs/heads/main'
            and os.environ['GITHUB_EVENT_NAME'] == 'workflow_dispatch' and 0 < seq < 2**53
            and subprocess.check_output(['git','rev-parse','HEAD'],stdin=subprocess.DEVNULL,text=True).strip() == commit
            and not subprocess.check_output(['git','status','--porcelain'],stdin=subprocess.DEVNULL), 'wrong job or checkout')
    require(('WA_PUBLISH_TOKEN' in os.environ) == (args.phase in ('stage','finish'))
            and ('WA_CONFIRM_TOKEN' in os.environ) == (args.phase == 'confirm'),
            'credential separation')
    pin = bytes.fromhex((ROOT/'publisher.pub.hex').read_text().strip())
    require(len(pin)==32 and sha(pin)==os.environ['WA_PIN_SHA256'], 'independent pin mismatch')
    tmp = Path(os.environ['RUNNER_TEMP'])
    src, pending = tmp/'candidate.zip', tmp/'pending.zip'
    if args.phase == 'build':
        digest = build(tmp/'wa-cache',src,commit,seq,pin)
        with open(os.environ['GITHUB_OUTPUT'],'a') as out:
            print('digest='+(digest or ''),file=out)
    elif args.phase == 'baseline':
        # No signing credential in this step. Verify live signatures or the committed starter.
        import pipeline
        old,prev = pipeline.previous(pin)
        require(old.get('sequence',0)+1 == seq,'unexpected signing sequence')
        if seq == 1:
            import starter_archive
            starter_archive.stage(tmp/'donors')
        else:
            publish.hydrate(tmp/'donors',old)
        with (tmp/'baseline.json').open('xb') as out:
            out.write(canonical([old,prev]))
    elif args.phase == 'sign':
        baseline = publish.read(tmp/'baseline.json',64*protocol.MIB)
        require(sha(baseline)==os.environ['WA_APPROVED_BASELINE'], 'unapproved baseline')
        old,prev = parse(baseline)
        digest = sign(src,pending,os.environ['WA_APPROVED_CANDIDATE'],commit,seq,pin,old,prev,sys.stdin.buffer)
        # Export via the protected control plane before storage receives the bundle.
        protocol.atomic(tmp/'recovery.json',recovery_record(pending,seq,commit,digest))
    else:
        result = resume(pending,commit,seq,pin,args.phase,args.shard)
        if args.phase == 'inspect':
            with open(os.environ['GITHUB_OUTPUT'],'a') as out:
                print('indices='+canonical(list(range(1,result))).decode(),file=out)
        else:
            if args.phase in ('finish','confirm'):
                with zipfile.ZipFile(pending) as z:
                    require(result == publish.WEB+f'tag/wa-{seq}-channel','wrong release receipt')
                    receipt = receipt_bytes(seq,commit,sha(z.read('channel.json')),sha(pending.read_bytes()))
                protocol.atomic(tmp/'receipt.json',receipt)
            print(result)


if __name__ == '__main__':
    main()
