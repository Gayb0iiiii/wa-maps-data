"""Signature-only supervisor. No map key, seed or storage tokens go into Docker."""
import base64
import hashlib
import os
import selectors
import subprocess
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CAPS={'manifest':8388608-114,'channel':65536-114,'initial':131072-114}


def read_exact(stream,size,deadline):
    data=bytearray()
    with selectors.DefaultSelector() as sel:
        sel.register(stream, selectors.EVENT_READ)
        while len(data)<size:
            remain=deadline-time.monotonic()
            if remain<=0 or not sel.select(remain):
                raise TimeoutError('signing pipe timeout')
            chunk=os.read(stream.fileno(),min(size-len(data),65536))
            if not chunk:
                raise RuntimeError('incomplete signing request')
            data.extend(chunk)
    return bytes(data)


def exchange(cmd,pin,sequence,expires,approved,invoke):
    """approved and invoke must be provided by independently authenticated services."""
    public=Ed25519PublicKey.from_public_bytes(pin)
    roles=['manifest','channel']+(['initial'] if sequence==1 else [])
    deadline=time.monotonic()+min(1800,expires-time.time())
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env={'PATH':'/usr/bin:/bin'},close_fds=True) as p:
        try:
            for role in roles:
                header=b''
                while not header.endswith(b'\n') and len(header)<32:
                    header+=read_exact(p.stdout,1,deadline)
                length=int(header.split()[1])
                if header!=f'{role} {length}\n'.encode() or not 0<length<=CAPS[role]:
                    raise RuntimeError('invalid signing request')
                data=read_exact(p.stdout,length,deadline)
                digest=hashlib.sha256(data).hexdigest()
                if approved(sequence,role)!=(length,digest) or time.monotonic()>=deadline:
                    raise RuntimeError('unapproved signing input')
                parts=[base64.b64encode(data[i:i+524288]).decode() for i in range(0,length,524288)]
                reply=invoke(sequence,role,parts)
                if reply.get('status')!='signed' or time.monotonic()>=deadline:
                    raise RuntimeError('signing unavailable')
                sig=base64.b64decode(reply['signature'],validate=True)
                public.verify(sig,data)
                p.stdin.write(sig)
                p.stdin.flush()
            tail,_=p.communicate(timeout=max(0,deadline-time.monotonic()))
            if p.returncode or tail:
                raise RuntimeError('invalid signing handoff')
        finally:
            if p.poll() is None:
                p.kill()
