"""Run in the fresh input directory after extract.py and download_ga.py."""
import sys,json,sqlite3,math,collections,polyline,re,hashlib
from pathlib import Path
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString
root=Path(sys.argv[2]);root.mkdir(exist_ok=True)
db=sqlite3.connect(sys.argv[1])
def dump(file,o):(root/file).write_text(json.dumps(o,ensure_ascii=False,separators=(',',':')))
places=[(n,*json.loads(p)[0],z) for n,p,z in db.execute("select name,geom,z from features where kind='place' and z<=10")]
tree=cKDTree([(a,b*.9) for _,a,b,z in places])
def town(p):return places[tree.query([p[0],p[1]*.9])[1]][0]
def norm(n):return re.sub(r'[\W_]+','',n.casefold())
groups={};chunks=collections.defaultdict(list);bounds={};sources=collections.Counter()
def add(n,p,source,uid,desc,four,restricted,aliases=()):
 if len(p)<2:return
 mid=p[len(p)//2];area=town(mid)
 n=' '.join(n.split())
 if source=='GA':n=n.title()
 if n.lower()=='wapet road' and mid[0]>-24 and mid[1]>122:n='Kidson Track'
 if not n and aliases:n=next((v.strip() for v in aliases if v.strip()),'')
 k=norm(n) or '@'+area
 g=groups.setdefault(k,dict(id=hashlib.sha256(k.encode()).hexdigest()[:12],n=n or 'Unnamed near '+area,a=[],area=[],sources=[],files=[],count=0,tag=False,r=False,u=not n))
 for lis,v in [('area',area),('sources',source)]:
  if v not in g[lis]:g[lis].append(v)
 for a in aliases:
  if a.strip() and norm(a)!=norm(g['n']) and a.strip() not in g['a']:g['a'].append(a.strip())
 g['count']+=1;g['tag']|=four;g['r']|=restricted
 pts=np.array(p);a,b=pts.min(0);c,d=pts.max(0)
 # Chunk spatially. A long line is split only for display and never joined to another way.
 for j in range(0,len(p)-1,1200):
  part=p[j:j+1201];x,y=part[len(part)//2]
  tile=str(math.floor(-x))+'-'+str(math.floor(y))
  if tile not in g['files']:g['files'].append(tile)
  coords=np.array(part);e,f=coords.min(0);h,i=coords.max(0)
  v=bounds.setdefault(tile,[90,180,-90,-180]);v[:]=[min(e,v[0]),min(f,v[1]),max(h,v[2]),max(i,v[3])]
  chunks[tile].append([g['id'],source,str(uid),desc,int(four)+2*int(restricted),polyline.encode(part,6)])
 sources[source]+=1
for l in open('roads'):
 n,a,t,p,i=json.loads(l)
 four=t.get('4wd_only') in ('yes','recommended')
 if not (four or t.get('highway')=='track' or n.lower().endswith((' track','stock route')) or n.lower() in ('gibb river road','gunbarrel highway','anne beadell highway','gary highway','talawana track','connie sue highway','great central road','tanami road','gary junction road','kidson track','canning stock road','canning stock route','old gunbarrel highway','canning stock route (alternate route)')):continue
 if t['highway'] in ('steps','footway','cycleway','path','bridleway','pedestrian'):continue
 restricted=any(t.get(k) in ('private','no','permit','forestry','agricultural','customers','destination','delivery') for k in ['motorcar','motor_vehicle','vehicle','access']) or any('conditional' in k for k in t)
 add(n,p,'OSM',i,' · '.join(k+' '+v for k,v in {**t,**a}.items()),four,restricted,[s for v in a.values() for s in v.split(';')])
ids=set()
for path in sorted(Path('geo').glob('*.json')):
 for item in json.load(open(path)):
  a=item['attributes'];i=a['objectid'];assert i not in ids;ids.add(i)
  for part in item['geometry']['paths']:
   pts=[(y,x) for x,y in part]
   add(a['name'] or '',pts,'GA',i,'Topographic reference · '+(a['formation'] or 'unknown surface')+' · access unknown',False,False)
assert ids==set(json.load(open('gaids')))
for n,al in [('Kidson Track',['WAPET Road']),('Gibb River Road',['GRR']),('Canning Stock Route',['CSR']),('Anne Beadell Highway',['ABH']),('Gunbarrel Highway',['Gunbarrel Hwy']),('Great Central Road',['GCR'])]:
 g=groups.get(norm(n))
 if g:
  for v in al:
   if norm(v) not in [norm(y) for y in g['a']]:g['a'].append(v)
guides=[
 ('Holland Track','holland-track',[]),
 ('Gibb River Road','gibb-river-road',[]),
 ('Mt Nameless Access','mt-nameless-4wd-trail-tom-price',['Mt Nameless 4WD Trail','Mount Nameless']),
 ('Lennard 4WD Track','lennard-track',['Lennard Track']),
 ('Captain Fawcett Track','captain-fawcett-track',[]),
 ('Yeagarup Track','yeagarup-track-to-yeagarup-beach-pemberton',[]),
 ('Thomas River Crossing to Mt Arid','thomas-river-crossing-to-mt-arid',[]),
 ('Kingsford Smith Mail Run','kingsford-smith-mail-run',[]),
 ('The West Kimberley Crossing','the-west-kimberley-crossing',[])]
for n,slug,al in guides:
 g=groups.setdefault(norm(n),dict(id=hashlib.sha256(norm(n).encode()).hexdigest()[:12],n=n,a=[],area=[],sources=[],files=[],count=0,tag=False,r=False,u=False))
 g['guide']=slug;g['sources'].append('Trails WA')
 for v in al:
  if v not in g['a']:g['a'].append(v)
for g in groups.values():
 g['a']=list({norm(x):x for x in g['a']}.values())
assert len({g['id'] for g in groups.values()})==len(groups)
for key,rows in chunks.items():dump(key+'.json',sorted(rows))
def simplified(g):
 pts=json.loads(g)
 if len(pts)<2:return ''
 return polyline.encode(list(LineString(pts).simplify(.002).coords),6)
roads=[(k,simplified(g)) for k,g in db.execute("select kind,geom from overview where z<=9 and kind not in ('place','river')")]
dump('overview.json',dict(roads=roads,places=places))
dump('index.json',dict(groups=list(groups.values()),tiles=bounds,sources=sources))
print(sources,len(groups),sum(not g['u'] for g in groups.values()),sum(bool(g['a']) for g in groups.values()),len(chunks))
