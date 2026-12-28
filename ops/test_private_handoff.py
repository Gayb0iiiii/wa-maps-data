import base64
import time
import os
from cryptography.exceptions import InvalidSignature
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import Mock, patch

import private_handoff as m
import test_offline_signer
from protocol import Refused, canonical, parse, sha


class Handoff(unittest.TestCase):
    def setUp(self):
        b=self.b=test_offline_signer.Boundary()
        b.setUp()
        self.addCleanup(b.doCleanups)
        db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(Path(__file__).with_name('handoff.sql').read_text())
        self.ledger=m.Ledger(lambda sql,args:db.execute(sql,args).fetchall())
        self.store=Mock()
        self.args=(b.out,b.fx.pin,b.approval.read_bytes(),b.policy,self.ledger,lambda seq,d:self.store)

    def sign(self):
        b=self.b
        r,w=os.pipe()
        with os.fdopen(w,'wb') as pipe:
            pipe.write(b.fx.key.private_bytes_raw())
        cmd=[sys.executable,'-IB',str(b.checkout/'ops/offline_signer.py'),
             str(b.trust),str(b.fx.root),str(b.out)]
        with patch.object(m.seal_session,'command',return_value=cmd):
            m.seal('fixture',b.checkout,b.trust,b.fx.root,b.out,r)

    def resume_grant(self,record,**changes):
        body=dict(purpose='wa-resume-v1',repository='Gayb0iiiii/wa-maps-data',
                  sequence=1,commit=self.b.commit,pin=self.b.policy['pin'],
                  recovery=sha(canonical(record)),expires=int(time.time())+120)
        body.update(changes)
        return canonical(dict(signed=body,signature=base64.b64encode(
            self.b.authority.sign(canonical(body))).decode()))

    def test_interruption_and_ambiguous_dispatch(self):
        self.sign()
        self.store.create.side_effect=[None,TimeoutError()]
        with self.assertRaises(TimeoutError):
            m.stage(*self.args)
        self.assertIsNone(self.ledger.ready(1))
        self.assertEqual(self.store.create.call_args_list[0].args[0],'sequence/1/recovery/pending.zip')
        self.assertEqual(self.store.create.call_args_list[1].args[0],'sequence/1/pending.zip')
        self.store.create.side_effect=None
        record=m.stage(*self.args)
        grant=self.resume_grant(record)
        dispatch=Mock(side_effect=TimeoutError)
        for head,pin in [('bad',grant),(self.b.commit,'bad')]:
            with self.assertRaises(Refused):
                m.dispatch_once(record,self.ledger,lambda:head,pin,dispatch,policy=self.b.policy)
        dispatch.assert_not_called()
        args=record,self.ledger,lambda:self.b.commit,grant,dispatch
        with self.assertRaises(TimeoutError):
            m.dispatch_once(*args,policy=self.b.policy)
        with self.assertRaises(Refused):
            m.dispatch_once(*args,policy=self.b.policy)
        dispatch.assert_called_once_with('wa-publisher.yml','main',{'operation':'resume','sequence':'1'})

    def test_checksum_alone_cannot_authorise_resume(self):
        self.sign()
        record=m.stage(*self.args)
        dispatch=Mock()
        with self.assertRaises(Refused):
            m.dispatch_once(record,self.ledger,lambda:self.b.commit,sha(canonical(record)),dispatch,policy=self.b.policy)
        dispatch.assert_not_called()

    def test_wrong_signature_expiry_purpose_and_recovery(self):
        self.sign()
        record=m.stage(*self.args)
        dispatch=Mock()
        def request(grant):
            m.dispatch_once(record,self.ledger,lambda:self.b.commit,grant,dispatch,policy=self.b.policy)
        for changed in [dict(recovery='1'*64),dict(expires=1),dict(sequence=True),
                        dict(purpose='wa-seal-v1'),dict(repository='foreign/repo'),
                        dict(commit='0'*40),dict(pin='3'*64)]:
            with self.assertRaises(Refused):
                request(self.resume_grant(record,**changed))
        with self.assertRaises(Refused):
            request(self.b.approval.read_bytes())
        grant=parse(self.resume_grant(record))
        grant['signed']['expires']+=10
        with self.assertRaises(InvalidSignature):
            request(canonical(grant))
        dispatch.assert_not_called()
        request(self.resume_grant(record))
        dispatch.assert_called_once()

    def test_wrong_key_and_pipe(self):
        for raw in (b'a'*32,b'b'*33):
            r,w=os.pipe()
            with os.fdopen(w,'wb') as stream:
                stream.write(raw)
            with os.fdopen(r,'rb'), self.assertRaises(Refused):
                m.key_reader(r,self.b.policy['pin'])()
        with self.assertRaises(Refused):
            m.key_reader(1,self.b.policy['pin'])

    def test_fake_recovery_and_conflict_block_storage(self):
        self.sign()
        self.ledger.reserve(1,b'{}')
        with self.assertRaises(Refused):
            m.stage(*self.args)
        (self.b.out/'recovery.json').write_bytes(b'{}')
        with self.assertRaisesRegex(Refused,'bad recovery'):
            m.stage(*self.args)
        self.store.create.assert_not_called()

    def test_valid_signature_wrong_approved_candidate(self):
        self.sign()
        self.b.record['candidate']='0'*64
        self.b.authorize()
        with self.assertRaisesRegex(Refused,'unapproved target'):
            m.verify_pending(self.b.out,self.b.fx.pin,self.b.approval.read_bytes(),self.b.policy)
        self.store.create.assert_not_called()
