"""Only synthetic data, throwaway in-memory signing fixtures and an in-memory origin."""
import base64
import gzip
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import hosted as h
import manifest
import publish as p
from protocol import canonical, parse, sha, Refused
from test_publish import COMMIT, FakeGitHub


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.api = FakeGitHub()
        self.enterContext(patch.object(p, 'GitHub', return_value=self.api))
        self.enterContext(patch.object(p, 'public_bytes', side_effect=self.api.get))
        self.key = Ed25519PrivateKey.generate()
        self.pin = self.key.public_key().public_bytes_raw()
        self.candidate = self.root/'candidate.zip'
        self.pending = self.root/'pending.zip'
        self.folder = self.root/'bundle'

    def fixture(self, count=10):
        paths = ['atlas/index.json','atlas/overview.json','land/35-117.jsonl',
                 'overview/35-117.jsonl','search/35-117.jsonl','tiles/0/000/001.gph',
                 'tiles/1/021/011.gph','tiles/2/000/123/456.gph']
        paths += [f'features/{i//1000}-{i%1000:03}.jsonl' for i in range(count-len(paths))]
        inv = dict(osm='2026-12-12',files={},graph={})
        feed = self.root/'feed'
        (feed/'objects').mkdir(parents=True)
        for k in paths:
            raw = k.encode()
            data = gzip.compress(raw,mtime=0)
            (feed/'objects'/(sha(data)+'.gz')).write_bytes(data)
            inv['files'][k] = dict(raw_sha256=sha(raw),raw_size=len(raw),sha256=sha(data),
                                   size=len(data),bounds=[117,-36,118,-35])
        self.body = manifest.plan(inv,{'files':{}},{'test':True},COMMIT,feed,self.folder)
        self.report = dict(changed=paths, removed=[], reasons=[], repeat=dict(
            exact=3,total=3,equal_bodies=3,body_differences=[],header_classes={'equal':3}))
        self.save()

    def save(self):
        audit = canonical(self.report)
        self.body.update(audit_sha256=sha(audit),previous_channel_sha256=None)
        (self.folder/'audit.json').write_bytes(audit)
        (self.folder/'target.json').write_bytes(canonical(self.body))
        self.candidate.unlink(missing_ok=True)
        self.digest = h.pack(self.folder,self.candidate,h.META)

    def seal(self, **kw):
        os.environ['WA_SIGN_SEED'] = base64.b64encode(self.key.private_bytes_raw()).decode()
        h.sign(self.candidate,self.pending,kw.get('digest',self.digest),COMMIT,1,kw.get('pin',self.pin))

    def run_phase(self, phase, index=None):
        return h.resume(self.pending,COMMIT,1,self.pin,phase,index)

    def test_restart_full_starter_scale_and_reconcile(self):
        self.fixture(4213)
        self.seal()
        self.assertNotIn('WA_SIGN_SEED',os.environ)
        self.assertEqual(self.run_phase('inspect'),6)
        with self.assertRaisesRegex(RuntimeError,'Missing completed'):
            self.run_phase('finish')
        self.assertFalse(self.api.drafts)
        for i in range(6):
            if i==1:
                original=self.api.call
                def interrupt(path,*args,**kw):
                    result=original(path,*args,**kw)
                    if kw.get('upload') and len(self.api.assets[3])==5:
                        raise RuntimeError('lost receipt')
                    return result
                with patch.object(self.api,'call',side_effect=interrupt), self.assertRaisesRegex(RuntimeError,'lost receipt'):
                    self.run_phase('stage',i)
            self.run_phase('stage',i)
            self.assertIsNone(self.api.last)
        self.assertEqual([len(self.api.assets[i]) for i in range(2,8)],[800]*5+[213])
        self.assertEqual(self.api.patch_order[0],'wa-1-database')
        self.assertIn('wa-1-database/database.zip',self.api.drafts[2]['body'])
        self.run_phase('finish')
        self.assertEqual(self.api.patch_order[-2:],['wa-1','wa-1-channel'])
        before=len(self.api.calls)
        self.run_phase('confirm')
        self.assertTrue(all(m=='GET' for m,_ in self.api.calls[before:]))
        self.assertEqual(sum(m=='POST' and '/assets?' in url for m,url in self.api.calls),4216)

    def test_reject_wrong_transfer_key_hold_and_nonidentical_graph(self):
        self.fixture()
        for kw in [dict(digest='0'*64),dict(pin=b'0'*32)]:
            with self.assertRaises(Refused):
                self.seal(**kw)
        with patch.dict(os.environ,WA_PUBLISH_TOKEN='synthetic'), self.assertRaises(Refused):
            self.seal()
        self.report['reasons']=['atlas churn']
        self.save()
        with self.assertRaisesRegex(Refused,'held'):
            self.seal()
        self.report['reasons']=[]
        self.report['repeat']['exact']=2
        self.save()
        with self.assertRaisesRegex(Refused,'graph'):
            self.seal()
        self.assertFalse(self.pending.exists())

    def test_bad_checkpoint_and_identity_cannot_write(self):
        self.fixture()
        self.seal()
        for commit,seq in [('b'*40,1),(COMMIT,2)]:
            with self.assertRaises(Refused):
                h.resume(self.pending,commit,seq,self.pin,'stage',0)
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)
            h.unpack(self.pending,dest,h.SIGNED|{'audit.json'})
            (dest/'audit.json').write_bytes(b'{}')
            self.pending.unlink()
            h.pack(dest,self.pending,h.SIGNED|{'audit.json'})
            with self.assertRaisesRegex(Refused,'audit'):
                self.run_phase('stage',0)
        with zipfile.ZipFile(self.pending,'a') as z:
            z.writestr('../escape',b'bad')
        with self.assertRaisesRegex(Refused,'unsafe'):
            self.run_phase('stage',0)
        self.assertFalse(self.api.calls)

    def test_corrupt_offer_stops_before_first_shard_and_hydrates_cleanly(self):
        self.fixture()
        self.seal()
        url=p.BASE+'wa-1-database/database.zip'
        self.api.reject=url
        with self.assertRaisesRegex(RuntimeError,'integrity'):
            self.run_phase('stage',0)
        self.assertEqual(self.api.patch_order,['wa-1-database'])
        self.api.reject=None
        self.run_phase('stage',0)
        raw=self.api.downloads[url]
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(parse(z.read('inventory.json')),self.body)
            self.assertIn(b'ODbL',z.read('DATABASE.md'))
            self.assertNotIn('audit.json',z.namelist())
            self.assertEqual(len(z.namelist()),15)
        with patch.object(p,'public_bytes',return_value=raw):
            p.hydrate(self.root,self.body)
        folder=self.root/'sequence-1'
        self.assertEqual((folder/'atlas/index.json').read_bytes(),b'atlas/index.json')
        self.assertEqual(len(list((folder/'objects').iterdir())),10)
        with patch.object(p,'public_bytes',return_value=raw), self.assertRaises(p.protocol.Refused):
            self.body['files']['atlas/index.json']['raw_sha256']='1'*64
            p.hydrate(self.root/'other',self.body)
        self.assertFalse((self.root/'other/sequence-1').exists())

    def test_explicit_confirm_after_lost_stable_response(self):
        self.fixture()
        self.seal()
        self.run_phase('stage',0)
        self.api.reject=p.LATEST
        with self.assertRaises(RuntimeError):
            self.run_phase('finish')
        self.api.reject=None
        with self.assertRaisesRegex(RuntimeError,'Expected first'):
            self.run_phase('finish')
        self.run_phase('confirm')
        self.assertEqual(self.api.patch_order.count('wa-1-channel'),1)

    def test_changed_head_or_draft_blocks_later_jobs(self):
        self.fixture()
        self.seal()
        self.run_phase('stage',0)
        self.api.head='c'*40
        with self.assertRaisesRegex(RuntimeError,'commit'):
            self.run_phase('finish')
        self.api.head=COMMIT
        self.api.drafts[2]['body']='different'
        with self.assertRaisesRegex(RuntimeError,'Different release'):
            self.run_phase('finish')
        self.assertIsNone(self.api.last)

    def test_receipt_bound_to_sequence_and_predecessor(self):
        path = self.root/'prior.json'
        path.write_bytes(canonical(dict(sequence=1,channel_sha256='a'*64,checkpoint_sha256='b'*64)))
        h.require_receipt(path,2,'a'*64)
        for n, digest in [(2,'c'*64),(3,'a'*64)]:
            with self.assertRaises(Refused):
                h.require_receipt(path,n,digest)

    def test_checkpoint_script_create_only_and_roundtrip(self):
        import subprocess
        # Replace both network interfaces with local stubs, even on a real runner.
        (self.root/'requests.py').write_text("""
class Session:
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def get(self,url,**kw):
        assert url=='mock' and not self.trust_env and not kw['allow_redirects']
        return self
    def json(self): return {'value':'test-only'}
    status_code=200
""")
        aws = self.root/'aws'
        aws.write_text("""#!/bin/bash
set -eu
test "$(cat "$AWS_WEB_IDENTITY_TOKEN_FILE")" = test-only
test "$6" = 'sequence/1/pending.zip'
case "$2" in
  put-object)
    [[ "$*" == *'--if-none-match *'* && "$*" == *'--checksum-sha256 '* ]]
    test ! -e mock-store
    cp pending.zip mock-store
    echo fixture-version ;;
  head-object) stat -c %s mock-store ;;
  get-object) cp mock-store "${!#}" ;;
  *) exit 1 ;;
esac
""")
        aws.chmod(0o700)
        env = dict(PATH=str(self.root)+':/usr/bin:/bin', PYTHONPATH=str(self.root),RUNNER_TEMP=str(self.root),
                   WA_BUCKET='fixture', WA_OWNER='123456789012',GITHUB_RUN_ID='2',WA_SEQUENCE='1',
                   ACTIONS_ID_TOKEN_REQUEST_URL='mock',ACTIONS_ID_TOKEN_REQUEST_TOKEN='test-only')
        def run(action):
            return subprocess.run(['bash',h.ROOT/'ops/checkpoint.sh',action,'pending'],cwd=self.root,env=env)
        self.pending.write_bytes(b'fixture')
        self.assertEqual(run('put').returncode,0)
        self.assertNotEqual(run('put').returncode,0)
        self.pending.unlink()
        self.assertEqual(run('get').returncode,0)
        self.assertEqual(self.pending.read_bytes(),b'fixture')
        self.assertFalse(list(self.root.glob('oidc-*')))
