"""Private supervisor adapter. No subprocess receives storage or repository credentials."""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess


def command(image, checkout, trust, inputs, out):
    if not re.fullmatch('sha256:[0-9a-f]{64}',image) or os.getuid() == 0:
        raise ValueError('require pinned local image and unprivileged user')
    cmd = ['/usr/bin/docker','run','--rm','-i','--pull=never','--network=none',
           '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges',
           '--log-driver=none','--pids-limit=48','--ulimit','core=0:0',
           '--user',f'{os.getuid()}:{os.getgid()}','--tmpfs',
           f'/tmp:rw,noexec,nosuid,nodev,size=3g,mode=0700,uid={os.getuid()},gid={os.getgid()}',
           '--entrypoint','/usr/bin/python3','--workdir','/reviewed']
    roots = []
    for source, target in [(checkout,'reviewed'),(trust,'policy'),(inputs,'input'),(out,'output')]:
        path = Path(source).resolve(strict=True)
        if (not path.is_dir() or ',' in str(path) or
            any(path.is_relative_to(r) or r.is_relative_to(path) for r in roots)):
            raise ValueError('invalid mounts')
        roots.append(path)
        mount = f'type=bind,src={path},dst=/{target}'
        cmd.extend(['--mount', mount if target=='output' else mount+',readonly'])
    return cmd+[image,'-IB','/reviewed/ops/offline_signer.py','/policy','/input','/output']


def exchange(cmd, read_seed):
    # The caller must independently authenticate the job before supplying this callback.
    with subprocess.Popen(cmd, stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env={'PATH':'/usr/bin:/bin'}, close_fds=True) as p:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(p.stdout,selectors.EVENT_READ)
                if not selector.select(1800) or os.read(p.stdout.fileno(),64)!=b'READY\n':
                    raise RuntimeError('signer refused input')
            seed = read_seed()
            if not isinstance(seed, bytes) or len(seed)!=32:
                raise RuntimeError('wrong key length')
            response,_ = p.communicate(seed,timeout=1800)
            if response or p.returncode:
                raise RuntimeError('signing failed')
        finally:
            if p.poll() is None:
                p.kill()


def seal(image, checkout, trust, inputs, out, read_seed, *, detached=None):
    cmd = command(image,checkout,trust,inputs,out)
    # Trusted supervisor supplies a fresh, immutable checkout without local Git overrides.
    policy = json.loads((Path(trust)/'policy.json').read_bytes())
    def git(*args):
        return subprocess.check_output(['/usr/bin/git',*args],cwd=checkout,
            env={'GIT_CONFIG_NOSYSTEM':'1','HOME':'/nonexistent','PATH':'/usr/bin:/bin'},
            stdin=subprocess.DEVNULL)
    if (not re.fullmatch('[a-f0-9]{40}',policy['commit']) or
        git('rev-parse','HEAD').decode().strip()!=policy['commit'] or
        git('status','--porcelain','--ignored') or any(Path(out).iterdir())):
        raise RuntimeError('refuse unreviewed signer or reused output')
    if policy.get('custody')=='wa-detached-v1':
        if read_seed is not None or detached is None:
            raise RuntimeError('detached service required')
        import detached_session
        pin=bytes.fromhex((Path(checkout)/'publisher.pub.hex').read_text().strip())
        if hashlib.sha256(pin).hexdigest()!=policy['pin']:
            raise RuntimeError('untrusted client key')
        detached_session.exchange(cmd,pin,policy['sequence'],*detached)
    else:
        if 'custody' in policy or detached is not None:
            raise RuntimeError('unexpected custody mode')
        exchange(cmd,read_seed)
    root = Path(out)
    if {p.name for p in root.iterdir()} != {'pending.zip','recovery.json'}:
        raise RuntimeError('incomplete handoff')
    for path in root.iterdir():
        if path.is_symlink() or not path.is_file():
            raise RuntimeError('unsafe handoff')
    # Re-verify the signed bundle and independently record recovery.json before storage.
    with (root/'pending.zip').open('rb') as f:
        digest = hashlib.file_digest(f,'sha256').hexdigest()
    record = json.loads((root/'recovery.json').read_bytes())
    if (record['pending'] != digest or record['commit'] != policy['commit']
            or record['sequence'] != policy['sequence']):
        raise RuntimeError('inconsistent handoff')
    return digest
