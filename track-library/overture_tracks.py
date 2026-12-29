"""Export the ODbL TomTom-only tracks in WA, for spatial comparison and inclusion.
Run with duckdb (2.0.1), requests, shapely. Clean output is GeoJSON in WGS84.
https://docs.overturemaps.org/attribution/ — Transportation
"""
import json
from pathlib import Path

import duckdb
import requests
import shapely

VERSION = '2026-12-16.0'
ITEM = f'https://stac.overturemaps.org/{VERSION}/transportation/segment/00104/00104.json'
PARQUET = Path('wa.parquet')
OUT = Path('overture_tracks.geojson')


def export():
    response = requests.get(ITEM,timeout=60)
    response.raise_for_status()
    source = response.json()['assets']['aws']
    if not PARQUET.exists():
        with requests.get(source['href'],stream=True,timeout=150) as r:
            r.raise_for_status()
            with PARQUET.with_suffix('.part').open('wb') as f:
                for chunk in r.iter_content(2**20):
                    f.write(chunk)
        PARQUET.with_suffix('.part').replace(PARQUET)
    if PARQUET.stat().st_size != source['file:size']:
        raise ValueError('unexpected file size')
    with duckdb.connect(config={'threads':2,'memory_limit':'2GB'}) as db:
        rows = db.execute("""
            SELECT id, ST_AsWKB(geometry), sources[1].version
            FROM read_parquet(?)
            WHERE bbox.xmin >= 112 AND bbox.xmax <= 129.01
              AND bbox.ymin >= -35.3 AND bbox.ymax <= -13.5
              AND subtype='road' AND class='track'
              AND len(sources)=1 AND sources[1].dataset='TomTom'
              AND sources[1].license='ODbL-1.0'
              AND names IS NULL AND road_surface IS NULL
              AND access_restrictions IS NULL
            ORDER BY id
        """,[str(PARQUET)]).fetchall()
    features = []
    for gers, wkb, version in rows:
        geom = shapely.from_wkb(wkb)
        assert geom.is_valid and geom.geom_type == 'LineString' and not geom.is_empty
        features.append({'type':'Feature','id':gers,
            'properties':{'gers_id':gers,'class':'track','source':'TomTom Orbis',
                          'source_version':version, 'release':VERSION, 'license':'ODbL-1.0'},
            'geometry':shapely.geometry.mapping(geom)})
    collection = {'type':'FeatureCollection','attribution':'Overture Maps Foundation transportation, TomTom, © OpenStreetMap contributors (ODbL 1.0). https://docs.overturemaps.org/attribution/', 'source_url':ITEM, 'features':features}
    OUT.write_text(json.dumps(collection,ensure_ascii=False,separators=(',',':'))+'\n')
    print(f'Exported {len(features)} track candidates to {OUT}')


if __name__ == '__main__':
    export()
