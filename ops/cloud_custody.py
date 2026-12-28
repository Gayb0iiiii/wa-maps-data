"""Trusted controller adapter. Accepts scoped database and workflow transports, never a map key."""
import base64
import hashlib
import json
import re
import time

from detached_session import CAPS


class Custody:
    def __init__(self, query, workflow, envelope, approved):
        self.query=query
        self.workflow=workflow
        self.envelope=envelope
        self.approved=approved
        record=envelope['signed']
        self.seq=record['sequence']
        self.expiry=record['expires']
        raw=json.dumps(record,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        self.grant=hashlib.sha256(raw).hexdigest()

    def invoke(self,seq,role,parts):
        if seq!=self.seq or role not in CAPS or not 1<=len(parts)<=16:
            raise ValueError('wrong signing scope')
        length,digest=self.approved(seq,role)
        if not 0<length<=CAPS[role] or not re.fullmatch('[0-9a-f]{64}',digest):
            raise ValueError('unapproved content')
        if len(parts)!=(length+524287)//524288 or self.expiry<=time.time():
            raise ValueError('invalid request')
        measured=hashlib.sha256()
        for i,part in enumerate(parts):
            data=base64.b64decode(part,validate=True)
            if len(data)!=min(524288,length-i*524288):
                raise ValueError('wrong part length')
            measured.update(data)
        if measured.hexdigest()!=digest:
            raise ValueError('unexpected input')
        # Do not create or amend an intent here. It must already have independent approval.
        rows=self.query('SELECT approval,digest,bytes FROM intents WHERE sequence=? AND kind=?',(seq,role))
        if len(rows)!=1 or tuple(rows[0])!=(self.grant,digest,length):
            raise ValueError('approval disagreement')
        for i,part in enumerate(parts):
            self.query('INSERT INTO message_parts VALUES (?,?,?,?) ON CONFLICT(sequence,kind,part) DO NOTHING',
                       (seq,role,i,part))
            saved=self.query('SELECT body FROM message_parts WHERE sequence=? AND kind=? AND part=?',(seq,role,i))
            if len(saved)!=1 or saved[0][0]!=part:
                raise ValueError('staging conflict')
        # One stable job ID. After an uncertain POST look up that ID before doing anything else.
        path='/workflows/wa-maps-seal-request/instances'
        instance=f'wa-{seq}-{role}-{digest[:20]}'
        def status():
            return self.workflow('GET',path+'/'+instance,None)
        run=status()  # transport returns None on a verified 404 only
        if run is None:
            self.workflow('POST',path,dict(instance_id=instance,params=dict(kind=role,envelope=self.envelope)))
            run=status()
        for _ in range(45):
            if time.time()>=self.expiry or run is None:
                break
            if run['status']=='complete':
                value=run['output']
                if value.get('status')!='signed':
                    break
                rows=self.query('SELECT approval,digest,signature FROM sealed WHERE sequence=? AND kind=?',(seq,role))
                if len(rows)!=1 or tuple(rows[0])!=(self.grant,digest,value['signature']):
                    raise ValueError('signature readback mismatch')
                return value  # detached_session and the offline signer each verify Ed25519
            if run['status'] not in ('queued','running','waiting'):
                break
            time.sleep(2)
            run=status()
        raise RuntimeError('signing incomplete, inspect the private workflow')
