"""Assemble already authenticated, verified local objects in a NEW staging directory."""
from pathlib import Path
import sqlite3,sys,json,base64,gzip,hashlib,re,shutil
from regions import sha
def restore(feed,root):
    m=json.loads((feed/'inventory.json').read_bytes())
    if m['schema']!='wa-regions-v1' or m['valhalla']!='3.9.3':raise ValueError('Unsupported format')
    root.mkdir()
    pack=root/'pack';pack.mkdir();(root/'web/atlas').mkdir(parents=True)
    db=sqlite3.connect(pack/'map.db')
    db.executescript('''pragma synchronous=off;
    pragma journal_mode=off;
    create table features(z int,kind text,name text,info text,geom text);
    create virtual table boxes using rtree(id,x1,x2,y1,y2);
    create virtual table search using fts5(name,lat UNINDEXED,lon UNINDEXED,rankval UNINDEXED);
    create table overview(z,kind,name,info,geom,x1,x2,y1,y2);
    create table land(x1,x2,y1,y2,geom);''')
    for key,r in m['files'].items():
        if not re.fullmatch('[0-9a-f]{64}',r['sha256']):raise ValueError('bad object')
        f=feed/'objects'/(r['sha256']+'.gz')
        if f.stat().st_size!=r['size'] or sha(f.read_bytes())!=r['sha256']:raise ValueError(key)
        if not 0<r['raw_size']<=128*1024*1024:raise ValueError(key)
        with gzip.open(f,'rb') as h:b=h.read(r['raw_size']+1)
        if len(b)!=r['raw_size'] or sha(b)!=r['raw_sha256']:raise ValueError(key)
        if re.fullmatch(r'tiles/[012]/(?:[0-9]{3}/){1,2}[0-9]{3}\.gph',key):out=pack/key
        elif re.fullmatch(r'atlas/(?:index|overview|[0-9]+-[0-9]+)\.json',key):out=root/'web'/key
        elif re.fullmatch(r'(features|search|overview|land)/[0-9]+-[0-9]+\.jsonl',key):
            table=key.split('/')[0]
            for row in map(json.loads,b.splitlines()):
                if table=='features':
                    rid=db.execute('insert into features values(?,?,?,?,?)',row[:5]).lastrowid
                    db.execute('insert into boxes values(?,?,?,?,?)',(rid,*row[-4:]))
                else:
                    if table=='land':row[-1]=base64.b64decode(row[-1],validate=True)
                    db.execute('insert into '+table+' values('+','.join('?' for _ in row)+')',row)
            continue
        else:raise ValueError(key)
        out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(b)
    db.commit();db.close()
    (pack/'date').write_text(m['osm']+'\n')
    with (pack/'checksums').open('w') as fp:
        for path in [pack/'map.db',*sorted((pack/'tiles').rglob('*.gph'))]:
            print(sha(path.read_bytes()),' '+str(path.relative_to(pack)),file=fp)
if __name__=='__main__':restore(Path(sys.argv[1]),Path(sys.argv[2]))
