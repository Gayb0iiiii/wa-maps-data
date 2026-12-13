"""Refresh the WA TOPO250K reference layer, independent of routable data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json, hashlib, math, shutil, sys, time, tempfile, os
from pathlib import Path
import requests

URL = 'https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434'
FIELDS = 'objectid,name,formation,planimetricaccuracy'
def get(query=None):
    for n in range(3):
        try:
            r = requests.get(URL+('/query' if query else ''), params={'f':'json',**(query or {})},
                             timeout=(10,65),allow_redirects=False,auth=lambda request:request)
            r.raise_for_status()
            obj = r.json()
            if 'error' in obj or obj.get('exceededTransferLimit'): raise ValueError('GA incomplete')
            return obj
        except (requests.RequestException, ValueError):
            if n==2: raise
            time.sleep(2**n)
def ids():
    rows=sorted(get(dict(where="class='Track'",geometry='112,-35.5,129,-13.4',
               geometryType='esriGeometryEnvelope',inSR=4326,
               spatialRel='esriSpatialRelIntersects',returnIdsOnly='true'))['objectIds'])
    if len(rows)<30000 or len(set(rows))!=len(rows) or not all(type(i)==int and i>0 for i in rows):
        raise ValueError('GA IDs inconsistent')
    return rows
def digest(path):
    rows={}
    for f in sorted((path/'geo').glob('*.json')):
        for row in json.loads(f.read_bytes()):
            a=row['attributes']
            if not set(FIELDS.split(','))<=a.keys():raise ValueError('GA attributes missing')
            i=a['objectid']
            if i in rows:raise ValueError('GA duplicate')
            paths=row['geometry']['paths']
            if not paths:raise ValueError('GA empty')
            for line in paths:
                if len(line)<2 or any(not (90<=x<=150 and -50<=y<=0) for x,y in line):
                    raise ValueError('GA geometry')
            rows[i]=row
    if sorted(rows)!=json.loads((path/'gaids').read_bytes()): raise ValueError('GA ID mismatch')
    return hashlib.sha256(json.dumps([rows[k] for k in sorted(rows)],separators=(',',':'),
                        sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def refresh(cache,force=False):
    cache.mkdir(parents=True,exist_ok=True)
    state=cache/'state.json'
    now=datetime.now(timezone.utc)
    old=json.loads(state.read_bytes()) if state.is_file() else None
    if old:
        root=cache/old['sha256']
        if digest(root)!=old['sha256']:raise ValueError('Corrupt GA cache')
        age=now-datetime.fromisoformat(old['retrieved'])
        if age<timedelta(0):raise ValueError('Future GA snapshot')
        if not force and age<timedelta(days=28):return root,old
    try:
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            stage=Path(tmp)
            info=get()
            if info['name']!='TOPO250K_Roads' or info['id']!=434 or 'Geoscience Australia' not in info['copyrightText'] or 'Creative Commons Attribution 4.0' not in info['copyrightText']:
                raise ValueError('GA attribution or schema changed')
            keys=ids()
            (stage/'gaids').write_text(json.dumps(keys))
            (stage/'geo').mkdir()
            def job(batch):
                answer=get(dict(objectIds=','.join(map(str,batch)),outFields=FIELDS,
                           returnGeometry='true',outSR=4326,geometryPrecision=5))
                rows=answer['features']
                if sorted(r['attributes']['objectid'] for r in rows)!=batch:raise ValueError('GA partial page')
                if answer.get('spatialReference',{}).get('wkid')!=4326:raise ValueError('GA CRS')
                (stage/'geo'/f'{batch[0]}.json').write_text(json.dumps(sorted(rows,key=lambda r:r['attributes']['objectid'])))
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(job,[keys[i:i+400] for i in range(0,len(keys),400)]))
            if keys!=ids():raise ValueError('GA changed mid-fetch')
            key=digest(stage)
            nxt=cache/key
            if not nxt.exists():stage.rename(nxt)
            if digest(nxt)!=key:raise ValueError('GA cache mismatch')
            result=dict(sha256=key,source=URL,licence='CC BY 4.0',objects=len(keys),
                        retrieved=now.isoformat(),survey_date=None,copyright=info['copyrightText'])
            tmp_state=cache/'new.json'
            tmp_state.write_text(json.dumps(result,sort_keys=True))
            os.replace(tmp_state,state)
            return nxt,result
    except Exception as exc:
        if not old: raise
        print('GA unavailable, retaining',old['retrieved'],type(exc).__name__,file=sys.stderr)
        return root,dict(old,stale=True)
if __name__=='__main__':
    print(json.dumps(refresh(Path(sys.argv[1]),'--force' in sys.argv)[1]))
