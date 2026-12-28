import requests,concurrent.futures as cf,json
ga='https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434'
import os,time
from pathlib import Path
os.makedirs('geo',exist_ok=True)
def query(args):
 for t in range(3):
  try:
   r=requests.get(ga+'/query',params={'f':'json',**args},timeout=75);data=r.json()
   if 'error' in data:print(data['error'],flush=True);raise ValueError()
   return data
  except Exception as e:print(e,flush=True);time.sleep(2)
 raise ValueError('failed')
def fetch(ids):
 p=Path('geo/'+str(ids[0])+'.json')
 if p.exists():return
 d=query(dict(objectIds=','.join(map(str,ids)),outFields='objectid,name,formation,planimetricaccuracy',returnGeometry='true',outSR=4326,geometryPrecision=5))
 if len(d['features'])!=len(ids):raise ValueError(len(d['features']))
 p.write_text(json.dumps(d['features']));print(len(ids),end=' ',flush=True)
if __name__=='__main__':
 file=Path('gaids')
 if not file.exists():
  ids=query(dict(where="class='Track'",geometry='112,-35.5,129,-13.4',geometryType='esriGeometryEnvelope',inSR=4326,spatialRel='esriSpatialRelIntersects',returnIdsOnly='true'))
  file.write_text(json.dumps(sorted(ids['objectIds'])))
 ids=json.loads(file.read_text());print(len(ids),flush=True)
 with cf.ThreadPoolExecutor(5) as ex:list(ex.map(fetch,[ids[j:j+400] for j in range(0,len(ids),400)]))
