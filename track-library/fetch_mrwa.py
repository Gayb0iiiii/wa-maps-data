"""Download Main Roads WA IRIS road network. Public CC BY 4.0."""
import concurrent.futures
import json
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import urlopen

URL = 'https://services2.arcgis.com/cHGEnmsJ165IBJRM/arcgis/rest/services/NTWK_IRIS_Road_Network_View2/FeatureServer/0'
FIELDS = 'OBJECTID,ROAD,ROAD_NAME,COMMON_USAGE_NAME,NETWORK_TYPE,RA_NAME,LG_NAME,START_SLK,END_SLK,CWY,NETWORK_ELEMENT'
BATCH = 1000

def request(path, **params):
    for attempt in range(4):
        try:
            with urlopen(URL + path + '?' + urlencode(params), timeout=90) as f:
                value = json.load(f)
            if 'error' in value:
                raise RuntimeError(value['error'])
            return value
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2**attempt)

def batch(offset):
    response = request('/query', f='geojson', where='1=1', outFields=FIELDS,
                       outSR=4326, orderByFields='OBJECTID ASC',
                       resultOffset=offset, resultRecordCount=BATCH, geometryPrecision=7)
    return response['features']

def main():
    before = request('', f='json')['editingInfo']['dataLastEditDate']
    count = request('/query', f='json', where='1=1', returnCountOnly='true')['count']
    seen = set()
    out = Path('mrwa.geojsonl.part')
    with out.open('w', encoding='utf-8') as f, concurrent.futures.ThreadPoolExecutor(4) as pool:
        for i, rows in enumerate(pool.map(batch, range(0, count, BATCH))):
            if len(rows) != min(BATCH, count - i * BATCH):
                raise ValueError('Unexpected page length')
            for row in rows:
                seen.add(row['properties']['OBJECTID'])
                print(json.dumps(row, ensure_ascii=False, separators=(',', ':')), file=f)
            if not i % 10:
                print(len(seen), count, flush=True)
    if len(seen) != count or before != request('', f='json')['editingInfo']['dataLastEditDate']:
        raise RuntimeError('Dataset changed during extraction. Re-run.')
    out.replace('mrwa.geojsonl')
    print('dataLastEditDate:', before, 'features:', count)

if __name__ == '__main__':
    main()
