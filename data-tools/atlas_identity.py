"""Reuse display group IDs only for unambiguous identical source membership."""
from collections import defaultdict
from hashlib import sha256
import json
import re
from pathlib import Path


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


def identities(groups, chunks):
    members = defaultdict(set)
    for rows in chunks:
        for gid, src, uid, *_ in rows:
            members[gid].add((src,uid))
    result = defaultdict(list)
    for g in groups:
        if members[g['id']]:
            # No matching by alias or geometry proximity alone. A split, merge
            # or ambiguous duplicate membership can never inherit an ID here.
            result[(g['n'], bool(g.get('u')), frozenset(members[g['id']]))].append(g['id'])
    return result


def stabilize(groups, chunks, prior):
    index = json.loads((prior/'index.json').read_bytes())
    if not all(re.fullmatch(r'[0-9]{1,2}-[0-9]{3}', cell) for cell in index['tiles']):
        raise ValueError('unsafe prior atlas cell')
    if {p.name for p in prior.iterdir()} != {'index.json','overview.json'} | {cell+'.json' for cell in index['tiles']}:
        raise ValueError('prior atlas index/file mismatch')
    old_ids = [g['id'] for g in index['groups']]
    if len(set(old_ids)) != len(old_ids):
        raise ValueError('duplicate prior atlas group')
    prior_rows = (json.loads((prior/(cell+'.json')).read_bytes()) for cell in index['tiles'])
    old = identities(index['groups'], prior_rows)
    new = identities(groups.values(), chunks.values())
    assigned = {ids[0]: old[key][0] for key, ids in new.items()
                if len(ids)==1 and len(old.get(key,()))==1}
    reserved = set(assigned.values())
    defaults = {g['id'] for g in groups.values()}
    for gid in sorted(defaults-assigned.keys()):
        replacement = gid
        if replacement in reserved:
            # The legacy bare name may have moved to a newly inserted component.
            # Give the new component a deterministic fresh identifier instead.
            salt = 0
            while replacement in reserved or replacement in defaults:
                replacement = sha256(f'atlas:{gid}:{salt}'.encode()).hexdigest()[:12]
                salt += 1
        assigned[gid] = replacement
        reserved.add(replacement)
    for g in groups.values():
        g['id'] = assigned[g['id']]
    for rows in chunks.values():
        for row in rows:
            row[0] = assigned[row[0]]
