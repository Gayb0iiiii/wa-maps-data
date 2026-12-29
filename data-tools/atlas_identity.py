"""Match named components by source identity. Keep geographic buckets separate."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re
from pathlib import Path


# Native identities are scoped to a layer. Never coerce a GERS or National
# Roads ID to a number. A small number of rds IDs use mixed-case URL-safe
# tokens instead of lowercase hex. Retain the starter OSM/GA digit grammar.
SOURCE_IDS = {
    'OSM': re.compile(r'[0-9]+'),
    'GA': re.compile(r'[0-9]+'),
    'NR': re.compile(r'rds[A-Za-z0-9_-]{12}'),
    'MRWA': re.compile(r'[1-9][0-9]*'),
    'PAVE': re.compile(r'[1-9][0-9]*'),
    'OV': re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'),
    'GA_EXTRA': re.compile(r'[1-9][0-9]*'),
}


def validate_source(src, uid):
    if (not isinstance(src, str) or src not in SOURCE_IDS or
            not isinstance(uid, str) or not SOURCE_IDS[src].fullmatch(uid)):
        raise ValueError('bad source reference')


def validate_row(row):
    if not isinstance(row, (list, tuple)) or len(row) != 6:
        raise ValueError('bad atlas row')
    gid, src, uid, desc, flags, shape = row
    validate_source(src, uid)
    if (not all(isinstance(v, str) for v in (gid, desc, shape)) or
            type(flags) is not int or not 0 <= flags <= 3):
        raise ValueError('bad atlas metadata')
    return row


def verified_atlas(folder, files):
    """A starter inventory or signed predecessor must authenticate every atlas file."""
    folder = Path(folder)
    expected = {Path(k).name: v for k,v in files.items() if k.startswith('atlas/')}
    if folder.is_symlink() or not folder.is_dir() or not expected:
        raise ValueError('expected verified prior atlas')
    if {p.name for p in folder.iterdir()} != set(expected):
        raise ValueError('prior atlas file set mismatch')
    for name, entry in expected.items():
        path = folder/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != entry['raw_size']:
            raise ValueError('prior atlas file size or type mismatch')
        if sha256(path.read_bytes()).hexdigest() != entry['raw_sha256']:
            raise ValueError('prior atlas raw hash mismatch')
    return folder


def overview_order(current, prior):
    """Retain the existing background draw order only for a complete row match."""
    if prior is None:
        return current
    previous = json.loads((prior/'overview.json').read_bytes())
    if not isinstance(previous, dict) or previous.keys() != current.keys():
        return current

    def rows(values):
        # JSON distinguishes integers, floats and booleans. Preserve duplicates,
        # coordinate order, zoom levels and the entire encoded shape.
        return Counter(json.dumps(row, ensure_ascii=False, allow_nan=False) for row in values)

    for layer in current:
        if not isinstance(previous[layer], list) or rows(previous[layer]) != rows(current[layer]):
            return current
    return previous


def identities(groups, chunks):
    parts = {gid: [] for gid in groups}
    for rows in chunks:
        for row in rows:
            gid, src, uid, _, _, shape = validate_row(row)
            if gid not in parts:
                raise ValueError('unknown atlas group in cell')
            if 'sources' in groups[gid] and src not in groups[gid]['sources']:
                raise ValueError('atlas group missing source')
            parts[gid].append((src, uid, shape))
    members = {gid: frozenset((src, uid) for src, uid, _ in rows) for gid, rows in parts.items()}
    owners = Counter(source for ids in members.values() for source in ids)
    result = defaultdict(list)
    shared_parts = {}
    for gid, g in groups.items():
        # A multipart GA object can contribute to multiple distinct groups.
        # Require all parts of each shared ID to agree, including multiplicity.
        shared = tuple(sorted((src, uid, owners[src, uid], shape)
                              for src, uid, shape in parts[gid] if owners[src, uid] > 1))
        shared_parts[gid] = shared
        # Guide-only references have no geometry. Require the original slug.
        guide = None if members[gid] else g.get('guide')
        if members[gid] or guide:
            result[g['n'], bool(g.get('u')), members[gid], shared, guide].append(gid)
    return result, members, owners, shared_parts


def town_key(group):
    """The catalogue names an unnamed area by town, independently of its roads."""
    area = group.get('area')
    if (group.get('u') is True and isinstance(area, list) and len(area) == 1
            and isinstance(area[0], str) and area[0] and group['n'] == 'Unnamed near ' + area[0]):
        return sha256(('@' + area[0]).encode()).hexdigest()[:12]
    return None


def stabilize(groups, chunks, prior):
    index = json.loads((prior/'index.json').read_bytes())
    if not all(re.fullmatch(r'[0-9]{1,2}-[0-9]{3}', cell) for cell in index['tiles']):
        raise ValueError('unsafe prior atlas cell')
    if {p.name for p in prior.iterdir()} != {'index.json','overview.json'} | {cell+'.json' for cell in index['tiles']}:
        raise ValueError('prior atlas index/file mismatch')
    previous = {g['id']: g for g in index['groups']}
    current = {g['id']: g for g in groups.values()}
    if len(previous) != len(index['groups']):
        raise ValueError('duplicate prior atlas group')
    if len(current) != len(groups):
        raise ValueError('duplicate candidate atlas group')
    prior_rows = (json.loads((prior/(cell+'.json')).read_bytes()) for cell in index['tiles'])
    old, before, old_owners, old_parts = identities(previous, prior_rows)
    new, after, new_owners, new_parts = identities(current, chunks.values())
    assigned = {ids[0]: old[key][0] for key, ids in new.items()
                if len(ids)==1 and len(old.get(key,()))==1}
    reserved = set(assigned.values())
    # Nearest-town display keys are generated from the area itself. An added
    # or deleted road must not rekey all the other cells of the same bucket.
    # Never transfer this exception to a named component, a disjoint replacement
    # or a population split across existing groups.
    old_towns = Counter(map(town_key, previous.values()))
    new_towns = Counter(map(town_key, current.values()))
    for gid in current.keys() & previous.keys():
        if (gid not in assigned and gid not in reserved
                and old_towns[gid] == new_towns[gid] == 1
                and town_key(current[gid]) == gid == town_key(previous[gid])
                and current[gid]['n'] == previous[gid]['n']
                and (before[gid] < after[gid] or after[gid] < before[gid])):
            retained = before[gid] & after[gid]
            if not any(old_owners[x] == new_owners[x] == 1 for x in retained):
                continue
            if any(x in old_owners and x in new_owners for x in before[gid] ^ after[gid]):
                continue
            # A multipart ID may stay in both sets while one of its paths
            # moves to another town. Compare retained parts and owner counts.
            if (tuple(p for p in old_parts[gid] if p[:2] in retained) !=
                    tuple(p for p in new_parts[gid] if p[:2] in retained)):
                continue
            assigned[gid] = gid
            reserved.add(gid)
    for gid in sorted(current.keys()-assigned.keys()):
        replacement = gid
        if gid in previous:
            # The original bare name can become a default for a split, merge
            # or different road. No match means no right to that old ID.
            salt = 0
            while replacement in previous or replacement in reserved or replacement in current:
                replacement = sha256(f'atlas:{gid}:{salt}'.encode()).hexdigest()[:12]
                salt += 1
        assigned[gid] = replacement
        reserved.add(replacement)
    for g in groups.values():
        g['id'] = assigned[g['id']]
    for rows in chunks.values():
        for row in rows:
            row[0] = assigned[row[0]]
