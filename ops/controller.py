"""Controller for an independently approved sequence. Never accepts a seed or raw signing request."""
import base64
from pathlib import Path
import tempfile
import time

from cloud_custody import Custody
from detached_session import CAPS
import offline_signer
from offline_signer import h, Ed25519PublicKey
import private_handoff
import seal_session
from protocol import canonical, parse, require, sha


def prepare(folder, inputs, a):
    src=inputs/'candidate.zip'
    baseline=h.publish.read(inputs/'baseline.json',64*h.protocol.MIB)
    require(sha(baseline)==a['baseline'],'baseline differs')
    old,previous=parse(baseline)
    seq=a['sequence']
    require(src.is_file() and not src.is_symlink() and src.stat().st_size<=h.MAX
            and private_handoff.checkpoint.digest(src)==a['candidate'],'candidate differs')
    h.unpack(src,folder,h.META)
    body=parse((folder/'target.json').read_bytes())
    h.validate(folder,body,a['commit'],seq)
    donors=inputs/'donors'/('starter' if seq==1 else f'sequence-{seq-1}')
    h.recheck(folder,body,old,previous,donors)
    h.verify_budget(body,parse((folder/'audit.json').read_bytes()))
    return body


def messages(folder,body,a,pin):
    # Each successor depends on the previous *verified* signature. Nothing is
    # taken from the sandbox's request, including the initial database digest.
    target=yield 'manifest',canonical(body)
    signed=h.manifest.envelope(body,lambda _:target)
    pointer=h.manifest.pointer(body,len(signed),sha(signed))
    reply=yield 'channel',canonical(pointer)
    channel=h.manifest.envelope(pointer,lambda _:reply)
    h.protocol.manifest(signed,h.protocol.channel(channel,pin),pin)
    if a['sequence']==1:
        with tempfile.TemporaryDirectory() as tmp:
            _,digest,size=h.publish.database(folder,body,signed,Path(tmp))
        require(size<=500_000_000 and time.time()+180<a['initial_until'],'initial offer unavailable')
        ticket={k:body[k] for k in h.protocol.COMMON}
        ticket.update(purpose='wa-initial-v1',expires=a['initial_until'],archive_sha256=digest,
                      archive_size=size,channel=base64.b64encode(channel).decode())
        yield 'initial',canonical(ticket)


def seal(image,checkout,trust,inputs,out,*,register,query,workflow,head):
    """register is a separate insert-only role. query cannot create or update intents."""
    h.isolated()
    policy=parse(h.publish.read(trust/'policy.json',4096))
    pin=bytes.fromhex(h.publish.read(checkout/'publisher.pub.hex',128).decode().strip())
    require(policy.get('custody')=='wa-detached-v1' and sha(pin)==policy['pin']
            and head()==policy['commit'],'untrusted policy or stale checkout')
    approval=h.publish.read(inputs/'approval.json',4096)
    seq=policy['sequence']
    a=offline_signer.authorization(approval,bytes.fromhex(policy['authority']),policy['commit'],seq,pin)
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        body=prepare(folder,inputs,a)
        stream=messages(folder,body,a,pin)
        current=next(stream)
        def expected(n,kind):
            require(current and n==seq and kind==current[0],'unexpected order')
            return len(current[1]),sha(current[1])
        client=Custody(query,workflow,parse(approval),expected)
        def invoke(n,kind,parts):
            nonlocal current
            size,digest=expected(n,kind)
            require(0<size<=CAPS[kind] and time.time()<a['expires'] and
                    head()==a['commit'],'expired or superseded')
            register(seq,kind,client.grant,digest,size)
            result=client.invoke(n,kind,parts)
            sig=base64.b64decode(result['signature'],validate=True)
            Ed25519PublicKey.from_public_bytes(pin).verify(sig,current[1])
            try:
                current=stream.send(sig)
            except StopIteration:
                current=None
            return result
        seal_session.seal(image,checkout,trust,inputs,out,None,detached=(a['expires'],expected,invoke))
        require(current is None and head()==a['commit'] and time.time()<a['expires'],'incomplete seal')
    return private_handoff.verify_pending(out,pin,approval,policy)


def stage(image,checkout,trust,inputs,out,*,register,query,workflow,head,ledger,open_storage):
    raw=seal(image,checkout,trust,inputs,out,register=register,query=query,workflow=workflow,head=head)
    policy=parse(h.publish.read(trust/'policy.json',4096))
    pin=bytes.fromhex((checkout/'publisher.pub.hex').read_text().strip())
    approval=h.publish.read(inputs/'approval.json',4096)
    require(head()==policy['commit'] and raw==private_handoff.verify_pending(out,pin,approval,policy),
            'handoff changed')
    return private_handoff.stage(out,pin,approval,policy,ledger,open_storage)


def cloud_stage(image,checkout,trust,inputs,out,*,signing_db,recovery_db,register_api,
                staging_api,recovery_api,workflow_api,head,storage):
    """Wire the private transports. No release token, raw SQL input or signing key."""
    import control_transport as transport
    policy=parse(h.publish.read(trust/'policy.json',4096))
    seq=policy['sequence']
    envelope=parse(h.publish.read(inputs/'approval.json',4096))
    require(signing_db!=recovery_db and envelope['signed']['sequence']==seq,'invalid service scope')
    register=transport.database(register_api,signing_db,'register',seq)
    query=transport.database(staging_api,signing_db,'staging',seq)
    ledger=private_handoff.Ledger(transport.database(recovery_api,recovery_db,'recovery',seq))
    def lookup(n,kind):
        rows=query('SELECT approval,digest,bytes FROM intents WHERE sequence=? AND kind=?',(n,kind))
        require(len(rows)==1 and rows[0][0]==sha(canonical(envelope['signed'])),'wrong authorization')
        return rows[0][2],rows[0][1]
    workflow=transport.workflow(workflow_api,envelope,lookup)
    def open_storage(n,digest):
        # The storage broker must independently read the reserved recovery record
        # and budget reservation before issuing temporary exact-path credentials.
        raw=ledger.read(n)
        require(n==seq and parse(raw)['pending']==digest,'unrecorded pending')
        account,session=storage(n,sha(raw),digest)
        cp=private_handoff.checkpoint
        return cp.R2(account,cp.BUCKET,session)
    return stage(image,checkout,trust,inputs,out,register=register,query=query,workflow=workflow,
                 head=head,ledger=ledger,open_storage=open_storage)
