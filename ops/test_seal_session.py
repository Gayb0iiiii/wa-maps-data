from pathlib import Path
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
import seal_session as s
import request_approval as request


class Session(unittest.TestCase):
    def test_exchange(self):
        key = Mock(return_value=b'x'*32)
        with self.assertRaises(RuntimeError):
            s.exchange([sys.executable,'-IBc',"print('DENIED')"],key)
        key.assert_not_called()
        s.exchange([sys.executable,'-IBc',"import sys;print('READY',flush=True);assert sys.stdin.buffer.read()==b'x'*32"],key)
        key.assert_called_once()
        for code in ("print('READY');print('unexpected')","print('READY');raise SystemExit(2)"):
            with self.assertRaises(RuntimeError):
                s.exchange([sys.executable,'-IBc',code],key)

    @patch('os.getuid',return_value=1000)
    def test_sandbox_flags(self, uid):
        with tempfile.TemporaryDirectory() as tmp:
            roots = [Path(tmp)/str(n) for n in range(4)]
            for r in roots:
                r.mkdir()
            image = 'sha256:'+'a'*64
            cmd = s.command(image,*roots)
            for flag in ('--network=none','--pull=never','--read-only','--cap-drop=ALL','--log-driver=none'):
                self.assertIn(flag,cmd)
            self.assertEqual(sum(x.endswith(',readonly') for x in cmd),3)
            self.assertEqual(cmd[cmd.index('--tmpfs')+1],
                             f'/tmp:rw,noexec,nosuid,nodev,size=3g,mode=0700,uid=1000,gid={os.getgid()}')
            self.assertNotIn('--env',cmd)
            with self.assertRaises(ValueError):
                s.command('latest',*roots)
            with self.assertRaises(ValueError):
                s.command(image,*roots[:3],roots[0])

    def test_ledger(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(Path(__file__).with_name('signing-approval.sql').read_text())
        insert = 'INSERT INTO approvals VALUES (?,?,?,?) ON CONFLICT(sequence) DO NOTHING'
        self.assertEqual(db.execute(insert,(1,'a','run','signed')).rowcount,1)
        self.assertEqual(db.execute(insert,(1,'b','other','forged')).rowcount,0)
        self.assertEqual(db.execute('SELECT envelope FROM approvals').fetchone(),('signed',))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(insert,(2,'b','run','other'))

    @patch('request_approval.request')
    @patch('builtins.print')
    def test_approval_exchange(self, log, http):
        env=dict(WA_APPROVAL_ISSUER='https://example.fixture.workers.dev',WA_RECORD_SHA256='a'*64,
                 ACTIONS_ID_TOKEN_REQUEST_URL='https://fixture.actions.githubusercontent.com/test?a=1',
                 ACTIONS_ID_TOKEN_REQUEST_TOKEN='fixture')
        http.side_effect=[{'value':'fixture.jwt.signature'},{'approved':True}]
        request.submit(env)
        self.assertIn('%2Fapprove%2F'+'a'*64,http.call_args_list[0].args[0])
        self.assertEqual(http.call_args.args,(env['WA_APPROVAL_ISSUER']+'/approve','fixture.jwt.signature','POST'))
        self.assertEqual(log.call_count,1)
        with self.assertRaises(RuntimeError):
            request.submit({**env,'WA_APPROVAL_ISSUER':'http://bad'})
