"""Linux signing entrypoint. Run in a fresh networkless sandbox, never in a public job."""
import base64
import ctypes as ct
import errno
import os
from pathlib import Path
import re
import resource
import socket
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'data-tools'))
import hosted as h
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from protocol import canonical, parse, require, sha, integer, atomic


def deny_network():
    """Additional process guard. Not a replacement for a private sandbox."""
    lib = ct.CDLL('libseccomp.so.2')
    lib.seccomp_init.argtypes = [ct.c_uint32]
    lib.seccomp_init.restype = ct.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ct.c_char_p]
    lib.seccomp_rule_add.argtypes = [ct.c_void_p, ct.c_uint32, ct.c_int, ct.c_uint]
    lib.seccomp_load.argtypes = lib.seccomp_release.argtypes = [ct.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    require(ctx, 'seccomp unavailable')
    try:
        for name in (b'socket', b'socketpair', b'connect', b'accept', b'accept4',
                     b'io_uring_setup', b'pidfd_getfd', b'ptrace', b'process_vm_readv',
                     b'process_vm_writev'):
            nr = lib.seccomp_syscall_resolve_name(name)
            require(nr >= 0 and lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0) == 0,
                    'network filter rule unavailable')
        require(lib.seccomp_load(ctx) == 0, 'network filter unavailable')
    finally:
        lib.seccomp_release(ctx)
    for family in (socket.AF_INET, socket.AF_INET6, socket.AF_UNIX):
        try:
            with socket.socket(family):
                raise RuntimeError('network isolation failed')
        except PermissionError as e:
            require(e.errno == errno.EPERM, 'network isolation inconclusive')


def authorization(blob, authority, expected, seq, pin):
    env = parse(blob)
    require(set(env) == {'signed','signature'} and len(authority) == 32 and authority != pin,
            'invalid authority')
    a = env['signed']
    Ed25519PublicKey.from_public_bytes(authority).verify(
        base64.b64decode(env['signature'], validate=True), canonical(a))
    now = time.time()
    require(set(a) == {'baseline','candidate','commit','expires','initial_until','pin','purpose','sequence'}
            and a['purpose'] == 'wa-seal-v1' and a['commit'] == expected
            and re.fullmatch('[0-9a-f]{40}', expected)
            and integer(a['sequence'], 2**53-1) and a['sequence'] == seq
            and len(pin) == 32 and sha(pin) == a['pin']
            and all(re.fullmatch('[0-9a-f]{64}',a[k]) for k in ('candidate','baseline'))
            and type(a['expires']) is int and now < a['expires'] <= now+86400,
            'wrong or expired approval')
    until = a['initial_until']
    require((seq == 1 and type(until) is int and a['expires']+180 < until <= now+604800)
            or (seq > 1 and until is None), 'wrong ticket window')
    return a


class KeyPipe:
    def __init__(self, expires):
        self.expires = expires

    def __enter__(self):
        require(time.time() < self.expires and stat.S_ISFIFO(os.fstat(0).st_mode), 'key pipe required')
        # No key is requested until hosted.sign has independently rebuilt the plan.
        print('READY', flush=True)
        return sys.stdin.buffer

    def __exit__(self, *args):
        sys.stdin.buffer.close()


def run(trust, inputs, out):
    h.isolated()
    require(set(os.environ) <= {'PATH','HOME','LANG','LC_CTYPE','LC_ALL','HOSTNAME','TMPDIR'},
            'unexpected environment')
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/bin:/bin', HOME='/nonexistent', GIT_CONFIG_NOSYSTEM='1',
                      GIT_OPTIONAL_LOCKS='0')
    deny_network()
    def git(*args):
        return subprocess.check_output(['/usr/bin/git','-c','safe.directory='+str(ROOT),*args],
                                       cwd=ROOT, stdin=subprocess.DEVNULL)
    commit = git('rev-parse','HEAD').decode().strip()
    require(not git('status','--porcelain','--ignored'), 'dirty checkout')
    policy = parse(h.publish.read(trust/'policy.json', 4096))
    require(policy['commit'] == commit and integer(policy['sequence'], 2**53-1), 'untrusted checkout')
    seq = policy['sequence']
    pin = bytes.fromhex(h.publish.read(ROOT/'publisher.pub.hex', 128).decode().strip())
    require(sha(pin) == policy['pin'], 'untrusted map key')
    a = authorization(h.publish.read(inputs/'approval.json',4096),
                      bytes.fromhex(policy['authority']),commit,seq,pin)
    baseline = h.publish.read(inputs/'baseline.json',64*h.protocol.MIB)
    require(sha(baseline) == a['baseline'], 'unapproved baseline')
    old, previous = parse(baseline)
    require(not any(out.iterdir()), 'output must be empty')
    os.environ['WA_APPROVED_CANDIDATE'] = a['candidate']
    if seq == 1:
        os.environ['WA_INITIAL_UNTIL'] = str(a['initial_until'])
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        pending = Path(tmp)/'pending.zip'
        args = (inputs/'candidate.zip', pending, a['candidate'], commit, seq, pin, old, previous)
        if policy.get('custody') == 'wa-detached-v1':
            sys.path.insert(0,str(ROOT/"ops"))
            from detached import SignaturePipe
            digest = h.seal_checked(*args,lambda: SignaturePipe(pin,seq,a['expires']))
        else:
            require('custody' not in policy,'unknown signing mode')
            digest = h.sign(*args,KeyPipe(a['expires']))
        h.resume(pending, commit, seq, pin, 'inspect')
        record = h.recovery_record(pending, seq, commit, digest)
        require(time.time() < a['expires'], 'approval expired while sealing')
        os.link(pending, out/'pending.zip')
        atomic(out/'recovery.json', record)


if __name__ == '__main__':
    try:
        run(*(Path(p) for p in sys.argv[1:]))
    except Exception:
        raise SystemExit('Signing refused. Discard incomplete output.') from None
