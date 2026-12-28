"""R2 transport contracts, no sockets, CLI, tokens or external services."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('checkpoints',Path(__file__).resolve().parents[1]/'ops/checkpoint.py')
cp=importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)


class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file=self.tmp/'pending.zip'
        self.file.write_bytes(b'reviewed')
        self.env={'WA_SEQUENCE':'1','RUNNER_TEMP':str(self.tmp),'WA_EXPECTED':cp.digest(self.file),
                  'WA_RECORDED_PENDING':cp.digest(self.file),
                  'R2_ACCOUNT':'a'*32}
        for var in ('AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN'):
            self.env[var]='synthetic'
        self.enterContext(patch.dict(os.environ,self.env,clear=True))
        self.enterContext(patch.object(cp.subprocess,'run',side_effect=self.cli))
        self.storage={}
        self.primary='sequence/1/pending.zip'
        self.recovery='sequence/1/recovery/pending.zip'
        self.writes=[]
        self.lost=False
        self.fail=False

    def cli(self,args,env,**kwargs):
        def arg(k):return args[args.index(k)+1]
        key=arg('--key')
        bucket=arg('--bucket')
        self.assertEqual(bucket,cp.BUCKET)
        self.assertEqual(arg('--endpoint-url'),'https://'+'a'*32+'.r2.cloudflarestorage.com')
        self.assertEqual(arg('--region'),'auto')
        self.assertEqual(env['AWS_SESSION_TOKEN'],'synthetic')
        self.assertNotIn('WA_SIGN_SEED',env)
        self.assertFalse(any('synthetic' in a for a in args))
        for flag in ['--expected-bucket-owner','--checksum-sha256','--server-side-encryption']:
            self.assertNotIn(flag,args)
        self.assertEqual(env['AWS_MAX_ATTEMPTS'],'1')
        method=arg('s3api')
        storage=self.storage
        error=False
        response={}
        if method=='put-object':
            self.writes.append(key)
            self.assertEqual(arg('--if-none-match'),'*')
            if key in storage or self.fail:
                error=True
            else:
                storage[key]=Path(arg('--body')).read_bytes()
                if self.lost:
                    raise subprocess.TimeoutExpired(args,900)
        elif method=='head-object':
            if key not in storage:error=True
            else:response={'ContentLength':len(storage[key])}
        else:
            self.assertEqual(method,'get-object')
            raw=storage[key]
            self.assertEqual(arg('--range'),f'bytes=0-{len(raw)-1}')
            Path(args[-1]).write_bytes(raw)
            response={'ContentRange':f'bytes 0-{len(raw)-1}/{len(raw)}'}
        return subprocess.CompletedProcess(args,int(error),stdout=json.dumps(response).encode())

    def invoke(self,op,kind='pending'):
        with patch.object(sys,'argv',['checkpoint.py',op,kind]):
            mask=os.umask(0o077)
            try:cp.main()
            finally:os.umask(mask)

    def test_lost_response_duplicate_and_independent_restore(self):
        self.lost=True
        self.invoke('put')
        self.assertEqual(self.writes,[self.recovery,self.primary])
        self.assertEqual(self.storage,{self.recovery:b'reviewed', self.primary:b'reviewed'})
        self.invoke('put')
        self.file.unlink()
        self.invoke('get')
        self.assertEqual(self.file.read_bytes(),b'reviewed')
        self.file.unlink()
        del self.storage[self.primary]
        self.invoke('restore')
        self.assertEqual(self.storage[self.primary],self.storage[self.recovery])

    def test_conflicting_primary_and_corrupt_backup(self):
        self.invoke('put')
        key='sequence/1/pending.zip'
        self.storage[key]=b'modified'
        with self.assertRaisesRegex(RuntimeError,'conflict'):
            self.invoke('put')
        self.assertEqual(self.storage[key],b'modified')
        self.file.unlink()
        self.storage[self.recovery]=b'modified'
        before=len(self.writes)
        with self.assertRaisesRegex(RuntimeError,'bad local'):
            self.invoke('restore')
        self.assertEqual(len(self.writes),before)
        self.assertFalse(self.file.exists())

    def test_failed_backup_never_reaches_primary(self):
        self.fail=True
        with self.assertRaises(RuntimeError):self.invoke('put')
        self.assertEqual(self.writes,[self.recovery])

    def test_digest_namespace_receipt_and_unsafe_selectors(self):
        h=cp.digest(self.file)
        self.assertEqual(cp.layout('candidate','1',h)[0],'builds/'+h+'.zip')
        self.assertEqual(cp.layout('prior','2','')[0],cp.layout('receipt','1','')[0])
        for kind,seq,candidate in [('prior','1',''),('candidate','2','../x'),('pending','01','')]:
            with self.assertRaises(RuntimeError):cp.layout(kind,seq,candidate)
        os.environ['RECOVERY_ACCOUNT']='a'*32
        with self.assertRaises(RuntimeError):self.invoke('put')
        self.assertFalse(self.writes)

    def test_readback_limit_wrong_digest_and_missing_session(self):
        os.environ['WA_EXPECTED']='0'*64
        with self.assertRaises(RuntimeError):self.invoke('put')
        self.assertFalse(self.writes)
        del os.environ['AWS_SESSION_TOKEN']
        with self.assertRaises(RuntimeError):cp.R2('a'*32,cp.BUCKET,os.environ)
        with patch.object(cp.R2,'call',return_value={'ContentLength':cp.LIMIT+1}) as call:
            with self.assertRaises(RuntimeError):
                cp.R2('a'*32,cp.BUCKET,self.env).get('key',self.tmp/'out',cp.LIMIT)
            self.assertEqual(call.call_count,1)

    def test_missing_independent_pins_block_both_writes(self):
        del os.environ['WA_RECORDED_PENDING']
        (self.tmp/'receipt.json').write_bytes(self.file.read_bytes())
        for kind in ('pending','receipt'):
            for pin in ('','0'*64):
                with patch.dict(os.environ,{'WA_RECORDED_'+kind.upper():pin}),self.assertRaises(RuntimeError):
                    self.invoke('put',kind)
        self.assertFalse(self.writes)

    def test_prior_requires_pinned_identical_backup(self):
        data=self.file.read_bytes()
        (self.tmp/'receipt.json').write_bytes(data)
        os.environ['WA_RECORDED_RECEIPT']=cp.digest(self.file)
        self.invoke('put','receipt')
        os.environ['WA_SEQUENCE']='2'
        self.storage['sequence/1/recovery/receipt.json']=b'wrong'
        with self.assertRaisesRegex(RuntimeError,'backup mismatch'):
            self.invoke('get','prior')
        self.assertFalse((self.tmp/'prior.json').exists())
        os.environ['WA_EXPECTED']='c'*64
        with self.assertRaisesRegex(RuntimeError,'unexpected checkpoint'):
            self.invoke('get','prior')

    def test_storage_rejects_mixed_roles_before_writes(self):
        for name in ('WA_SIGN_SEED','WA_PUBLISH_TOKEN','WA_CONFIRM_TOKEN'):
            with patch.dict(os.environ,{name:'fixture'}),self.assertRaises(RuntimeError):
                self.invoke('put')
        self.assertFalse(self.writes)

    def test_failure_between_copies_restores_using_preexisting_pin(self):
        expected=os.environ['WA_RECORDED_PENDING']
        original=cp.R2.create
        def interrupted(store,*args):
            if args[0]==self.primary:
                raise RuntimeError('primary outage')
            original(store,*args)
        with patch.object(cp.R2,'create',interrupted),self.assertRaisesRegex(RuntimeError,'outage'):
            self.invoke('put')
        self.assertEqual(self.writes,[self.recovery])
        self.file.unlink()
        os.environ['WA_EXPECTED']=expected
        self.invoke('restore')
        self.assertEqual(self.storage[self.primary],self.storage[self.recovery])

    def test_no_visible_pending_file_on_failed_verify_or_transfer(self):
        self.invoke('put')
        saved=self.file.read_bytes()
        with self.assertRaises(RuntimeError):
            self.invoke('get')
        self.assertEqual(self.file.read_bytes(),saved)
        self.file.unlink()
        with patch.dict(os.environ,WA_EXPECTED='b'*64), self.assertRaisesRegex(RuntimeError,'unexpected'):
            self.invoke('get')
        self.assertFalse(self.file.exists())
        self.storage[self.recovery]=b'corrupt'
        with self.assertRaisesRegex(RuntimeError,'backup mismatch'):
            self.invoke('get')
        self.assertFalse(self.file.exists())
        self.storage[self.recovery]=saved
        self.invoke('get')
        self.assertEqual(self.file.read_bytes(),saved)

    def test_partial_read_never_promoted_to_pending(self):
        self.file.unlink()
        def partial(store,key,path,limit):
            path.write_bytes(b'partial')
            raise subprocess.TimeoutExpired('get-object',900)
        with patch.object(cp.R2,'get',partial), self.assertRaises(subprocess.TimeoutExpired):
            self.invoke('get')
        self.assertFalse(self.file.exists())
        self.assertEqual(list(self.tmp.iterdir()),[])
