"""Isolated Valhalla 3.9.3 route regression. Synthetic inputs never enter map objects.

Run the same pinned writer as the two statewide builds. No wheel fallback.
"""
import copy
import datetime
import hashlib
from itertools import product
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

import osmium
from osmium.osm.mutable import Node, Way, Relation
import polyline
import valhalla


def write_map(pbf):
    # Two rows of isolated junctions in a fictitious grid. Each row has a
    # control, a weekday restriction and a permanent restriction.
    cases = {}
    nodes, ways, restrictions = [], [], []
    meta = dict(version=1, timestamp=datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc))
    modes = ('control', 'conditional', 'permanent')
    for i, (via, mode) in enumerate(product(('node', 'way'), modes)):
        base = 100*i
        x, y = (10+4*(i % 3))/100, (10+4*(i // 3))/100
        positions = [(-.015, 0), (0, 0), (0, .007), (.009, 0), (.009, .007), (0, .021)]
        if via == 'way':
            # A second approach meets the connector before the turn. Only
            # trips from Start are restricted, via the entire connector.
            positions[1] = (-.002, 0)
            positions.extend([(0, 0), (-.002, -.01)])
            edges = [('Start', [1,2]), ('Turn', [7,3]), ('Detour', [7,4,5,3]), ('End', [3,6]),
                     ('Connector', [2,7]), ('Link', [8,2])]
            via_member = ('w',base+5,'via')
        else:
            edges = [('Start', [1,2]), ('Turn', [2,3]), ('Detour', [2,4,5,3]), ('End', [3,6])]
            via_member = ('n',base+2,'via')
        for j, (dx, dy) in enumerate(positions, 1):
            nodes.append(Node(id=base+j, location=(x+dx,y+dy), **meta))
        for j, (name, ids) in enumerate(edges, 1):
            tags = dict(name=name, highway='residential', maxspeed='40', oneway='yes')
            ways.append(Way(id=base+j, nodes=[base+n for n in ids], tags=tags, **meta))
        if mode != 'control':
            tags = {'type':'restriction'}
            if mode == 'conditional':
                tags['restriction:conditional'] = 'no_left_turn @ (Mo-Fr 07:00-09:00)'
            else:
                tags['restriction'] = 'no_left_turn'
            members = [('w',base+1,'from'), via_member, ('w',base+2,'to')]
            restrictions.append(Relation(id=base+1, members=members, tags=tags, **meta))
        cases[via,mode] = (x, [dict(lat=lat, lon=lon, minimum_reachability=0, radius=25)
                           for lat,lon in [(y,x-.007), (y+.014,x)]])
    with osmium.SimpleWriter(str(pbf)) as writer:
        for element in nodes+ways+restrictions:
            writer.add(element)
    return cases


def zone_fixture(path):
    # Assign one test timezone to this grid only. No real boundaries.
    db = sqlite3.connect(path)
    try:
        db.enable_load_extension(True)
        db.load_extension('/usr/lib/x86_64-linux-gnu/mod_spatialite.so')
        db.enable_load_extension(False)
        db.executescript("""
        SELECT InitSpatialMetaData(1);
        CREATE TABLE tz_world (TZID TEXT NOT NULL);
        SELECT AddGeometryColumn('tz_world','geom',4326,'MULTIPOLYGON','XY');
        INSERT INTO tz_world (TZID,geom) VALUES ('Australia/Perth',
            GeomFromText('MULTIPOLYGON(((0 0, 1 0, 1 1, 0 1, 0 0)))',4326));
        SELECT CreateSpatialIndex('tz_world','geom');
        """)
    finally:
        db.close()


def probe(root):
    if valhalla.__version__ != '3.9.3':
        raise RuntimeError('unexpected pyvalhalla version')
    pbf = root/'fixture.osm.pbf'
    cases = write_map(pbf)
    print('Synthetic PBF SHA-256', hashlib.sha256(pbf.read_bytes()).hexdigest())
    tiles = root/'tiles'
    tiles.mkdir()
    zone = root/'tz_world.sqlite'
    zone_fixture(zone)
    cfg = copy.deepcopy(valhalla.get_config(tile_dir=str(tiles), tile_extract=''))
    cfg['mjolnir'].update(id_table_size=10000, max_cache_size=30000000, timezone=str(zone),
                          traffic_extract=str(root/'traffic.tar'), admin=str(root/'admin.sqlite'))
    config = root/'config.json'
    config.write_text(json.dumps(cfg, sort_keys=True))
    args = ['valhalla_build_tiles', '-c', str(config), '-j', '1', str(pbf)]

    def execute(argv,cwd):
        subprocess.run(argv, cwd=cwd, check=True, timeout=90)

    from graph_build import native_executor
    native_executor(execute)(args, root)

    actor = valhalla.Actor(str(config))
    # The approach takes roughly 70 s. Test well away from interval boundaries.
    times = [('2026-12-28T08:00', True), ('2026-12-28T14:00', False), ('2026-12-27T08:00', False)]
    failures = []
    if len(cases) * len(times) != 18:
        raise RuntimeError('incomplete via-node or via-way test matrix')
    for (via, mode), (x, locations) in cases.items():
        for departure, active in times:
            req = dict(locations=locations, costing='auto', units='kilometers',
                       date_time=dict(type=1,value=departure), shape_format='polyline6')
            trip = actor.route(req)['trip']
            length = trip['summary']['length']
            shape = polyline.decode(trip['legs'][0]['shape'], precision=6)
            # The detour extends 0.009 degrees east of the junction.
            east = max(lon for lat,lon in shape)-x
            expected = mode == 'permanent' or (mode == 'conditional' and active)
            ok = (east > .008 and 4.3 < length < 4.4) if expected else (abs(east) < .0001 and 2.3 < length < 2.4)
            print(via, mode, departure, length, 'km', 'PASS' if ok else 'FAIL')
            if not ok:
                failures.append((via,mode,departure,length))
    if failures:
        raise RuntimeError('turn restriction route mismatch: '+str(failures))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        probe(Path(tmp))
