import sqlite3
import time
import unittest
from unittest.mock import Mock
from pathlib import Path
from control_transport import database,workflow
from private_handoff import Ledger,sha


class Transport(unittest.TestCase):
    def test_role_and_column_order(self):
        db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        for file in ('custody.sql','handoff.sql'):
            db.executescript(Path(__file__).with_name(file).read_text())
        def send(method,path,body):
            rows=db.execute(body['sql'],body['params']).fetchall()
            return 200,dict(success=True,result=[dict(success=True,results=[
                dict(reversed(list(dict(r).items()))) for r in rows])])
        def role(name):
            return database(send,'12345678-1111-2222-3333-444444444444',name,1)
        register,stage=role('register'),role('staging')
        register(1,'manifest','a'*64,'b'*64,3)
        register(1,'manifest','c'*64,'d'*64,4)
        query='SELECT approval,digest,bytes FROM intents WHERE sequence=? AND kind=?'
        self.assertEqual(stage(query,(1,'manifest')),[('a'*64,'b'*64,3)])
        for sql,args in [(query,(2,'manifest')),('DELETE FROM intents',(1,)),('SELECT record FROM recovery WHERE sequence=?',(1,))]:
            with self.assertRaises(RuntimeError):
                stage(sql,args)
        ledger=Ledger(role('recovery'))
        ledger.reserve(1,b'{}')
        ledger.verified(1,sha(b'{}'))
        ledger.claim_dispatch(1,sha(b'{}'))
        with self.assertRaises(Exception):
            ledger.claim_dispatch(1,sha(b'{}'))

    def test_only_observed_missing_instance_allows_dispatch(self):
        request=Mock()
        env={'signed':{'sequence':1,'expires':time.time()+60}}
        client=workflow(request,env,lambda n,k:(1,'a'*64))
        base='/workflows/wa-maps-seal-request/instances'
        instance='wa-1-manifest-'+'a'*20
        path=base+'/'+instance
        for code in (10401,10400):
            request.return_value=404,dict(success=False,errors=[dict(code=code,message='workflows.api.error.instance.not_found')])
            if code==10400:
                self.assertIsNone(client('GET',path,None))
            else:
                with self.assertRaises(RuntimeError):
                    client('GET',path,None)
        with self.assertRaises(RuntimeError):
            client('GET',path+'b',None)
        request.return_value=201,dict(success=True,result=dict(id=instance))
        data=dict(instance_id=instance,params=dict(kind='manifest',envelope=env))
        self.assertEqual(client('POST',base,data)['id'],instance)
        with self.assertRaises(RuntimeError):
            client('POST',base,{**data,'extra':'bad'})
