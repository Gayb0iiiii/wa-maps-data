"""Networkless Docker side. Only exact canonical messages and signatures cross the pipes."""
import os
import stat
import sys
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from protocol import require


class SignaturePipe:
    def __init__(self,pin,seq,expires):
        require(all(stat.S_ISFIFO(os.fstat(n).st_mode) for n in (0,1)),'private pipes required')
        self.key=Ed25519PublicKey.from_public_bytes(pin)
        self.expires=expires
        self.roles=iter(['manifest','channel']+(['initial'] if seq==1 else []))

    def sign(self,message):
        role=next(self.roles)
        require(time.time()<self.expires,'expired grant')
        sys.stdout.buffer.write(f'{role} {len(message)}\n'.encode()+message)
        sys.stdout.buffer.flush()
        sig=sys.stdin.buffer.read(64)
        require(len(sig)==64 and time.time()<self.expires,'bad or late reply')
        self.key.verify(sig,message)
        return sig
