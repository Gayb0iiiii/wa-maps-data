"""Five synthetic keys only. No real data, signing, publication or delete operations."""
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.parse

from checkpoint import R2, BUCKET, check, digest

SMALL = 1024
SAMPLE = 180_000_000


def prefix(run, attempt):
    check(all(re.fullmatch('[1-9][0-9]{0,19}', n) for n in (run, attempt)), 'invalid run')
    return f'rehearsal/{run}-{attempt}/'


def progress(stage):
    # Only call with constant labels. Do not log exception text, URLs or responses.
    print('Checking '+stage,flush=True)


def request(url, bearer, method):
    parsed = urllib.parse.urlsplit(url)
    check(parsed.scheme == 'https' and parsed.netloc == parsed.hostname, 'invalid endpoint')
    conn = http.client.HTTPSConnection(parsed.hostname, timeout=20)
    try:
        target = parsed.path + ('?' + parsed.query if parsed.query else '')
        conn.request(method, target, headers={'Authorization':'Bearer '+bearer})
        response = conn.getresponse()
        if response.status != 200:
            print('HTTP status',int(response.status),flush=True)
            if method=='POST':
                reason=response.getheader('X-WA-Stage')
                if reason in ('route','identity','policy','reservation','session'):
                    print('Issuer stopped at',reason,flush=True)
            raise RuntimeError('authorisation failed')
        data = response.read(32769)
        check(len(data)<=32768, 'bad response')
        return json.loads(data)
    finally:
        conn.close()


def session(env):
    progress('issuer configuration')
    issuer = env['WA_REHEARSAL_ISSUER']
    check(re.fullmatch(r'https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev',issuer), 'invalid issuer')
    return exchange(env, issuer, issuer+'/session')


def exchange(env, audience, target):
    progress('GitHub identity endpoint')
    endpoint = env['ACTIONS_ID_TOKEN_REQUEST_URL']
    check(urllib.parse.urlsplit(endpoint).hostname.endswith('.actions.githubusercontent.com'),
          'unexpected identity endpoint')
    url = endpoint + ('&' if '?' in endpoint else '?') + 'audience=' + urllib.parse.quote(audience,safe='')
    progress('GitHub identity request')
    token = request(url,env['ACTIONS_ID_TOKEN_REQUEST_TOKEN'],'GET')['value']
    progress('identity response format')
    check(re.fullmatch(r'[A-Za-z0-9_.-]+',token),'invalid token')
    print('::add-mask::'+token,flush=True)
    progress('Worker exchange')
    data = request(target,token,'POST')
    progress('temporary session format')
    check(data['account']==env['R2_ACCOUNT'], 'account mismatch')
    creds = {}
    for name in ('AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN'):
        value=data[name]
        check(re.fullmatch(r'[A-Za-z0-9+/=_.-]+',value),'invalid credential format')
        print('::add-mask::'+value,flush=True)
        creds[name]=value
    return R2(data['account'],BUCKET,creds)


# R2's unsigned S3 GET on a known, authenticated object returns this error.
# Match only this envelope. Never interpret a generic 400 as access denial.
MISSING_AUTH = re.compile(
    rb'(?:<\?xml version="1\.0"(?: encoding="(?:UTF-8|utf-8)")?\?>\s*)?'
    rb'<Error>\s*<Code>InvalidArgument</Code>\s*'
    rb'<Message>Authorization</Message>\s*</Error>\s*'
)


def anonymous_denied(account,key):
    conn=http.client.HTTPSConnection(account+'.r2.cloudflarestorage.com',timeout=15)
    try:
        conn.request('GET','/'+BUCKET+'/'+key)
        response=conn.getresponse()
        status=response.status
        print('Anonymous HTTP status',int(status),flush=True)
        if status==400:
            data=response.read(1025)
            check(len(data)<=1024 and MISSING_AUTH.fullmatch(data),'unrecognized anonymous error')
            print('R2 rejected missing Authorization',flush=True)
        else:
            check(status in (401,403),'anonymous denial unconfirmed')
    finally:
        conn.close()


def exercise(store,run,attempt,deny):
    base=prefix(run,attempt)
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for name,size in [('small.bin',SMALL),('sample.bin',SAMPLE)]:
            path=root/name
            with path.open('xb') as out:
                chunk=b'WA-test-'*131072
                for offset in range(0,size,len(chunk)):
                    out.write(chunk[:min(size-offset,len(chunk))])
            expected=digest(path)
            print(name,size,expected,flush=True)
            backup=base+'recovery/'+name
            primary=base+'primary/'+name
            progress('recovery write and readback')
            store.create(backup,path,expected,size)
            # Start from the recovery copy after discarding the local input.
            path.unlink()
            progress('recovery reload')
            store.get(backup,path,size)
            check(digest(path)==expected,'recovery mismatch')
            progress('primary write and readback')
            store.create(primary,path,expected,size)
            if name=='small.bin':
                progress('anonymous denial')
                deny(primary)
                progress('duplicate conditional write')
                store.create(primary,path,expected,size)
                other=root/'other'
                other.write_bytes(b'x'*size)
                try:
                    progress('conflicting write')
                    store.create(primary,other,digest(other),size)
                except RuntimeError as exc:
                    if str(exc)!='checkpoint conflict or corruption':
                        raise
                else:
                    raise RuntimeError('conflicting write succeeded')
                checkfile=root/'unchanged'
                progress('original after conflict')
                store.get(primary,checkfile,size)
                check(digest(checkfile)==expected,'primary changed')
            else:
                progress('restore write and readback')
                store.create(base+'primary/restore.bin',path,expected,size)
    print('Verified five synthetic objects')


def main():
    os.umask(0o077)
    env=os.environ
    progress('approved run context')
    check(env['GITHUB_REPOSITORY']=='Gayb0iiiii/wa-maps-data' and env['GITHUB_REF']=='refs/heads/main'
          and env['GITHUB_REF_PROTECTED']=='true' and env['GITHUB_EVENT_NAME']=='workflow_dispatch'
          and env['GITHUB_SHA']==env['WA_APPROVED_COMMIT'], 'unapproved run')
    progress('credential separation')
    check(not any(k.startswith(('AWS_', 'BACKUP_', 'WA_SIGN_', 'WA_PUBLISH_', 'WA_CONFIRM_'))
                  for k in env),'mixed credentials')
    prefix(env['GITHUB_RUN_ID'],env['GITHUB_RUN_ATTEMPT'])
    progress('AWS CLI v2')
    check(subprocess.check_output(['aws','--version'],text=True).startswith('aws-cli/2.'),'requires AWS CLI v2')
    exercise(session(env),env['GITHUB_RUN_ID'],env['GITHUB_RUN_ATTEMPT'],
             lambda key: anonymous_denied(env['R2_ACCOUNT'],key))


if __name__=='__main__':
    try:
        main()
    except Exception:
        raise SystemExit('Storage rehearsal failed. No automatic retry.') from None
