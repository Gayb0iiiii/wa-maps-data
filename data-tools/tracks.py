"""Compare two local, fully restored wa-regions-v1 web/atlas folders.

    python3 data-tools/tracks.py OLD/web/atlas NEW/web/atlas

Counts describe the reference directory only. No attempt is made to join
sections into routes or infer the number of passable tracks from group names.
"""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import polyline

SOURCES = ("OSM", "GA")


def load(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 128 * 1024**2:
        raise ValueError("expected regular, bounded atlas component")
    return json.loads(path.read_bytes())


def label(text):
    return " ".join(text.casefold().split())


def delta(a, b):
    return dict(before=len(a), after=len(b), added=len(b - a), removed=len(a - b))


def read(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected a local atlas directory")
    idx = load(root / "index.json")
    groups = {g["id"]: g for g in idx["groups"]}
    if len(groups) != len(idx["groups"]):
        raise ValueError("duplicate atlas group")
    pairs, evidence = set(), set()
    has_evidence = True
    for g in groups.values():
        for alias in g["a"]:
            pairs.add((label(g["n"]), label(alias)))
        if "evidence" not in g:
            has_evidence = False
        for e in g.get("evidence", []):
            evidence.add((e["source"], str(e["id"]), e["tag"], label(e["name"]),
                          e["confidence"], tuple(e["at"] or ())))
    ids = {s: defaultdict(set) for s in SOURCES}
    props = {s: defaultdict(set) for s in SOURCES}
    quarantine = {s: set() for s in SOURCES}
    empty = set()
    for rec in idx.get("quarantine", []):
        quarantine[rec["source"]].add(str(rec["id"]))
    for cell in sorted(idx["tiles"]):
        if not re.fullmatch(r"[0-9]{1,2}-[0-9]{1,3}", cell):
            raise ValueError("unsafe atlas cell")
        for key, src, uid, desc, flags, encoded in load(root / (cell + ".json")):
            if src not in ids or src not in groups[key]["sources"] or not re.fullmatch(r"[0-9]+", uid):
                raise ValueError("bad source reference")
            shape = sha256(encoded.encode("ascii")).digest()
            pts = polyline.decode(encoded, 6)
            if len(pts) < 2:
                raise ValueError("short polyline")
            if all(p == pts[0] for p in pts):
                empty.add(shape)
            ids[src][uid].add(shape)
            props[src][uid].add((shape, desc, flags))
    return dict(ids=ids, props=props, empty=empty, quarantine=quarantine, pairs=pairs,
                evidence=evidence if has_evidence else None, groups=len(groups))


def compare(old_dir, new_dir):
    old, new = read(old_dir), read(new_dir)
    before, after = set(), set()
    results = {}
    for src in SOURCES:
        a, b = old["ids"][src], new["ids"][src]
        qa, qb = old["quarantine"][src], new["quarantine"][src]
        keys = a.keys() & b.keys()
        left = {(i, s) for i, seq in a.items() for s in seq}
        right = {(i, s) for i, seq in b.items() for s in seq}
        la, lb = {s for _, s in left}, {s for _, s in right}
        before.update(la)
        after.update(lb)
        results[src] = dict(
            recorded_ids=delta(a.keys() | qa, b.keys() | qb),
            quarantined_ids=delta(qa, qb),
            displayed_ids=delta(a.keys(), b.keys()),
            geometry_edits_on_shared_ids=sum(a[i] != b[i] for i in keys),
            description_or_flags_only=sum(a[i] == b[i] and old["props"][src][i] != new["props"][src][i]
                                          for i in keys),
            id_shape_pairs=delta(left, right),
            distinct_shapes=delta(la, lb),
            nonzero_shapes=delta(la - old["empty"], lb - new["empty"]))
    ea, eb = old["evidence"], new["evidence"]
    return dict(
        schema="wa-atlas-comparison-v1",
        units=dict(recorded_ids="Original IDs with geometry or a quarantine entry by source",
                   displayed_ids="OSM way or GA object IDs represented by at least one displayed line",
                   distinct_shapes="Exact encoded v1 line chunks, direction and split points retained, IDs ignored",
                   nonzero_shapes="Distinct shapes with at least two distinct vertices",
                   distinct_alias_pairs="Case-folded title and alias, whitespace collapsed, including guide and unnamed entries",
                   alias_evidence="Source, ID, tag, alias, confidence and location. Null means provenance unavailable",
                   groups="Search results only. None of these metrics count connected or drivable routes"),
        sources=results, distinct_shapes=delta(before, after),
        nonzero_shapes=delta(before - old["empty"], after - new["empty"]),
        groups=dict(before=old["groups"], after=new["groups"]),
        distinct_alias_pairs=delta(old["pairs"], new["pairs"]),
        alias_evidence=dict(before=None if ea is None else len(ea), after=None if eb is None else len(eb),
                            comparison=None if ea is None or eb is None else delta(ea, eb)))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: tracks.py OLD/web/atlas NEW/web/atlas")
    print(json.dumps(compare(*sys.argv[1:]), sort_keys=True, indent=2))
