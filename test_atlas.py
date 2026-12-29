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
ways={}
mapped_refs={}
for key,g in groups.items():
    if 'mapped' in g:
        m=g['mapped']
        assert m['source'] in g['sources'] and m['kind'] in ('track','4wd','route','possible')
        assert m['id'] and isinstance(m['id'],str)
        assert len(m['at'])==2 and -37 <= m['at'][0] <= -12 and 110 <= m['at'][1] <= 131
        if m['kind'] in ('possible','route'):
            assert g['ambiguous'] and g['u']
        else:
            assert not g['u']
        mapped_refs[key]=(m['source'],m['id'])
unmatched=set(mapped_refs)
for tile in idx['tiles']:
    data=(folder/(tile+'.json')).read_bytes()
    hashes[tile]=hashlib.sha256(data).hexdigest()
    for key,src,uid,info,flags,geom in json.loads(data):
        assert key in groups and src in groups[key]['sources']
        refs[key].add(tile)
        pts=polyline.decode(geom,6)
        assert len(pts)>=2
        if 'collectionVersion' in idx:
            assert all(-37 <= a <= -12 and 110 <= b <= 131 for a,b in pts)
            assert not (flags & 2) or groups[key]['r']
            if src=='OSM' and not groups[key]['u']:
                assert ways.setdefault(uid,key)==key
            if mapped_refs.get(key)==(src,uid):
                unmatched.discard(key)
for key,g in groups.items():
    assert refs[key]==set(g['files'])
assert any(g['n']=='Kidson Track' and 'wapet road' in [x.lower() for x in g['a']] for g in groups.values())
assert any(g['n']=='Holland Track' and 'GA' in g['sources'] and 'OSM' in g['sources'] for g in groups.values())
print(len(hashes),'regional files verified')
if 'collectionVersion' in idx:
    assert idx['collectionVersion']==1
    assert idx['defaultAccess']==idx['closureStatus']=='unknown'
    assert {'OSM','GA','NR','GA_EXTRA'} <= idx['sources'].keys()
    assert all(value>0 for value in idx['sources'].values())
    assert mapped_refs and not unmatched
    assert idx['osmGroups']==ways
    print(len(mapped_refs),'mapped anchors verified')
