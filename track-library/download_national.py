"""Fetch the WA unsealed road and vehicular track subset of GA National Roads.

Geoscape Roads © Geoscape Australia. CC BY 4.0 via Geoscience Australia.
https://www.arcgis.com/home/item.html?id=3128b5993f4544b287779afbe76f3d72
https://geoscape.com.au/legal/data-copyright-and-disclaimer/
"""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import urlopen

SERVICE = 'https://services-ap1.arcgis.com/ypkPEy1AmwPKGNNv/arcgis/rest/services/National_Roads/FeatureServer/0'
FILTER = ("state='WA' AND (surface='UNSEALED' OR hierarchy='VEHICLE TRACK' "
          "OR feature_type='VEHICULAR TRACK' OR trafficability='4WD' OR street_type='TRACK')")
FIELDS = ('OBJECTID,road_id,full_street_name,street_alias_name,street_alias_type,street_alias_suffix,'
          'feature_type,hierarchy,subtype,status,surface,trafficability,state,source,'
          'horizontal_accuracy,jurisdiction_control,date_modified,one_way,travel_direction')
STEP = 42000

def request(endpoint, **kwargs):
    url = SERVICE + endpoint + '?' + urlencode({'f':'json', **kwargs})
    for attempt in range(5):
        try:
            with urlopen(url, timeout=90) as response:
                data = json.load(response)
            if 'error' in data:
                raise RuntimeError(data['error'])
            return data
        except (OSError, RuntimeError, ValueError) as exc:
            if attempt == 4:
                raise
            print('Retrying', exc, flush=True)
            time.sleep(max(2**attempt, int(getattr(exc,'headers',{}).get('Retry-After',0))))

def download(block):
    folder, lo, hi = block
    path = folder / f'{lo:08}.jsonl.gz'
    if path.exists():
        return path
    cursor = lo
    n = 0
    with gzip.open(path.with_suffix('.part'), 'wb', compresslevel=3) as fh:
        while True:
            data = request('/query', where=f"OBJECTID > {cursor} AND OBJECTID <= {hi} AND {FILTER}",
                           orderByFields='OBJECTID ASC', f='geojson', outSR=4326, outFields=FIELDS,
                           geometryPrecision=7, resultRecordCount=2000)
            for feature in data['features']:
                oid = feature['properties']['OBJECTID']
                if not cursor < oid <= hi:
                    raise ValueError('Invalid page order')
                cursor = oid
                n += 1
                fh.write((json.dumps(feature,separators=(',',':')) + '\n').encode())
            if len(data['features'])<2000 and not data.get('properties',{}).get('exceededTransferLimit') and not data.get('exceededTransferLimit'):
                break
            if not data['features']:
                raise ValueError('Empty page reported more features')
    path.with_suffix('.part').replace(path)
    print('Range',lo,hi,'features',n,flush=True)
    return path

def main():
    meta = request('')
    folder = Path(meta['name'] + '_' + str(meta['editingInfo']['lastEditDate']))
    folder.mkdir(exist_ok=True)
    top = request('/query',where='1=1',outFields='OBJECTID',orderByFields='OBJECTID DESC',resultRecordCount=1,returnGeometry='false')['features'][0]['attributes']['OBJECTID']
    print(folder,top,flush=True)
    with ThreadPoolExecutor(5) as pool:
        paths = list(pool.map(download,[(folder,i,min(i+STEP,top)) for i in range(0,top,STEP)]))
    if request('')['editingInfo']['lastEditDate'] != meta['editingInfo']['lastEditDate']:
        raise ValueError('Source changed during download')
    dest = Path('national_wa.geojsonl.gz')
    with dest.with_suffix('.part').open('wb') as combined:
        for path in paths:
            combined.write(path.read_bytes())
    dest.with_suffix('.part').replace(dest)

if __name__ == '__main__':
    main()
