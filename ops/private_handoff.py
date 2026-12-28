"""Private controller. Keep the key pipe, storage and release jobs in separate processes."""
from pathlib import Path
import os
import stat
import tempfile
import time
import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import checkpoint
import offline_signer
import seal_session
from offline_signer import h
from protocol import canonical, parse, require, sha


def key_reader(fd, pin):
    """Trusted manager supplies a dedicated inherited FIFO, never an argument or env value."""
    require(fd > 2 and stat.S_ISFIFO(os.fstat(fd).st_mode) and not os.get_inheritable(fd),
            'private pipe required')
    used = False
    def read():
        nonlocal used
        require(not used, 'key already consumed')
        used = True
        with os.fdopen(fd,'rb',closefd=False) as stream:
            seed = stream.read(33)
        require(len(seed)==32 and sha(h.Ed25519PrivateKey.from_private_bytes(seed)
                                    .public_key().public_bytes_raw())==pin, 'wrong key')
        return seed
    return read


def seal(image, checkout, trust, inputs, out, fd):
    h.isolated()
    require(not any(k.startswith(('ACTIONS_', 'CF_', 'CLOUDFLARE_')) for k in os.environ),
            'remove control credentials')
    policy = parse(h.publish.read(trust/'policy.json',4096))
    try:
        read = key_reader(fd, policy['pin'])
        return seal_session.seal(image,checkout,trust,inputs,out,read)
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def verify_pending(folder, pin, approval, policy):
    """Use independently pinned trust data. Do not rely on the signer's success flag."""
    seq, commit = policy['sequence'],policy['commit']
    require(policy['pin']==sha(pin),'untrusted pin')
    a = offline_signer.authorization(approval,bytes.fromhex(policy['authority']),commit,seq,pin)
    pending = folder/'pending.zip'
    require(pending.is_file() and not pending.is_symlink() and pending.stat().st_size<=h.MAX,
            'bad pending')
    digest = checkpoint.digest(pending)
    h.resume(pending,commit,seq,pin,'inspect')
    # Recreate the exact unsigned input from the signed checkpoint. A different
    # valid checkpoint for the same sequence must not satisfy the approval.
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        h.unpack(pending,root,h.signed_files(seq))
        signed=h.publish.read(root/'manifest.json',8*h.protocol.MIB)
        body=h.protocol.verify(signed,pin)
        (root/'target.json').write_bytes(canonical(body))
        require(h.pack(root,root/'candidate.zip',h.META)==a['candidate'],'unapproved target')
        if seq==1:
            ticket=h.protocol.verify(h.publish.read(root/'initial.json',128*1024),pin)
            _,archive_hash,size=h.publish.database(root,body,signed,root)
            require(ticket['purpose']=='wa-initial-v1' and ticket['expires']==a['initial_until']
                    and time.time()+180<ticket['expires'] and size<=500_000_000
                    and all(canonical(ticket[k])==canonical(body[k]) for k in h.protocol.COMMON)
                    and ticket['archive_size']==size and ticket['archive_sha256']==archive_hash
                    and base64.b64decode(ticket['channel'],validate=True)==(root/'channel.json').read_bytes(),
                    'initial ticket mismatch')
    expected=h.recovery_record(pending,seq,commit,digest)
    require(h.publish.read(folder/'recovery.json',4096)==expected and checkpoint.digest(pending)==digest,
            'bad recovery handoff')
    return expected


def stage(folder, pin, approval, policy, ledger, open_storage):
    """The controller has no signing key. Storage grants arrive after independent readback."""
    h.isolated()
    record=verify_pending(folder,pin,approval,policy)
    seq=policy['sequence']
    ledger.reserve(seq,record)  # conditional insert only, never replace
    require(ledger.read(seq)==record,'recovery record not durable')
    data=parse(record)
    store=open_storage(seq,data['pending'])
    for suffix in ('recovery/pending.zip','pending.zip'):
        store.create(f'sequence/{seq}/{suffix}',folder/'pending.zip',data['pending'],checkpoint.LIMIT)
    require(ledger.read(seq)==record,'ledger changed')
    ledger.verified(seq,sha(record))
    require(ledger.ready(seq)==sha(record),'readback status missing')
    return data


def dispatch_once(record, ledger, checked_head, grant, dispatch, *, policy):
    """Only an independently approved, verified handoff can request the resume operation."""
    seq=record['sequence']
    raw=canonical(record)
    require(type(seq) is int and 0<seq<2**53,'invalid sequence')
    require(ledger.read(seq)==raw and checked_head()==record['commit'],'stale handoff')
    digest=sha(raw)
    require(ledger.ready(seq)==digest, 'unverified handoff')
    # policy comes from independently mounted trust data, never the job or candidate.
    require(type(policy['sequence']) is int and policy['sequence']==seq
            and policy['commit']==record['commit'], 'wrong controller policy')
    authority=bytes.fromhex(policy['authority'])
    require(len(authority)==32 and sha(authority)!=policy['pin'], 'invalid approval authority')
    require(type(grant) is bytes and 0<len(grant)<=4096,'missing publication approval')
    env=parse(grant)
    require(type(env) is dict and set(env)=={'signed','signature'}, 'invalid dispatch grant')
    body=env['signed']
    Ed25519PublicKey.from_public_bytes(authority).verify(
        base64.b64decode(env['signature'],validate=True),canonical(body))
    now=time.time()
    require(type(body) is dict and type(body.get('expires')) is int
            and now<body['expires']<=now+86400 and canonical(body)==canonical(dict(
                purpose='wa-resume-v1',repository='Gayb0iiiii/wa-maps-data',sequence=seq,
                commit=record['commit'],pin=policy['pin'],recovery=digest,expires=body['expires'])),
            'invalid or expired dispatch grant')
    ledger.claim_dispatch(seq,digest)  # unique durable claim BEFORE the network call
    # An ambiguous response requires inspection/confirmation, never a blind second dispatch.
    return dispatch('wa-publisher.yml','main',{'operation':'resume','sequence':str(seq)})


class Ledger:
    """SQL adapter for a separate, durable database. Never store it beside the map objects."""
    def __init__(self, query):
        self.query=query

    def reserve(self,seq,record):
        self.query('INSERT INTO recovery VALUES (?,?) ON CONFLICT(sequence) DO NOTHING',
                   (seq,record.decode()))
        require(self.read(seq)==record,'conflicting checkpoint')

    def read(self,seq):
        rows=self.query('SELECT record FROM recovery WHERE sequence=?',(seq,))
        return rows[0][0].encode() if rows else None

    def verified(self,seq,digest):
        require(sha(self.read(seq))==digest,'unexpected grant')
        self.query('INSERT INTO verified VALUES (?,?) ON CONFLICT(sequence) DO NOTHING',(seq,digest))

    def ready(self,seq):
        rows=self.query('SELECT digest FROM verified WHERE sequence=?',(seq,))
        return rows[0][0] if rows else None

    def claim_dispatch(self,seq,digest):
        rows=self.query('INSERT INTO dispatched SELECT sequence,digest FROM verified WHERE sequence=? AND digest=? ON CONFLICT(sequence) DO NOTHING RETURNING digest',(seq,digest))
        require(len(rows)==1 and rows[0][0]==digest,'dispatch already claimed or unverified')
