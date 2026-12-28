"""Private R2 Standard checkpoint transport. No AWS IAM, listing or destructive methods."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

LIMIT = 768 * 1024**2
BUCKET = 'wa-maps-checkpoints'


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


class R2:
    def __init__(self, account, bucket, env):
        check(re.fullmatch('[a-f0-9]{32}', account) and re.fullmatch('[a-z0-9][a-z0-9-]{2,62}',bucket),
              'invalid R2 destination')
        self.cmd = ['aws','--region','auto','--endpoint-url',f'https://{account}.r2.cloudflarestorage.com',
                    '--no-cli-pager','--output','json','s3api']
        self.bucket = bucket
        self.env = {'PATH':'/usr/local/bin:/usr/bin:/bin','AWS_MAX_ATTEMPTS':'1',
                    'AWS_CONFIG_FILE':'/dev/null','AWS_SHARED_CREDENTIALS_FILE':'/dev/null',
                    'AWS_EC2_METADATA_DISABLED':'true','AWS_REQUEST_CHECKSUM_CALCULATION':'when_required',
                    'AWS_RESPONSE_CHECKSUM_VALIDATION':'when_required'}
        for name in ('AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN'):
            check(env.get(name),'temporary R2 credentials required')
            self.env[name] = env[name]

    def call(self, op, key, *args):
        check(op in ('put-object','get-object','head-object'), 'unsupported operation')
        result = subprocess.run([*self.cmd,op,'--bucket',self.bucket,'--key',key,*args],
                                env=self.env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=900)
        check(result.returncode == 0, 'R2 operation failed')
        return json.loads(result.stdout)

    def get(self,key,path,limit):
        size = self.call('head-object',key)['ContentLength']
        check(type(size) is int and 0 < size <= limit and not path.exists() and not path.is_symlink(),
              'invalid R2 length or destination')
        meta = self.call('get-object',key,'--range',f'bytes=0-{size-1}',str(path))
        check(meta.get('ContentRange')==f'bytes 0-{size-1}/{size}' and path.stat().st_size==size,
              'R2 read incomplete or changed')

    def create(self,key,path,expected,limit):
        check(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit
              and digest(path)==expected,'bad local checkpoint')
        try:
            self.call('put-object',key,'--if-none-match','*','--body',str(path))
        except (RuntimeError,subprocess.TimeoutExpired):
            # Duplicate, locked or ambiguous PUT. Never retry a write. Only exact durable bytes count.
            print('PUT unconfirmed. Reconciling with full readback.',file=sys.stderr)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            checkfile = Path(tmp)/'readback'
            self.get(key,checkfile,limit)
            check(digest(checkfile)==expected,'checkpoint conflict or corruption')


def layout(kind,seq,candidate):
    check(re.fullmatch('[1-9][0-9]{0,15}',seq) and int(seq)<2**53,'invalid sequence')
    if kind=='candidate':
        check(re.fullmatch('[a-f0-9]{64}',candidate),'invalid candidate digest')
        return f'builds/{candidate}.zip','candidate.zip',LIMIT
    if kind=='pending':
        return f'sequence/{seq}/pending.zip','pending.zip',LIMIT
    check(kind in ('prior','receipt') and (kind!='prior' or int(seq)>1),'invalid receipt')
    return f"sequence/{int(seq)-(kind=='prior')}/receipt.json",kind+'.json',4096


def main():
    os.umask(0o077)
    env=os.environ
    check(not any(k in env for k in ('WA_SIGN_SEED','WA_PUBLISH_TOKEN','WA_CONFIRM_TOKEN')),
          'storage credentials only')
    op,kind=sys.argv[1:]
    check((op,kind) in {('get','prior'),('get','pending'),('get','candidate'),
                        ('put','candidate'),('put','pending'),('put','receipt'),('restore','pending'),('restore','receipt')},'invalid operation')
    key,name,limit=layout(kind,env['WA_SEQUENCE'],env.get('WA_EXPECTED',''))
    path=Path(env['RUNNER_TEMP'])/name
    primary=env['R2_ACCOUNT']
    mirror=env.get('RECOVERY_ACCOUNT','')
    backup=env.get('RECOVERY_BUCKET','')
    if kind in ('pending','receipt','prior'):
        check(primary!=mirror and re.fullmatch('[a-f0-9]{32}', primary)
              and re.fullmatch('[a-f0-9]{32}', mirror),'independent account required')
        check(backup!=BUCKET,'distinct backup required')
    def recovery():
        return R2(mirror,backup,{k.removeprefix('BACKUP_'):v for k,v in env.items()
                                 if k.startswith('BACKUP_')})
    if op=='restore':
        # Separate operator action after an outage. No automatic failover or replace.
        check(re.fullmatch('[a-f0-9]{64}',env['WA_EXPECTED']),'missing independently held digest')
        recovery().get(key,path,limit)
        R2(primary,BUCKET,env).create(key,path,env['WA_EXPECTED'],limit)
    elif op=='put':
        expected=digest(path)
        # For signed data the storage worker receives a separate, pre-recorded
        # control-plane pin. Never derive approval from the file being uploaded.
        check(expected==env.get('WA_EXPECTED'),'local digest changed')
        if kind!='candidate':
            check(expected==env.get('WA_RECORDED_'+kind.upper()),'missing recovery pin')
        # Backup first. An interrupted primary PUT can be reconciled from the same bytes.
        if kind!='candidate':
            recovery().create(key,path,expected,limit)
        R2(primary,BUCKET,env).create(key,path,expected,limit)
        print(kind,'verified SHA-256',expected)
    else:
        R2(primary,BUCKET,env).get(key,path,limit)
        check(digest(path)==env.get('WA_EXPECTED'),'unexpected checkpoint')
        if kind in ('pending','prior'):
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                other=Path(tmp)/'pending'
                recovery().get(key,other,limit)
                check(digest(other)==env['WA_EXPECTED'],'backup mismatch')


if __name__=='__main__':
    main()
