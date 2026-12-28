"""Gates for the restored pack, isolated from all live readers and user data."""
import json, shutil, sqlite3, subprocess, sys
from pathlib import Path
import valhalla

ROOT=Path(__file__).resolve().parents[1]

def check(ok,message):
    if not ok: raise ValueError(message)

def validate(stage):
    for filename in ('test_maps.py','test_atlas.py','server.py'):
        shutil.copyfile(ROOT/filename,stage/filename)
    for script in ('test_atlas.py','test_maps.py'):
        subprocess.run([sys.executable,'-E',script],cwd=stage,check=True,timeout=240)
    with sqlite3.connect((stage/'pack/map.db').resolve().as_uri()+'?mode=ro',uri=True) as c:
        check(c.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'SQLite integrity')
        check(c.execute("select rtreecheck('boxes')").fetchone()==('ok',),'RTree')
        for table,minimum in [('features',500000),('land',3000),('search',250000),('overview',12000)]:
            check(c.execute('select count(*) from '+table).fetchone()[0]>=minimum,table+' coverage')
        check(not c.execute('select 1 from features left join boxes on features.rowid=boxes.id where boxes.id is null limit 1').fetchone(),'missing box')
        for name in ('Albany','Denmark','Broome','Kununurra','Perth'):
            check(c.execute('select 1 from search where search match ? and name=? limit 1',(name,name)).fetchone(),name)
    # Off-vehicle behavioural probes from actual WA OSM. Changes require review.
    actor=valhalla.Actor(valhalla.get_config(tile_dir=str(stage/'pack/tiles'),tile_extract=''))
    # Require timezone assignments in the actual graph, independent of the
    # source database checks. Test both ends at a fixed local departure.
    from timezones import TOWNS
    for lon, lat in TOWNS:
        if (lon,lat)==(117.883,-35.026):
            continue
        points=[dict(lat=-35.026,lon=117.883),dict(lat=lat,lon=lon)]
        trip=actor.route(dict(locations=points,costing='auto',units='kilometers',
                             date_time=dict(type=1,value='2026-12-28T08:00')))['trip']
        check(len(trip['locations'])==2 and all(
            p.get('time_zone_name')=='Australia/Perth' and p.get('time_zone_offset')=='+08:00'
            for p in trip['locations']),'route endpoint timezone mismatch')
    print('Verified local routing time at five WA towns')
    def edges(lat,lon,cost):
        return actor.locate(dict(locations=[dict(lat=lat,lon=lon)],verbose=True,costing=cost))[0]['edges']
    private=[e for e in edges(-34.982886,117.908375,'auto') if e['edge_info']['way_id']==1289126604]
    check(private and all(x['edge']['destination_only'] for x in private),'Albany private road became through road')
    walk=[e for e in edges(-34.988515,117.921573,'pedestrian') if e['edge_info']['way_id']==155780110]
    check(walk and all(not x['edge']['access']['car'] for x in walk),'motor vehicle restriction')
    check(not any(e['edge_info']['way_id']==155780110 for e in edges(-34.988515,117.921573,'auto')),'car on path')
    # The Perth and Kimberley routes traverse many native graph boundaries.
    # Check an additional short east-west route across 118 E, in both directions.
    pair=[dict(lat=-34.982,lon=117.98),dict(lat=-34.97,lon=118.03)]
    for loc in (pair,pair[::-1]):
        result=actor.route(dict(locations=loc,costing='auto',units='kilometers'))['trip']
        check(3 < result['summary']['length'] < 35,'Albany boundary route')
    print('Coverage, RTree, SQLite, five towns, access flags and 118 E route seam passed')
