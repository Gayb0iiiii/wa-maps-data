"""Generate verified optional transport objects without changing v1 targets or holds."""
from collections import Counter
import gzip
from hashlib import sha256
import re
import sys
from pathlib import Path

from change_plan import selected_objects
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
from object_patch import LITERAL, MAGIC, OP, restore_object
from protocol import (ASSET, KEY, MIB, atomic, canonical, check_deltas, require,
                      sha, verify_object)

# Re-synchronise after insertions in JSON and binary records. Boundary selection
# affects only compression efficiency. Even a bad match must pass full replay.
BOUNDARY = re.compile(rb'\n|[\x00-\x0f, ][\x00\x10\x20\x40\x80"0-9-]')
FIELDS = ('sha256', 'size', 'raw_sha256', 'raw_size')


def chunks(data):
    pos = 0
    while pos < len(data):
        end = min(len(data), pos+8192)
        match = BOUNDARY.search(data, pos+256, end)
        if match:
            end = match.end()
        yield pos, end, sha256(memoryview(data)[pos:end]).digest()
        pos = end


def encode(base, raw):
    index = {}
    for start, _, digest in chunks(base):
        index.setdefault(digest, start)
    stream = bytearray(MAGIC)
    literal = 0
    run = None
    for start, end, digest in chunks(raw):
        offset = index.get(digest)
        if offset is None:
            continue
        if run is not None:
            source, length = run
            next_byte = source+length
            # Repeated chunks may have an earlier index match. Prefer extending
            # the current copy when the contiguous donor bytes also agree.
            if (start == literal and (offset == next_byte or
                    memoryview(base)[next_byte:next_byte+end-start] == memoryview(raw)[start:end])):
                run = source, length+end-start
                literal = end
                continue
            stream.extend(OP.pack(*run))
        if start > literal:
            stream.extend(OP.pack(LITERAL, start-literal))
            stream.extend(memoryview(raw)[literal:start])
        run = offset, end-start
        literal = end
    if run is not None:
        stream.extend(OP.pack(*run))
    if literal < len(raw):
        stream.extend(OP.pack(LITERAL, len(raw)-literal))
        stream.extend(memoryview(raw)[literal:])
    return stream


def donor(prior, name, entry):
    require(not prior.is_symlink(), 'linked donor root')
    path = prior/'objects'/(entry['sha256']+'.gz')
    if path.exists() or path.is_symlink():
        require(not path.parent.is_symlink(), 'linked donor directory')
        return verify_object(path, entry)
    # The isolated validator already has the authenticated raw atlas only.
    if name.startswith('atlas/') and KEY.fullmatch(name):
        path = prior/name
        if path.exists() or path.is_symlink():
            require(not path.parent.is_symlink() and not path.is_symlink() and path.is_file()
                    and path.stat().st_size == entry['raw_size'], 'invalid atlas donor')
            raw = path.read_bytes()
            require(sha(raw) == entry['raw_sha256'], 'invalid raw atlas donor')
            obj = gzip.compress(raw, compresslevel=5, mtime=0)
            if sha(obj) == entry['sha256'] and len(obj) == entry['size']:
                return raw
    return None


def prepare(old, new, report, prior, feed):
    """Use only verified local predecessors. Never fetch a donor or mutate report."""
    seq = old.get('sequence', 0)+1
    selected = dict(selected_objects(old, new))
    unique = {v['sha256']:(k, v) for k,v in selected.items()}
    recipes = {}
    seen = set(unique) | {v['sha256'] for v in old['files'].values()}
    layers = Counter(report['payload_by_layer'])
    missing = replaced = patch_bytes = 0
    for code, (name, target) in sorted(unique.items()):
        if report['component_diagnostics'].get(name, {}).get('transfer') != 'download':
            continue
        previous = old['files'].get(name)
        if not previous:
            continue
        base = donor(prior, name, previous)
        if base is None:
            missing += 1
            continue
        raw = verify_object(feed/'objects'/(code+'.gz'), target)
        stream = encode(base, raw)
        if len(stream) > 128*MIB:
            continue
        obj = gzip.compress(stream, compresslevel=5, mtime=0)
        digest = sha(obj)
        if digest in seen or digest == previous['sha256']:
            continue
        # Separate shard range above all possible full-object shards.
        shard = (len(selected)+799)//800 + 1 + len(recipes)//800
        patch = dict(sha256=digest, raw_sha256=sha(stream), size=len(obj), raw_size=len(stream),
                     url=f'{ASSET}{seq}-{shard}/{digest}.gz')
        recipe = dict(format='wa-copy-v1', base={k:previous[k] for k in FIELDS}, patch=patch)
        # Include even the first table wrapper when deciding if an offer saves bytes.
        if len(obj)+len(canonical({'deltas': {code:recipe}})) >= target['size']:
            continue
        path = feed/'objects'/(digest+'.gz')
        atomic(path, obj)
        restore_object(base, verify_object(path, patch), target)
        recipes[code] = recipe
        seen.add(digest)
        replaced += target['size']
        patch_bytes += len(obj)
        layers[name.split('/')[0]] += len(obj)-target['size']
    check_deltas(recipes, selected, seq)
    whole = report['payload_bytes']-replaced
    require(whole >= 0 and sum(layers.values()) == whole+patch_bytes, 'inconsistent delta plan')
    return recipes, dict(patches=len(recipes), missing_donors=missing, patch_bytes=patch_bytes,
                         whole_bytes=whole, payload_bytes=whole+patch_bytes,
                         payload_by_layer=dict(layers), recipes_sha256=sha(canonical(recipes)),
                         extra_manifest_bytes=len(canonical({'deltas':recipes}))-1 if recipes else 0)
