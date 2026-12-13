"""Generate a spatial display index and offline search from the WA OSM extract."""
import osmium,sqlite3,json,sys
from pathlib import Path
db=sqlite3.connect(sys.argv[2])
db.executescript("""
pragma synchronous=off;
pragma journal_mode=off;
create table features(z int,kind text,name text,info text,geom text);
create virtual table boxes using rtree(id,x1,x2,y1,y2);
create virtual table search using fts5(name,lat UNINDEXED,lon UNINDEXED,rankval UNINDEXED);
""")
def search(t,lat,lon):
    place=t.get('place','')
    addr=' '.join(t.get('addr:'+k,'') for k in ('housenumber','street','suburb')).strip()
    if t.get('addr:street'): db.execute('insert into search values(?,?,?,?)',(addr,lat,lon,3))
    kind=t.get('amenity') or t.get('tourism') or place
    if kind: db.execute('insert into search values(?,?,?,?)',(t.get('name',kind.replace('_',' ')),lat,lon,0 if place in ('city','town') else 1))
def add(z,k,n,i,p):
    y,x=zip(*p)
    key=db.execute('insert into features values(?,?,?,?,?)',(z,k,n,i,json.dumps(p,separators=(',',':')))).lastrowid
    db.execute('insert into boxes values(?,?,?,?,?)',(key,min(x),max(x),min(y),max(y)))
class Index(osmium.SimpleHandler):
    def node(self,o):
        if not o.tags:return
        t=o.tags
        search(t,o.location.lat,o.location.lon)
        place=t.get('place')
        if place in ('city','town','village','suburb','hamlet','locality') and 'name' in t:
            add({'city':4,'town':7,'village':10}.get(place,12),'place',t['name'],'',[(o.location.lat,o.location.lon)])
    def way(self,w):
        t=w.tags
        road=t.get('highway')
        k=road or t.get('natural') or t.get('waterway')
        if not road and k not in ('coastline','water','river','stream','wood') and not any(t.get(a) for a in ('addr:street','tourism','amenity','place')):return
        p=[(round(a.lat,6),round(a.lon,6)) for a in w.nodes if a.location.valid()]
        if len(p)!=len(w.nodes):raise ValueError(f"Missing nodes on way {w.id}")
        if len(p)<2:return
        lat,lon=p[len(p)//2]
        search(t,lat,lon)
        n=t.get('name',t.get('ref',''))
        if road and n: db.execute('insert into search values(?,?,?,?)',(n,lat,lon,2))
        if not road and k not in ('coastline','water','river','stream','wood'):return
        z={'motorway':4,'trunk':4,'primary':5,'secondary':7,'tertiary':9,'coastline':4,'river':9,'track':11,'unclassified':11,'residential':12,'water':11,'wood':12}.get(k,14)
        if road:
            access=next((t[a] for a in ('motorcar','motor_vehicle','vehicle','access') if a in t),'')
            if access in ('no','private','permit','forestry','agricultural','customers'):k='restricted'
            elif t.get('4wd_only') in ('yes','recommended'): k='4wd'; z=min(10,z)
            elif road in ('footway','path','steps','cycleway','bridleway','pedestrian'):k='path'
            elif road!='track' and t.get('surface') in ('dirt','gravel','unpaved','sand','ground','fine_gravel','earth'):k='gravel'
        keys=('highway','surface','tracktype','4wd_only','motor_vehicle','motorcar','access','access:conditional','vehicle','seasonal','permit')
        keys+=tuple(sorted(k for k in (tag.k for tag in t) if 'conditional' in k and k not in keys))
        i=' · '.join(a+' '+t[a] for a in keys if a in t)
        for a in range(0,len(p)-1,160):
            add(z,k,n,i,p[a:a+161])
Index().apply_file(sys.argv[1],locations=True,idx='sparse_file_array,'+sys.argv[2]+'.nodes')
db.commit()
Path(sys.argv[2]+'.nodes').unlink(missing_ok=True)
print(db.execute("select kind,count(*) from features group by kind").fetchall())
