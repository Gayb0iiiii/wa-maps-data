"""Synthetic cross-runtime test. Real disposable git checkout, Ed25519 and Linux process."""
import base64
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import offline_signer as signer
import seal_session
import test_hosted
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from protocol import canonical, parse, sha


class Boundary(unittest.TestCase):
    def setUp(self):
        self.node = shutil.which('node')
        self.fx = test_hosted.HostedTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.checkout = self.fx.root/'checkout'
        self.checkout.mkdir()
        for name in ('DATABASE.md','NOTICE','LICENSE'):
            shutil.copyfile(signer.ROOT/name,self.checkout/name)
        for name in ('data-tools','client','ops'):
            (self.checkout/name).mkdir()
            for src in (signer.ROOT/name).glob('*.py'):
                shutil.copyfile(src, self.checkout/name/src.name)
        (self.checkout/'publisher.pub.hex').write_text(self.fx.pin.hex())
        for args in (['init','-q'], ['add','.'], ['-c','user.name=Fixture','-c','user.email=test@invalid',
                                                 'commit','-qm','fixture']):
            subprocess.run(['/usr/bin/git',*args], cwd=self.checkout, check=True)
        self.commit = subprocess.check_output(['/usr/bin/git','rev-parse','HEAD'],
                                              cwd=self.checkout).decode().strip()
        with patch.object(test_hosted,'COMMIT',self.commit):
            self.fx.fixture()
        self.authority = Ed25519PrivateKey.generate()
        pub = self.authority.public_key().public_bytes_raw()
        self.trust = self.fx.root/'trust'
        self.trust.mkdir()
        self.out = self.fx.root/'output'
        self.out.mkdir()
        self.policy = dict(authority=pub.hex(),commit=self.commit,pin=sha(self.fx.pin),sequence=1)
        (self.trust/'policy.json').write_bytes(canonical(self.policy))
        baseline = canonical([self.fx.old,None])
        (self.fx.root/'baseline.json').write_bytes(baseline)
        now = int(time.time())
        self.record = dict(commit=self.commit,pin=sha(self.fx.pin),sequence=1,baseline=sha(baseline),
                           candidate=self.fx.digest,purpose='wa-seal-v1',expires=now+600,initial_until=now+3600)
        self.approval = self.fx.root/'approval.json'
        self.authorize()

    def authorize(self):
        sig = self.authority.sign(canonical(self.record))
        self.approval.write_bytes(canonical(dict(signed=self.record,signature=base64.b64encode(sig).decode())))

    def launch(self, ready, key=None, env=None, success=False):
        before = {p.name:p.read_bytes() for p in self.out.iterdir()}
        args = [sys.executable,'-IB',self.checkout/'ops/offline_signer.py',self.trust,self.fx.root,self.out]
        with subprocess.Popen(args,env=env or {},stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as p:
            line = p.stdout.readline()
            stdout, stderr = p.communicate(key if ready and line else None,timeout=20)
        self.assertEqual(line,b'READY\n' if ready else b'',stderr)
        self.assertEqual(stdout,b'')
        self.assertEqual(p.returncode == 0,success,stderr)
        if not success:
            self.assertEqual(stderr,b'Signing refused. Discard incomplete output.\n')
            self.assertEqual({p.name:p.read_bytes() for p in self.out.iterdir()},before)

    def test_worker_to_isolated_signer(self):
        # Feed the real Worker policy a synthetic post-verification GitHub identity.
        der = self.authority.private_bytes(ser.Encoding.DER,ser.PrivateFormat.PKCS8,ser.NoEncryption())
        data = canonical(dict(record=self.record,key=base64.b64encode(der).decode()))
        result = subprocess.run([self.node,'ops/test-approval-bridge.mjs'],input=data,cwd=signer.ROOT,
                                stdout=subprocess.PIPE,check=True)
        self.approval.write_bytes(result.stdout)
        self.launch(True,self.fx.key.private_bytes_raw(),success=True)
        h = signer.h
        pending = self.out/'pending.zip'
        record = h.recovery_record(pending,1,self.commit,sha(pending.read_bytes()))
        self.assertEqual((self.out/'recovery.json').read_bytes(),record)
        self.assertEqual(h.resume(pending,self.commit,1,self.fx.pin,'inspect'),1)
        # Byte-for-byte compatibility with the original isolated signing function.
        os.environ.update(WA_INITIAL_UNTIL=str(self.record['initial_until']),WA_APPROVED_CANDIDATE=self.fx.digest)
        h.sign(self.fx.candidate,self.fx.pending,self.fx.digest,self.commit,1,self.fx.pin,
               self.fx.old,None,io.BytesIO(self.fx.key.private_bytes_raw()))
        self.assertEqual(pending.read_bytes(),self.fx.pending.read_bytes())
        self.launch(False)

    def test_supervisor_real_process_with_synthetic_key(self):
        cmd = [sys.executable,'-IB',str(self.checkout/'ops/offline_signer.py'),
               str(self.trust),str(self.fx.root),str(self.out)]
        with patch.object(seal_session, 'command', return_value=cmd):
            args = ('fixture',self.checkout,self.trust,self.fx.root,self.out,self.fx.key.private_bytes_raw)
            digest = seal_session.seal(*args)
            self.assertEqual(digest,sha((self.out/'pending.zip').read_bytes()))
            with self.assertRaises(RuntimeError):
                seal_session.seal(*args)

    def test_invalid_grants_before_seed(self):
        for field,value in [('expires',1),('sequence',2),('baseline','b'*64),('candidate','c'*64),
                            ('pin','e'*64),('commit','f'*40),('initial_until',1),('purpose','other')]:
            with self.subTest(field=field), patch.dict(self.record,{field:value}):
                self.authorize()
                self.launch(False)
        self.authorize()
        d = parse(self.approval.read_bytes())
        d['signed']['expires'] += 1
        self.approval.write_bytes(canonical(d))
        self.launch(False)

    def test_key_and_context_isolation(self):
        for name in ('GITHUB_ACTIONS','AWS_SESSION_TOKEN','WA_SIGN_SEED','WA_PUBLISH_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN'):
            self.launch(False,env={name:'fixture'})
        for key in (b'x'*31,b'x'*32,b'x'*33):
            self.launch(True,key)
        (self.checkout/'unreviewed').touch()
        self.launch(False)

    def test_held_candidate_cannot_request_key(self):
        self.fx.report['reasons'] = ['hold']
        self.fx.save()
        self.record['candidate'] = self.fx.digest
        self.authorize()
        self.launch(False)
