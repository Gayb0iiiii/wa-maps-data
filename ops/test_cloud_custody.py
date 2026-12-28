import base64
import hashlib
from pathlib import Path
import sqlite3
import time
import unittest
from unittest.mock import Mock
from cloud_custody import Custody


class Cloud(unittest.TestCase):
    def setUp(self):
        db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(Path(__file__).with_name('custody.sql').read_text())
        self.query=lambda s,p:db.execute(s,p).fetchall()
        self.raw=b'm'*524289
        self.parts=[base64.b64encode(p).decode() for p in (self.raw[:-1],self.raw[-1:])]
        self.digest=hashlib.sha256(self.raw).hexdigest()
        self.wf=Mock()
        self.client=Custody(self.query,self.wf,{'signed':{'sequence':1,'expires':time.time()+50}},
                            lambda seq,role:(len(self.raw),self.digest))
        self.params=(1,'manifest',self.client.grant,self.digest)

    def test_ambiguous_post_and_resume(self):
        self.query('INSERT INTO intents VALUES (?,?,?,?,?)',self.params+(len(self.raw),))
        self.wf.side_effect=[None,TimeoutError()]
        with self.assertRaises(TimeoutError):
            self.client.invoke(1,'manifest',self.parts)
        self.query('INSERT INTO sealed VALUES (?,?,?,?,?)',self.params+('fixture',))
        self.wf.side_effect=[{'status':'complete','output':{'status':'signed','signature':'fixture'}}]
        self.assertEqual(self.client.invoke(1,'manifest',self.parts)['signature'],'fixture')
        self.assertEqual([c.args[0] for c in self.wf.call_args_list],['GET','POST','GET'])

    def test_no_self_approval_or_overwrite(self):
        with self.assertRaises(ValueError):
            self.client.invoke(1,'manifest',self.parts)
        self.query('INSERT INTO intents VALUES (?,?,?,?,?)',self.params+(len(self.raw),))
        self.query('INSERT INTO message_parts VALUES (?,?,?,?)',(1,'manifest',0,'conflict'))
        with self.assertRaises(ValueError):
            self.client.invoke(1,'manifest',self.parts)
        with self.assertRaises(ValueError):
            self.client.invoke(1,'manifest',[self.parts[0],'AA=='])
        self.wf.assert_not_called()
