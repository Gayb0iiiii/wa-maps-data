import base64
from pathlib import Path
import shutil
import sqlite3
import sys
import unittest
from unittest.mock import Mock,patch

import controller as c
from protocol import canonical,parse,sha,Refused
import test_offline_signer


class Controller(unittest.TestCase):
    def setUp(self):
        b=self.b=test_offline_signer.Boundary()
        b.setUp()
        self.addCleanup(b.doCleanups)
        b.policy['custody']='wa-detached-v1'
        (b.trust/'policy.json').write_bytes(canonical(b.policy))
        self.inputs=b.fx.root/'inputs'
        self.inputs.mkdir()
        for name in ['baseline.json','approval.json','candidate.zip']:
            shutil.copyfile(b.fx.root/name,self.inputs/name)
        db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(db.close)
        for script in ('custody.sql','handoff.sql'):
            db.executescript(Path(__file__).with_name(script).read_text())
        self.q=lambda sql,args:db.execute(sql,args).fetchall()
        self.register=Mock(side_effect=lambda *row:self.q(
            'INSERT INTO intents VALUES (?,?,?,?,?) ON CONFLICT(sequence,kind) DO NOTHING',row))
        self.runs={}
        def workflow(method,path,data):
            if method=='GET':
                return self.runs.get(path)
            kind=data['params']['kind']
            grant=sha(canonical(data['params']['envelope']['signed']))
            msg=b''.join(base64.b64decode(row[0]) for row in self.q(
                'SELECT body FROM message_parts WHERE sequence=1 AND kind=? ORDER BY part',(kind,)))
            sig=base64.b64encode(b.fx.key.sign(msg)).decode()
            self.q('INSERT INTO sealed VALUES (?,?,?,?,?)',(1,kind,grant,sha(msg),sig))
            self.runs[path+'/'+data['instance_id']]=dict(status='complete',output=dict(status='signed',signature=sig))
        self.store=Mock()
        self.objects={}
        def create(key,path,digest,limit):
            raw=path.read_bytes()
            self.assertLessEqual(len(raw),limit)
            self.assertEqual(sha(self.objects.setdefault(key,raw)),digest)
        self.store.create.side_effect=create
        self.ledger=c.private_handoff.Ledger(self.q)
        self.kw=dict(register=self.register,query=self.q,workflow=Mock(side_effect=workflow),
                     head=lambda:b.commit,ledger=self.ledger,open_storage=lambda *_:self.store)

    def exercise(self,image=None):
        b=self.b
        args=(image,b.checkout,b.trust,self.inputs,b.out)
        if image:
            return c.stage(*args,**self.kw)
        cmd=[sys.executable,'-IB',b.checkout/'ops/offline_signer.py',b.trust,self.inputs,b.out]
        with patch.object(c.seal_session,'command',return_value=cmd):
            return c.stage(*args,**self.kw)

    def test_resume_after_lost_dispatch_response(self):
        wf=self.kw['workflow']
        send=wf.side_effect
        def lose(*args):
            result=send(*args)
            if args[0]=='POST':
                raise TimeoutError
            return result
        wf.side_effect=lose
        with self.assertRaises(TimeoutError):
            self.exercise()
        self.store.create.assert_not_called()
        wf.side_effect=send
        self.b.out=self.b.fx.root/"restart"
        self.b.out.mkdir()
        record=self.exercise()
        self.assertEqual(len(self.runs),3)
        self.assertEqual(self.ledger.ready(1),sha(canonical(record)))
        self.assertEqual(self.store.create.call_count,2)
        self.assertEqual([x.args[1] for x in self.register.call_args_list],
                         ['manifest','manifest','channel','initial'])

    def test_stale_checkout_and_baseline(self):
        with patch.dict(self.kw,head=lambda:'a'*40):
            with self.assertRaises(Refused):
                self.exercise()
        (self.inputs/'baseline.json').write_bytes(b'[]')
        with self.assertRaises(Refused):
            self.exercise()
        self.register.assert_not_called()

    def test_conflicting_intent(self):
        self.q('INSERT INTO intents VALUES (?,?,?,?,?)',(1,'manifest','a'*64,'b'*64,5))
        with self.assertRaises(ValueError):
            self.exercise()
        self.kw['workflow'].assert_not_called()
        self.store.create.assert_not_called()

    def test_cloud_handoff_through_scoped_transports(self):
        b=self.b
        signing='12345678-1111-2222-3333-444444444444'
        recovery='12345678-1111-2222-3333-555555555555'
        db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.executescript(Path(__file__).with_name('handoff.sql').read_text())
        def send(method,path,body):
            sql=body['sql']
            if recovery in path:
                rows=[dict(r) for r in db.execute(sql,body['params'])]
            else:
                self.assertIn(signing,path)
                names=sql.split(' FROM ')[0].removeprefix('SELECT ').split(',')
                rows=[dict(zip(names,r)) for r in self.q(sql,body['params'])]
            return 200,dict(success=True,result=[dict(success=True,results=rows)])
        def workflow(method,path,data):
            response=self.kw['workflow'](method,path,data)
            if method=='POST':
                return 201,dict(success=True,result=dict(id=data['instance_id']))
            if response is None:
                return 404,dict(success=False,errors=[dict(code=10400,message='workflows.api.error.instance.not_found')])
            return 200,dict(success=True,result=response)
        def storage(n,grant,digest):
            row=db.execute('SELECT record FROM recovery WHERE sequence=?',(n,)).fetchone()[0].encode()
            self.assertEqual(grant,sha(row))
            self.assertEqual(parse(row)['pending'],digest)
            return '0'*32,{}
        args=('fixture',b.checkout,b.trust,self.inputs,b.out)
        cmd=[sys.executable,'-IB',b.checkout/'ops/offline_signer.py',b.trust,self.inputs,b.out]
        with patch.object(c.seal_session,'command',return_value=cmd),patch.object(
                c.private_handoff.checkpoint,'R2',return_value=self.store):
            record=c.cloud_stage(*args,signing_db=signing,recovery_db=recovery,register_api=send,
                staging_api=send,recovery_api=send,workflow_api=workflow,head=lambda:b.commit,storage=storage)
        self.assertEqual(db.execute('SELECT digest FROM verified').fetchone()[0],sha(canonical(record)))
        self.assertEqual(len(self.objects),2)
