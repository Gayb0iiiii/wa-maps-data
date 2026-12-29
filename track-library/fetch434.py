import json, urllib.request as req, urllib.parse as p, gzip,time
from concurrent.futures import ThreadPoolExecutor
URL='https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434'
WA=dict(geometry='112,-35.5,129,-13.4', geometryType='esriGeometryEnvelope',inSR=4326, spatialRel='esriSpatialRelIntersects')
def query(**kwargs):
 u=URL+'/query?'+p.urlencode(dict(f='json',**kwargs))
 for i in range(3):
  try:
   data=json.load(req.urlopen(u,timeout=35))
   if 'error' in data:raise ValueError(data['error'])
   return data
  except Exception:
   if i==2:raise
   time.sleep(3)
def check():
 print(query(where="class <> 'Track' AND name IS NOT NULL",**WA,returnGeometry='false',groupByFieldsForStatistics='class,formation,featuretype',outStatistics=json.dumps([dict(statisticType='count',onStatisticField='objectid',outStatisticFieldName='n')])))
def job(ids):
 data=query(objectIds=','.join(map(str,ids)),outFields='objectid,name,formation,class,planimetricaccuracy,featurereliability,attributereliability',outSR=4326,geometryPrecision=7)
 assert data['spatialReference']['wkid']==4326
 assert sorted(x['attributes']['objectid'] for x in data['features'])==ids
 results=[]
 for f in data['features']:
  paths=f['geometry']['paths']
  geom = {'type':'LineString','coordinates':paths[0]} if len(paths)==1 else {'type':'MultiLineString','coordinates':paths}
  attrs=f['attributes']
  if str(attrs['name'] or '').strip() or attrs['class']=='Vehicle Track':
   results.append(dict(type='Feature',properties=attrs,geometry=geom,id=attrs['objectid']))
 return results

if __name__=='__main__':
 where="class <> 'Track' AND formation='Unsealed' AND (name IS NOT NULL OR class='Vehicle Track')"
 ids=sorted(query(where=where,**WA,returnIdsOnly='true')['objectIds'])
 print('selected',len(ids))
 with ThreadPoolExecutor(3) as pool, gzip.open('ga_nontrack.geojsonl.gz','wt',compresslevel=3) as f:
  count=0
  for rows in pool.map(job,[ids[i:i+450] for i in range(0,len(ids),450)]):
   for feat in rows:
    f.write(json.dumps(feat,separators=(',',':'))+'\n');count+=1
  print('written',count)
