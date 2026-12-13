"""Build immutable data objects and compare two complete region manifests. No network access."""
import base64,collections,gzip,hashlib,json,math,sqlite3,sys
from pathlib import Path
def sha(b):return hashlib.sha256(b).hexdigest()
def emit(v):return json.dumps(v,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def diff(old,new):
    have={x['sha256'] for x in old['files'].values()}
    return {k:v for k,v in new['files'].items() if v['sha256'] not in have}
def build(root,dest):
    pack=root/'pack'
    obj=dest/'objects';obj.mkdir(parents=True,exist_ok=True)
    output={}
    def store(key,data):
        raw=sha(data);gz=gzip.compress(data,compresslevel=5,mtime=0);code=sha(gz)
        f=obj/(code+'.gz')
        if not f.exists():f.write_bytes(gz)
        output[key]=dict(sha256=code,raw_sha256=raw,size=len(gz),raw_size=len(data))
    db=sqlite3.connect((pack/'map.db').resolve().as_uri()+'?mode=ro',uri=True)
    queries={
      'features':'select z,kind,name,info,geom,x1,x2,y1,y2 from features join boxes on features.rowid=boxes.id',
      'search':'select name,lat,lon,rankval from search',
      'overview':'select * from overview',
      'land':'select * from land'}
    for table,query in queries.items():
        cells=collections.defaultdict(list)
        for row in db.execute(query):
            if table=='search':lat,lon=map(float,row[1:3])
            else:
                a,b,c,d=row[:4] if table=='land' else row[-4:]
                lat=(c+d)*.5;lon=(a+b)*.5
                if table=='land':row=(*row[:4],base64.b64encode(row[4]).decode())
            cells[(math.floor(-lat),math.floor(lon))].append(emit(row))
        for (a,b),lines in sorted(cells.items()):
            store(f'{table}/{a}-{b}.jsonl',b'\n'.join(sorted(lines))+b'\n')
    for t in sorted((pack/'tiles').rglob('*.gph')):store(str(t.relative_to(pack)),t.read_bytes())
    for t in sorted((root/'web/atlas').glob('*.json')):store('atlas/'+t.name,t.read_bytes())
    manifest=dict(schema='wa-regions-v1',valhalla='3.9.3',osm=(pack/'date').read_text().strip(),files=output)
    (dest/'inventory.json').write_bytes(emit(manifest))
    print(len(output),'components',sum(o['size'] for o in output.values()),'compressed bytes')
if __name__=='__main__':build(Path(sys.argv[1]),Path(sys.argv[2]))
