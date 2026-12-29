"""Extract WA unsealed state road sections from the CC BY 4.0 MRWA dataset."""
from urllib.request import urlopen
from collections import Counter
from pathlib import Path
import json

URL = 'https://hub.arcgis.com/api/download/v1/items/1e5c86eef9f94f53ae0c118173f16da1/geojson?layers=12'

def main():
    with urlopen(URL, timeout=180) as f:
        data = json.load(f)
    assert data['crs']['properties']['name'].endswith('CRS84')
    sections = [row for row in data['features'] if row['properties']['UNSEALED']=='Yes']
    if not sections:
        raise ValueError('No unsealed roads')
    out = Path('unsealed.geojsonl.part')
    with out.open('w', encoding='utf-8') as f:
        for row in sections:
            print(json.dumps(row, ensure_ascii=False, separators=(',', ':')), file=f)
    out.replace('unsealed.geojsonl')
    print(len(data['features']),len(sections),Counter(row['properties']['ROAD_NAME'] for row in sections))

if __name__ == '__main__':
    main()
