"""Private controller transports. Scope each authenticated request capability outside the runner."""
import re
import time
from cloud_custody import CAPS

REGISTER='INSERT INTO intents VALUES (?,?,?,?,?) ON CONFLICT(sequence,kind) DO NOTHING'
STAGING={
    'SELECT approval,digest,bytes FROM intents WHERE sequence=? AND kind=?':('approval','digest','bytes'),
    'INSERT INTO message_parts VALUES (?,?,?,?) ON CONFLICT(sequence,kind,part) DO NOTHING':(),
    'SELECT body FROM message_parts WHERE sequence=? AND kind=? AND part=?':('body',),
    'SELECT approval,digest,signature FROM sealed WHERE sequence=? AND kind=?':('approval','digest','signature')}
RECOVERY={
    'INSERT INTO recovery VALUES (?,?) ON CONFLICT(sequence) DO NOTHING':(),
    'SELECT record FROM recovery WHERE sequence=?':('record',),
    'INSERT INTO verified VALUES (?,?) ON CONFLICT(sequence) DO NOTHING':(),
    'SELECT digest FROM verified WHERE sequence=?':('digest',),
    'INSERT INTO dispatched SELECT sequence,digest FROM verified WHERE sequence=? AND digest=? ON CONFLICT(sequence) DO NOTHING RETURNING digest':('digest',)}


def check(ok):
    if not ok:
        raise RuntimeError('controller transport refused')


def database(request,db,role,seq):
    # Each request is bound to one account. Never pass arbitrary SQL from a job.
    statements={'register':{REGISTER:()},'staging':STAGING,'recovery':RECOVERY}[role]
    check(re.fullmatch('[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}',db) and
          type(seq) is int and 0<seq<2**53)
    def query(sql,args):
        check(sql in statements and len(args)==sql.count('?') and type(args[0]) is int and args[0]==seq)
        if role!='recovery':
            check(args[1] in CAPS)
        if role=='register':
            check(all(re.fullmatch('[0-9a-f]{64}',s) for s in args[2:4]) and
                  type(args[4]) is int and 0<args[4]<=CAPS[args[1]])
        if role=='staging' and len(args)>2:
            check(type(args[2]) is int and 0<=args[2]<16)
            if len(args)==4:
                check(0<len(args[3])<=699052)
        status,body=request('POST','/d1/database/'+db+'/query',dict(sql=sql,params=list(args)))
        check(status==200 and body['success'] is True and len(body['result'])==1)
        row=body['result'][0]
        check(row['success'] is True and len(row['results'])<=1)
        columns=statements[sql]
        check(all(set(r)==set(columns) for r in row['results']))
        return [tuple(r[k] for k in columns) for r in row['results']]
    if role=='register':
        return lambda *args:query(REGISTER,args)
    return query


def workflow(request,envelope,lookup):
    seq=envelope['signed']['sequence']
    base='/workflows/wa-maps-seal-request/instances'
    def call(method,path,data):
        check(time.time()<envelope['signed']['expires'])
        if method=='POST':
            role=data['params']['kind']
            check(role in CAPS and path==base and data==dict(instance_id=data['instance_id'],
                  params=dict(kind=role,envelope=envelope)))
            instance=data['instance_id']
        else:
            check(method=='GET' and data is None and path.startswith(base+'/'))
            instance=path[len(base)+1:]
            match=re.fullmatch('wa-([0-9]+)-(manifest|channel|initial)-[0-9a-f]{20}',instance)
            check(match)
            role=match[2]
        digest=lookup(seq,role)[1]
        check(instance==f'wa-{seq}-{role}-{digest[:20]}')
        status,body=request(method,path,data)
        # Never treat an unclassified error, missing workflow or permission error as absence.
        if status==404 and method=='GET' and body.get('success') is False and len(body.get('errors',[]))==1:
            if body['errors'][0].get('code')==10400 and body['errors'][0].get('message')=='workflows.api.error.instance.not_found':
                return None
        check(status in (200,201) and body['success'] is True)
        result=body['result']
        if method=='POST':
            check(result['id']==instance)
        return result
    return call


def account_api(account,authorize,deadline):
    """For an isolated broker only. No redirects, environment credentials or automatic retries."""
    import http.client
    import json
    check(re.fullmatch('[a-f0-9]{32}',account))
    def request(method,path,data):
        check(method in ('GET','POST') and re.fullmatch(
            r'/(d1/database/[0-9a-f-]{36}/query|workflows/wa-maps-seal-request/instances(/[a-z0-9-]+)?)',path))
        remaining=deadline-time.monotonic()
        check(remaining>0)
        conn=http.client.HTTPSConnection('api.cloudflare.com',timeout=min(20,remaining))
        try:
            payload=None if data is None else json.dumps(data,separators=(',',':')).encode()
            check(not payload or len(payload)<800000)
            conn.request(method,'/client/v4/accounts/'+account+path,payload,
                         {'Content-Type':'application/json','Authorization':'Bearer '+authorize()})
            response=conn.getresponse()
            raw=response.read(800001)
            check(len(raw)<=800000 and time.monotonic()<deadline)
            return response.status,json.loads(raw)
        except Exception:
            raise RuntimeError('unconfirmed Cloudflare operation') from None
        finally:
            conn.close()
    return request
