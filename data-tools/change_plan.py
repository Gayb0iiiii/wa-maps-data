"""Conservative payload accounting for the exact objects a client will request."""
import base64
import initial_graph
import gzip
from hashlib import sha256
import re
from collections import Counter


def signed_objects(old):
    return {v['raw_sha256']: v for _, v in sorted(old['files'].items()) if 'url' in v}


def selected_objects(old, new):
    """Match manifest.assemble's immutable URL reuse, including within-target dedup."""
    by_raw = signed_objects(old)
    for name, entry in sorted(new['files'].items()):
        chosen = by_raw.setdefault(entry['raw_sha256'], entry)
        if chosen['raw_size'] != entry['raw_size']:
            raise ValueError('inconsistent raw size')
        yield name, dict(entry, sha256=chosen['sha256'], size=chosen['size'])


# Mirror client.protocol.KEY's tile subset before any filesystem access.
TILE = re.compile(r'tiles/(?:[01]/[0-9]{3}/|2/[0-9]{3}/[0-9]{3}/)[0-9]{3}\.gph')


def can_reconstruct(name, entry, previous, pack=None):
    if not TILE.fullmatch(name) or not previous:
        return False
    hint = entry.get('reuse_body')
    if not isinstance(hint, dict) or set(hint) != {'prefix_b64', 'body_sha256'}:
        return False
    body_hash = hint['body_sha256']
    if not isinstance(body_hash, str) or not re.fullmatch('[0-9a-f]{64}', body_hash):
        return False
    if not isinstance(hint['prefix_b64'],str) or len(hint['prefix_b64'])!=364:
        return False
    try:
        prefix = base64.b64decode(hint['prefix_b64'], validate=True)
    except (TypeError, ValueError):
        return False
    if (len(prefix) != 272 or entry['raw_size'] <= len(prefix)
            or previous['raw_size'] != entry['raw_size']
            or body_hash != previous.get('semantic_sha256') or body_hash != entry.get('semantic_sha256')
            or entry['sha256'] != entry.get('candidate_sha256', entry['sha256'])):
        return False
    if pack is None:
        # Inventory-only projection. Statewide validation also checks the real bytes.
        return True
    path = pack/name
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry['raw_size']:
        raise ValueError('invalid restored tile')
    raw = path.read_bytes()
    if (raw[:272] != prefix or sha256(raw[272:]).hexdigest() != body_hash
            or sha256(raw).hexdigest() != entry['raw_sha256']):
        return False
    obj = gzip.compress(raw, compresslevel=5, mtime=0)
    return len(obj) == entry['size'] and sha256(obj).hexdigest() == entry['sha256']


# Complete sorted atlas inventories, including index and overview. See FEED.md.
STARTER_ATLAS = '41acb41a7a1a98ea035ed8b937c79af593ad901f2b25561887f6e402cb5911e1'
MIGRATED_ATLAS = '9bc09b9b8a9cdcebdd3eb93bab08fe49b23353040d21a0028c0836e8102008f3'


def atlas_digest(files):
    rows = (f"{k}\t{files[k]['raw_sha256']}\n" for k in sorted(files) if k.startswith('atlas/'))
    return sha256(''.join(rows).encode()).hexdigest()


def compare(old, new, *, pack=None):
    a, b = old['files'], new['files']
    changes = sorted(k for k, v in b.items() if a.get(k, {}).get('raw_sha256') != v['raw_sha256'])
    removed = sorted(a.keys() - b.keys())
    objects = {}
    for files in (a, b):
        for v in files.values():
            identity = (v['size'], v['raw_sha256'], v['raw_size'])
            if objects.setdefault(v['sha256'], identity) != identity:
                raise ValueError('conflicting object')
    have = {v['sha256'] for v in a.values()}
    selected = dict(selected_objects(old, new))
    # The client visits each compressed digest once, with the last logical path
    # from the canonical signed manifest. Keep the same representative.
    unique = {v['sha256']: (k, v) for k, v in selected.items()}
    need, local_codes = {}, set()
    for code, (key, entry) in unique.items():
        if code in have:
            continue
        elif can_reconstruct(key, dict(entry, candidate_sha256=b[key]['sha256']), a.get(key), pack):
            local_codes.add(code)
        else:
            need[code] = entry['size']
    local = {k for k in changes if selected[k]['sha256'] in local_codes}
    relevant = [k for k in changes if k not in local]
    counts = Counter(k.split('/')[0] for k in relevant + removed)
    prior = Counter(k.split('/')[0] for k in a)
    reasons = []
    if not a or not b: reasons.append('empty generation')
    if sum(need.values()) > 500_000_000: reasons.append('over 500 MB')
    migration = ('sequence' not in old and counts['atlas'] == 201 and prior['atlas'] == 274
                 and atlas_digest(a) == STARTER_ATLAS and atlas_digest(b) == MIGRATED_ATLAS)
    # Only the exact starter and reviewed inventory can qualify. Continue to
    # charge all ordinary changes seen in the independent no-timezone build.
    transition = (migration and not removed and counts == initial_graph.COUNTS
                  and initial_graph.matches(old,new))
    ordinary = counts.copy()
    if transition:
        ordinary['tiles'] = initial_graph.CONTROL_TILES
    if sum(ordinary.values()) > .20 * len(a): reasons.append('statewide component churn')
    for layer, count in ordinary.items():
        if layer == 'atlas' and migration:
            continue  # Only this layer's percentage gate. Count every change everywhere else.
        if count > max(5, prior[layer]*.25): reasons.append(layer + ' churn')
    if len(removed) > max(4, len(a)*.01): reasons.append('unexpected deletions')
    payload_layers = Counter()
    for code, size in need.items():
        payload_layers[unique[code][0].split('/')[0]] += size
    fallback = payload_layers.copy()
    for code in sorted(local_codes):
        key, entry = unique[code]
        fallback[key.split('/')[0]] += entry['size']
    whole = sum(entry['size'] for _, entry in unique.values())
    required = sum(need.values())
    # Project client.update.run for a verified predecessor without partial downloads.
    consent = bool(required and (required*4 > whole or required > 64*1024**2 or len(need) == len(unique)))
    diagnostics = {}
    for k in sorted(set(changes) | set(removed) | {k for k,v in selected.items() if v['sha256'] in need}):
        candidate = selected.get(k)
        diagnostics[k] = dict(
            before=a.get(k), after=candidate,
            transfer=('removed' if candidate is None else
                      'download' if candidate['sha256'] in need else
                      'local-body' if candidate['sha256'] in local_codes else 'cached'))
        # Do not retain signed URLs or graph header bytes in diagnostics.
        for side in ('before', 'after'):
            entry = diagnostics[k][side]
            if entry is not None:
                diagnostics[k][side] = {field: entry[field] for field in
                    ('sha256','raw_sha256','size','raw_size','semantic_sha256') if field in entry}
    return dict(routing_migration=transition, atlas_migration=migration, changed=changes, removed=removed, by_layer=dict(counts), reasons=reasons,
                payload_bytes=required, objects=len(need), local_tiles=len(local),
                unique_target_bytes=whole, client_approval_required=consent,
                reconstructed_objects=len(local_codes),
                skipped_files=sum(v['sha256'] not in need for v in selected.values()),
                raw_changed=len(changes), payload_by_layer=dict(payload_layers),
                fallback_payload_bytes=sum(fallback.values()), fallback_payload_by_layer=dict(fallback),
                equivalent=sum(b[k].get('semantic_sha256')==a.get(k,{}).get('semantic_sha256')
                               and 'semantic_sha256' in b[k] for k in changes),
                component_diagnostics=diagnostics)
