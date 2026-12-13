import json,hashlib,polyline,collections
from pathlib import Path
folder=Path(__file__).resolve().parent/'web'/'atlas'
idx=json.loads((folder/'index.json').read_text())
groups={g['id']:g for g in idx['groups']}
assert len(groups)==len(idx['groups'])
assert all(g['files'] or g.get('guide') for g in groups.values())
assert all(len(k)==12 for k in groups)
refs=collections.defaultdict(set)
hashes={}
for tile in idx['tiles']:
    data=(folder/(tile+'.json')).read_bytes()
    hashes[tile]=hashlib.sha256(data).hexdigest()
    for key,src,uid,info,flags,geom in json.loads(data):
        assert key in groups and src in groups[key]['sources']
        refs[key].add(tile)
        assert len(polyline.decode(geom,6))>=2
for key,g in groups.items():
    assert refs[key]==set(g['files'])
assert any(g['n']=='Kidson Track' and 'wapet road' in [x.lower() for x in g['a']] for g in groups.values())
assert any(g['n']=='Holland Track' and 'GA' in g['sources'] and 'OSM' in g['sources'] for g in groups.values())
print(len(hashes),'regional files verified')
