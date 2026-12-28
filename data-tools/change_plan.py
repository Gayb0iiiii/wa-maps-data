"""Conservative payload accounting for the exact objects a client will request."""
import base64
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


def can_reconstruct(name, entry, previous):
    if not name.startswith('tiles/') or not previous:
        return False
    hint = entry.get('reuse_body')
    if not isinstance(hint, dict) or set(hint) != {'prefix_b64', 'body_sha256'}:
        return False
    if not isinstance(hint['prefix_b64'],str) or len(hint['prefix_b64'])!=364:
        return False
    try:
        prefix = base64.b64decode(hint['prefix_b64'], validate=True)
    except (TypeError, ValueError):
        return False
    return (len(prefix) == 272 and entry['raw_size'] > len(prefix)
            and previous['raw_size'] == entry['raw_size']
            and hint['body_sha256'] == previous.get('semantic_sha256') == entry.get('semantic_sha256')
            # A reused prior compressed object is not necessarily the compressor output.
            and entry['sha256'] == entry.get('candidate_sha256', entry['sha256']))


def compare(old, new):
    a, b = old['files'], new['files']
    changes = sorted(k for k, v in b.items() if a.get(k, {}).get('raw_sha256') != v['raw_sha256'])
    removed = sorted(a.keys() - b.keys())
    have = {v['sha256']: (v['size'], v['raw_sha256'], v['raw_size']) for v in a.values()}
    selected = dict(selected_objects(old, new))
    # The client visits each compressed digest once, with the last logical path
    # from the canonical signed manifest. Keep the same representative.
    unique = {v['sha256']: (k, v) for k, v in selected.items()}
    need, local_codes = {}, set()
    for code, (key, entry) in unique.items():
        if have.get(code) == (entry['size'], entry['raw_sha256'], entry['raw_size']):
            continue
        elif can_reconstruct(key, dict(entry, candidate_sha256=b[key]['sha256']), a.get(key)):
            local_codes.add(code)
        else:
            need[code] = entry['size']
    local = {k for k in changes if selected[k]['sha256'] in local_codes}
    relevant = [k for k in changes if k not in local]
    counts = Counter(k.split('/')[0] for k in relevant + removed)
    prior = Counter(k.split('/')[0] for k in a)
    reasons = []
    if not a or not b: reasons.append('empty generation')
    if sum(need.values()) > 25 * 1024**2: reasons.append('over 25 MiB')
    if len(relevant) + len(removed) > .20 * len(a): reasons.append('statewide component churn')
    for layer, count in counts.items():
        if count > max(5, prior[layer]*.25): reasons.append(layer + ' churn')
    if len(removed) > max(4, len(a)*.01): reasons.append('unexpected deletions')
    payload_layers = Counter()
    for code, size in need.items():
        payload_layers[unique[code][0].split('/')[0]] += size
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
    return dict(changed=changes, removed=removed, by_layer=dict(counts), reasons=reasons,
                payload_bytes=sum(need.values()), objects=len(need), local_tiles=len(local),
                skipped_files=sum(v['sha256'] not in need for v in selected.values()),
                raw_changed=len(changes), payload_by_layer=dict(payload_layers),
                fallback_payload_bytes=sum(need.values())+sum(unique[c][1]['size'] for c in local_codes),
                equivalent=sum(b[k].get('semantic_sha256')==a.get(k,{}).get('semantic_sha256')
                               and 'semantic_sha256' in b[k] for k in changes),
                component_diagnostics=diagnostics)
