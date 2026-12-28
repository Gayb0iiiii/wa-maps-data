import base64
import os
import subprocess
import sys
import unittest
from unittest.mock import patch
import test_offline_signer as fixture
import seal_session
from cryptography.hazmat.primitives import serialization as ser
from protocol import canonical,parse,sha


def b64(b):
    return base64.b64encode(b).decode()


class Detached(unittest.TestCase):
    def setUp(self):
        b=self.b=fixture.Boundary()
        b.setUp()
        self.addCleanup(b.doCleanups)
        b.policy['custody']='wa-detached-v1'
        (b.trust/'policy.json').write_bytes(canonical(b.policy))
        self.env=dict(MODE='commissioned',APPROVAL_SHA256=sha(canonical(b.record)),
                      SOURCE_SHA=b.commit,SEQUENCE='1',MAP_PUBLIC=b64(b.fx.pin),
                      AUTHORITY_PUBLIC=b64(bytes.fromhex(b.policy['authority'])),
                      MAP_PKCS8=b64(b.fx.key.private_bytes(ser.Encoding.DER,ser.PrivateFormat.PKCS8,ser.NoEncryption())))
        self.cmd=[sys.executable,'-IB',b.checkout/'ops/offline_signer.py',b.trust,b.fx.root,b.out]

    def test_signatures_without_seed_in_sandbox(self):
        b=self.b
        messages=[]
        intents={}
        # Independent reference signer defines the expected canonical bytes.
        class Reference:
            def sign(_,message):
                name=['manifest','channel','initial'][len(intents)]
                intents[name]=dict(approval=self.env['APPROVAL_SHA256'],bytes=len(message),digest=sha(message))
                return b.fx.key.sign(message)
        h=fixture.signer.h
        os.environ.update(WA_INITIAL_UNTIL=str(b.record['initial_until']),WA_APPROVED_CANDIDATE=b.fx.digest)
        h.seal_checked(b.fx.candidate,b.fx.pending,b.fx.digest,b.commit,1,b.fx.pin,b.fx.old,None,Reference)
        def approved(seq,role):
            self.assertEqual(seq,1)
            return intents[role]['bytes'],intents[role]['digest']
        def invoke(seq,role,parts):
            self.assertEqual(seq,1)
            data=b''.join(base64.b64decode(p,validate=True) for p in parts)
            self.assertEqual(sha(data),intents[role]['digest'])
            messages.append([role,b64(data)])
            payload=canonical(dict(env=self.env,envelope=parse(b.approval.read_bytes()),
                                   messages=messages,intents=intents))
            sig=subprocess.check_output([b.node,'ops/test-custody-bridge.mjs'],input=payload,cwd=h.ROOT)
            return dict(status='signed',signature=sig.decode())
        with patch.object(seal_session,'command',return_value=self.cmd):
            args=('fixture',b.checkout,b.trust,b.fx.root,b.out,None)
            with self.assertRaises(RuntimeError):
                seal_session.seal(*args,detached=(b.record['expires'],lambda *a: None,invoke))
            self.assertFalse(messages)
            self.assertFalse((b.out/'pending.zip').exists())
            b.out=b.fx.root/'restart'
            b.out.mkdir()
            self.cmd[-1]=b.out
            args=('fixture',b.checkout,b.trust,b.fx.root,b.out,None)
            seal_session.seal(*args,detached=(b.record['expires'],approved,invoke))
        self.assertEqual((b.out/'pending.zip').read_bytes(),b.fx.pending.read_bytes())

    def test_wrong_reply_stops_before_channel(self):
        with subprocess.Popen(self.cmd,env={},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            output,_=p.communicate(bytes(64),timeout=20)
            line,body=output.split(b'\n',1)
            self.assertEqual(line,f'manifest {len(body)}'.encode())
            self.assertNotEqual(p.returncode,0)
        self.assertFalse(list(self.b.out.iterdir()))
