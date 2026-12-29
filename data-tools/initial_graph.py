"""Exact initial routing inventory review. Never match a subsequent update."""
import json
from hashlib import sha256

STARTER = '3b0a590505518e1e7a74b2fe62f9ee0ad4790481c1999f44597602e6e8aaf02a'
TARGET = 'c8a6cc2a38ad3a14ae5c65381967f232782c359c02b57734ca15a5c55849abe7'
CONTROL_TILES = 358
COUNTS = dict(atlas=201, features=58, land=1, overview=10, search=34, tiles=2623)


def inventory_digest(target):
    """Recreate regions.build's exact bytes from an independently sorted manifest."""
    def order(path):
        layer, name = path.split('/', 1)
        group = ('features','search','overview','land','tiles','atlas').index(layer)
        if layer in ('tiles','atlas'):
            return group, name
        return group, tuple(map(int, name.split('.')[0].split('-')))

    rows = target['files']
    files = {k: {f: rows[k][f] for f in ('sha256','raw_sha256','size','raw_size')}
             for k in sorted(rows, key=order)}
    inv = {k: target[k] for k in ('schema','valhalla','osm')}
    inv['files'] = files
    return sha256(json.dumps(inv, separators=(',',':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def matches(old, new):
    if ('sequence' in old or new.get('sequence', 1) != 1 or TARGET is None
            or old['files'].keys() != new['files'].keys()):
        return False
    raw = json.dumps(old, sort_keys=True, separators=(',',':'), ensure_ascii=False, allow_nan=False).encode()
    return sha256(raw).hexdigest() == STARTER and inventory_digest(new) == TARGET
