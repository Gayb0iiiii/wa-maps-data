import sys
import osmium,json
out=open('roads','w')
rel=open('rels','w')
class O(osmium.SimpleHandler):
 def way(self,w):
  t=w.tags
  if 'highway' not in t:return
  name=t.get('name',t.get('ref','')).strip()
  if t['highway']!='track' and t.get('4wd_only') not in ('yes','recommended') and not name:return
  a={k:t[k] for k in ('alt_name','short_name','loc_name','old_name','official_name','name:en') if k in t}
  p=[(round(n.lat,6),round(n.lon,6)) for n in w.nodes if n.location.valid()]
  if len(p)<2:return
  info={k:t[k] for k in ('highway','surface','4wd_only','access','vehicle','motor_vehicle','motorcar','tracktype','access:conditional','motor_vehicle:conditional','seasonal') if k in t}
  if t['highway']=='track' or t.get('4wd_only') in ('yes','recommended') or any(s in name.lower() for s in (' track','4wd','stock route','lennard drive','gibb river road','gunbarrel','canning stock','great central road','tanami road','kimberley crossing','oombulgurri','gcr','kidson','connie sue','anne beadell','gary junction','gary highway','talawana','boreline','wool wagon','fawcett','golden quest','carnarvon range','gravel pit road')):
   print(json.dumps([name,a,info,p,w.id]),file=out)
 def relation(self,r):
  t=r.tags
  if t.get('route') in ('road','4wd','offroad','motorcar') and 'name' in t: print(json.dumps(dict(t)),file=rel)
O().apply_file(sys.argv[1],locations=True,idx='sparse_file_array,coords')
