"""Read-only attribution of v1 changes. Never feed projections into the map or gates."""
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json

from regions import emit


def cell_cause(old, new):
    """Classify changed cells using complete row multisets, including duplicates."""
    def same(*indices):
        def project(rows):
            return Counter(tuple(row[i] for i in indices) for row in rows)
        return project(old) == project(new)

    if same(0,1,2,3,4,5):
        return 'order_or_encoding'
    if not same(1,2,5):
        return 'source_or_geometry'
    if same(1,2,3,4,5):
        return 'group_only'
    if same(0,1,2,3,5):
        return 'flags_only'
    if same(0,1,2,5):
        return 'description_or_flags'
    return 'group_and_metadata'


# Frozen original WA-Maps-Atlas.zip extract.py and catalogue.py field order and rule.
INFO = ('highway','surface','4wd_only','access','vehicle','motor_vehicle','motorcar',
        'tracktype','access:conditional','motor_vehicle:conditional','seasonal')
NAMES = ('alt_name','short_name','loc_name','old_name','official_name','name:en')


def starter_fields(tags, aliases):
    info = {key:tags[key] for key in INFO if key in tags}
    fields = {**info, **{key:aliases[key] for key in NAMES if key in aliases}}
    restricted = any(info.get(k) in ('private','no','permit','forestry','agricultural',
                                    'customers','destination','delivery')
                     for k in ('motorcar','motor_vehicle','vehicle','access'))
    restricted |= any('conditional' in k for k in info)
    four = info.get('4wd_only') in ('yes','recommended')
    return ' · '.join(k+' '+v for k,v in fields.items()), int(four)+2*int(restricted)


def atlas_changes(prior, target, roads=None):
    counts = Counter()
    before, after = defaultdict(list), defaultdict(list)
    for name in sorted({p.name for root in (prior,target) for p in root.glob('*.json')}
                       - {'index.json','overview.json'}):
        a, b = prior/name, target/name
        left = a.read_bytes() if a.exists() else None
        right = b.read_bytes() if b.exists() else None
        old = json.loads(left) if left is not None else []
        new = json.loads(right) if right is not None else []
        if left is None or right is None:
            counts['added' if left is None else 'removed'] += 1
        else:
            counts['unchanged' if left == right else cell_cause(old,new)] += 1
        if roads is not None:
            for source, rows in ((before, old),(after, new)):
                for _, src, uid, desc, flags, shape in rows:
                    if src == 'OSM':
                        source[uid].append((shape,desc,flags))
    result = dict(cells=dict(counts))
    if roads is not None:
        # Only compare properties for the same ID and full geometry multiset.
        pending = {uid for uid in before.keys() & after.keys()
                   if sorted(before[uid]) != sorted(after[uid])
                   and sorted(r[0] for r in before[uid]) == sorted(r[0] for r in after[uid])}
        matches = Counter()
        with roads.open(encoding='utf-8') as stream:
            for line in stream:
                _, aliases, tags, _, uid, *_ = json.loads(line)
                uid = str(uid)
                if uid in pending:
                    fields = starter_fields(tags, aliases)
                    ok = all((desc, flags) == fields for _, desc, flags in before[uid])
                    matches['starter_projection_matches' if ok else 'starter_projection_differs'] += 1
                    pending.remove(uid)
        if pending:
            matches['missing_input'] = len(pending)
        result['osm_metadata_ids'] = dict(matches)
    return result


def feature_projection(objects, previous, candidate, changed):
    """Could removing the added info suffix reproduce every byte of a starter cell?

    Values may themselves contain delimiters. This is a byte compatibility test,
    never proof of a tag's origin. Never use projected rows to generate output.
    """
    counts = Counter()
    for name in changed:
        if not name.startswith('features/'):
            continue
        if name not in previous:
            counts['added'] += 1
            continue
        entry = candidate[name]
        obj = (objects/(entry['sha256']+'.gz')).read_bytes()
        if len(obj) != entry['size'] or sha256(obj).hexdigest() != entry['sha256']:
            raise ValueError('feature object changed during comparison')
        raw = gzip.decompress(obj)
        if len(raw) != entry['raw_size'] or sha256(raw).hexdigest() != entry['raw_sha256']:
            raise ValueError('feature content changed during comparison')
        projected = []
        for line in raw.splitlines():
            row = json.loads(line)
            fields = row[3].split(' · ')
            for i, field in enumerate(fields):
                key = field.partition(' ')[0]
                if key in ('vehicle','seasonal','permit') or ('conditional' in key and key != 'access:conditional'):
                    row[3] = ' · '.join(fields[:i])
                    line = emit(row)
                    break
            projected.append(line)
        old = previous[name]
        data = b'\n'.join(sorted(projected))+b'\n'
        same = len(data) == old['raw_size'] and sha256(data).hexdigest() == old['raw_sha256']
        counts['matches' if same else 'differs'] += 1
    return dict(counts)
