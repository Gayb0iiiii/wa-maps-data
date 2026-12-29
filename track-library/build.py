"""Assemble a standalone SQLite reference database. The production feed is untouched."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import tempfile

import numpy as np
from scipy.spatial import cKDTree
import shapely as sh

from credits import HERE, META, SOURCES, digests
from readers import GUIDES, labels, norm, read
from spatial import PROJECT, analyse, prepare


def encode_batch(shapes):
    """Encode WGS84 lines as latitude-first polyline6, resetting deltas at every line."""
    xy, parents = sh.get_coordinates(shapes, return_index=True)
    starts = np.r_[0, 1 + np.flatnonzero(np.diff(parents))]
    coords = np.rint(xy[:, ::-1] * 1e6).astype(np.int64)
    delta = np.diff(coords, axis=0, prepend=[[0, 0]])
    delta[starts] = coords[starts]
    delta = delta.ravel()
    z = (delta << 1) ^ (delta >> 63)
    # Each shifted 5-bit group emits one character, including an initial zero group.
    groups = z[:, None] >> np.arange(0, 30, 5)
    mask = np.column_stack((np.ones(len(z), bool), groups[:, :-1] >= 32))
    data = ((groups & 31) + (groups >= 32) * 32 + 63)[mask].astype(np.uint8).tobytes()
    offsets = np.r_[0, np.cumsum(np.add.reduceat(mask.sum(axis=1), starts * 2))]
    return [data[a:b].decode("ascii") for a, b in zip(offsets, offsets[1:])]


def insert(db, rows, places, quarantine, duplicates, isolated, overlap, proposals, hashes, editions=None):
    db.executescript((HERE / "schema.sql").read_text())
    db.executemany("INSERT INTO sources VALUES(?,?,?,?,?,?,?)",
                   [(k, *v, hashes.get(k)) for k, v in SOURCES.items()])
    db.executemany("INSERT INTO metadata VALUES(?,?)", META.items())
    if editions:
        db.execute("UPDATE metadata SET value=? WHERE key='built_from'", ("Regional build, see sources",))
        db.executemany("UPDATE sources SET edition=? WHERE source=?", [(v, k) for k,v in editions.items()])
    db.executemany("INSERT INTO guides VALUES(?,?,?)",
                   [(title, "https://trailswa.com.au/trails/trail/" + slug, json.dumps(aliases))
                    for title, slug, aliases in GUIDES])
    db.executemany("INSERT INTO quarantine VALUES(?,?,?)", quarantine)
    settlements = cKDTree(np.column_stack(PROJECT(*np.array([p[2:] for p in places]).T)))
    active = [i for i, r in enumerate(rows) if r.kind != "name_only"]
    for start in range(0, len(active), 4000):
        batch = active[start:start+4000]
        gs = np.array([rows[i].shape for i in batch])
        boxes = sh.bounds(gs)
        lengths = sh.length(sh.transform(gs, PROJECT, interleaved=False))
        mid = sh.get_coordinates(sh.line_interpolate_point(gs, .5, normalized=True))
        dist, near = settlements.query(np.column_stack(PROJECT(*mid.T)))
        strings = encode_batch(gs)
        for k, i in enumerate(batch):
            r, rid = rows[i], i + 1
            x, y = map(float, mid[k])
            shape_id = duplicates.get(i, i) + 1
            if i not in duplicates:
                west, south, east, north = map(float, boxes[k])
                db.execute("INSERT INTO shapes VALUES(?,?,?,?,?)",
                           (rid, strings[k], round(float(lengths[k]), 3), round(y, 6), round(x, 6)))
                db.execute("INSERT INTO bounds VALUES(?,?,?,?,?)", (rid, west, east, south, north))
            area = places[near[k]][1]
            layer = "primary"
            if r.kind == "historical":
                layer = "historical"
            elif i in overlap:
                layer = "alternate"
            elif r.kind == "other" or r.source == "MRWA":
                layer = "review"
            evidence = list(labels(r))
            suggested = None
            if i in proposals:
                _, _, votes = proposals[i]
                winner = max(votes, key=lambda v: (v[1], -v[0]))[0]
                suggested = rows[winner].name
                evidence.extend((rows[j].name, "possible", rows[j].source, rows[j].uid) for j, _ in votes)
            for value in list(evidence):
                if not value[0]:
                    raise ValueError(f"Empty name at {r.key}")
            attrs = json.dumps(r.attrs, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)
            caution = r.warning or bool(re.search(r"\b(closed|overgrown|private|permit|restricted|impassable)\b",
                                                   attrs, re.I))
            db.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (rid, r.key, r.source, r.uid, r.part, shape_id, r.name, area, round(dist[k]/1000, 2),
                        r.kind, (r.surface or "").lower() or None, r.fourwd, int(caution), int(r.baseline),
                        int(isolated[i]), layer, suggested, attrs))
            db.executemany("INSERT INTO names VALUES(?,?,?,?,?)", [(rid, *e) for e in sorted(set(evidence))])
            for what, links in (("overlap", overlap), ("possible", proposals)):
                if i in links:
                    hits, total, support = links[i]
                    purpose = "exact" if what == "overlap" and i in duplicates else what
                    db.executemany("INSERT INTO matches VALUES(?,?,?,?,?,?)",
                                   [(rid, purpose, rows[j].key, n, total, hits) for j, n in support])
            terms = {v[0] for v in evidence}
            terms.update(norm(s) for s in list(terms))
            db.execute("INSERT INTO search(rowid, labels, area) VALUES(?,?,?)",
                       (rid, " | ".join(sorted(terms)), area))
        if start % 40000 == 0:
            print("Stored", start + len(batch), "of", len(active), flush=True)
    db.executescript("""
        CREATE INDEX segment_shape ON segments(shape_id);
        CREATE INDEX segment_source ON segments(source,source_id);
        CREATE INDEX segment_name ON segments(name COLLATE NOCASE);
        CREATE INDEX segment_area ON segments(area COLLATE NOCASE);
        CREATE INDEX name_lookup ON names(label COLLATE NOCASE);
        CREATE INDEX linked ON matches(other_key);
        INSERT INTO search(search) VALUES('optimize');
        INSERT INTO search(search) VALUES('integrity-check');
        ANALYZE;
    """)


def verify(db, *, reference=True):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Database integrity failure")
    for query in [
        "SELECT id FROM segments WHERE name IS NOT NULL AND suggestion IS NOT NULL",
        "SELECT id FROM segments WHERE NOT json_valid(attrs) OR (baseline AND separated_100m)",
        "SELECT id FROM segments WHERE layer='primary' AND source IN ('GA','GA_EXTRA')",
        "SELECT id FROM segments EXCEPT SELECT rowid FROM search",
        "SELECT id FROM shapes EXCEPT SELECT id FROM bounds",
        "SELECT shape_id FROM overlay GROUP BY shape_id HAVING count(*)>1",
    ]:
        if db.execute(query).fetchone():
            raise ValueError(query)
    if db.execute("SELECT rtreecheck('bounds')").fetchone() != ("ok",):
        raise ValueError("Damaged RTree")
    if not reference:
        return
    for phrase in ("Holland Track", "Kidson Road", "Kennedy Range Loop", "CSR", "Dixie Road"):
        if not db.execute("SELECT 1 FROM search WHERE search MATCH ?", ('"'+phrase+'"',)).fetchone():
            raise ValueError("Missing expected search result for " + phrase)


def save(dest, hashes, data, *, editions=None):
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        tmp = Path(temp) / "library.sqlite"
        with closing(sqlite3.connect(tmp)) as db:
            db.execute("PRAGMA cache_size=-180000")
            insert(db, *data, hashes, editions)
            db.commit()
            verify(db, reference=editions is None)
        tmp.rename(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    hashes = digests(args.inputs)
    if hashes != json.loads((HERE / "snapshot.json").read_text()):
        raise ValueError("Input editions changed. Review credits and source counts before replacing snapshot.json.")
    rows, places, quarantine = read(args.inputs)
    rows, projected, duplicates = prepare(rows, quarantine)
    result = analyse(rows, projected, duplicates)
    save(args.destination, hashes, (rows, places, quarantine, duplicates, *result))


if __name__ == "__main__":
    main()
