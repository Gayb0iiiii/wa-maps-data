"""Offline file-backed fake. No AWS, network or cloud identity."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import rehearse as r


class Local(r.R2):
    def __init__(self, root):
        self.root=root
        self.keys=set()

    def call(self, op, key, *args):
        assert key.startswith('rehearsal/42-1/') and '..' not in key
        path=self.root/key
        if op=='put-object':
            assert args[:3]==('--if-none-match','*','--body')
            if path.exists():
                raise RuntimeError('already present')
            path.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(args[-1],path)
            self.keys.add(key)
            return {}
        size=path.stat().st_size
        if op=='head-object':
            return {'ContentLength':size}
        assert op=='get-object' and args[:2]==('--range',f'bytes=0-{size-1}')
        shutil.copyfile(path,args[-1])
        return {'ContentRange':f'bytes 0-{size-1}/{size}'}


class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store=Local(self.root)

    def test_roundtrip(self):
        verified=[]
        r.exercise(self.store,'42','1',verified.append)
        self.assertEqual(verified,['rehearsal/42-1/primary/small.bin'])
        self.assertEqual(len(self.store.keys),5)
        self.assertEqual(sum((self.root/p).stat().st_size for p in self.store.keys),540002048)
        self.assertEqual(r.digest(self.root/'rehearsal/42-1/primary/restore.bin'),
                         r.digest(self.root/'rehearsal/42-1/recovery/sample.bin'))

    def test_bad_prefix(self):
        for val in ('../sequence','0','01','2/3','-1',''):
            with self.assertRaises(RuntimeError):
                r.prefix('42',val)

    def test_anonymous_success_blocks_large_upload(self):
        with patch.object(r.http.client,'HTTPSConnection') as conn:
            conn.return_value.getresponse.return_value.status=200
            with self.assertRaisesRegex(RuntimeError,'anonymous'):
                r.exercise(self.store,'42','1',lambda key:r.anonymous_denied('a'*32,key))
        self.assertEqual(len(self.store.keys),2)

    def test_denial_only_logs_allowlisted_stage_and_status(self):
        import contextlib
        import io
        for reason in ('policy','sensitive-fixture'):
            with patch.object(r.http.client,'HTTPSConnection') as conn:
                response=conn.return_value.getresponse.return_value
                response.status=403
                response.getheader.return_value=reason
                output=io.StringIO()
                with contextlib.redirect_stdout(output), self.assertRaises(RuntimeError):
                    r.request('https://test.invalid/session','sensitive-fixture','POST')
                self.assertEqual(conn.return_value.request.call_args.args,('POST','/session'))
                response.read.assert_not_called()
                self.assertNotIn('sensitive-fixture',output.getvalue())
                self.assertIn('403',output.getvalue())
                self.assertEqual('policy' in output.getvalue(),reason=='policy')

    def test_identity_request_preserves_original_query(self):
        with patch.object(r.http.client,'HTTPSConnection') as conn:
            response=conn.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=b'{}'
            r.request('https://fixture.invalid/auth?x=1&audience=test','fixture','GET')
            self.assertEqual(conn.return_value.request.call_args.args,('GET','/auth?x=1&audience=test'))

    def test_anonymous_status_is_bounded_and_fails_closed(self):
        import contextlib
        import io
        for status in (200,301,400,401,403,404,429,500):
            with patch.object(r.http.client,'HTTPSConnection') as conn:
                response=conn.return_value.getresponse.return_value
                response.status=status
                response.read.return_value=b'Bad request'
                output=io.StringIO()
                with contextlib.redirect_stdout(output):
                    if status in (401,403):
                        r.anonymous_denied('a'*32,'fixture')
                    else:
                        with self.assertRaises(RuntimeError):
                            r.anonymous_denied('a'*32,'fixture')
                self.assertEqual(output.getvalue(),f'Anonymous HTTP status {status}\n')
                if status==400:
                    response.read.assert_called_once_with(1025)
                else:
                    response.read.assert_not_called()

    def test_only_exact_unsigned_r2_error_is_accepted_for_400(self):
        error=b'<Error><Code>InvalidArgument</Code><Message>Authorization</Message></Error>'
        with patch.object(r.http.client,'HTTPSConnection') as conn:
            response=conn.return_value.getresponse.return_value
            response.status=400
            for data in (error,b'<?xml version="1.0" encoding="UTF-8"?>\n'+error):
                response.read.return_value=data
                r.anonymous_denied('a'*32,'fixture')
            for data in (b'',b'<Error/>',error.replace(b'Authorization',b'Bucket'),
                         error.replace(b'InvalidArgument',b'InvalidRequest'),
                         error+b'payload',error+b' '*1024,b'<!DOCTYPE x>'+error):
                response.read.return_value=data
                with self.assertRaises(RuntimeError):
                    r.anonymous_denied('a'*32,'fixture')
            response.status=200
            response.read.return_value=error
            with self.assertRaises(RuntimeError):
                r.anonymous_denied('a'*32,'fixture')
