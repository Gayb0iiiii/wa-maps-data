"""Read-only QA of a WA track library, independent polyline decoder, examples and counts."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

import polyline
from build import verify


def check(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        verify(db)
        n = 0
        for sid, s, w, e, south, north in db.execute(
                "SELECT g.id,g.polyline6,b.west,b.east,b.south,b.north FROM shapes g JOIN bounds b ON g.id=b.id"):
            pts = polyline.decode(s, 6)
            lat, lon = zip(*pts)
            if (len(pts) < 2 or all(p == pts[0] for p in pts) or
                not 110 < w <= min(lon) <= max(lon) <= e < 135 or
                not -38 < south <= min(lat) <= max(lat) <= north < -10):
                raise ValueError(f"Invalid geometry or index {sid}")
            n += 1
        print(n, "geometries decoded with enclosing RTree entries")
        if n != db.execute("SELECT COUNT(*) FROM shapes").fetchone()[0]:
            raise ValueError("Shape count mismatch")
        for key, expected in [("OSM-461295621-0", "Rocky Road"), ("OSM-252435778-0", None),
                              ("OV-4223888d-9c77-41cc-92ea-52b5ffc47768-0", None)]:
            if db.execute("SELECT name,suggestion FROM segments WHERE key=?",(key,)).fetchone() != (None,expected):
                raise ValueError(key)
        if not db.execute("""SELECT 1 FROM fourwd WHERE name='Break Road' AND key='NR-rds6c8092690574-0'
                           AND layer='primary' AND separated_100m""").fetchone():
            raise ValueError("Missing south coast example")
        if db.execute("""SELECT count(*) FROM segments WHERE attrs LIKE '%"access":"private"%' AND NOT caution"""
                      ).fetchone()[0]:
            raise ValueError("Unflagged private road")
        if db.execute("SELECT count(*) FROM segments WHERE name IS NULL AND suggestion IS NOT NULL AND baseline").fetchone()[0] == 0:
            raise ValueError("Missing name evidence")
        for q in ["1","baseline", "layer='primary'", "layer='primary' AND separated_100m",
                  "layer='primary' AND separated_100m AND (kind='track' OR fourwd_tag='4WD')",
                  "layer='primary' AND separated_100m AND fourwd_tag IS NOT NULL"]:
            row = db.execute(f"""SELECT count(*),count(name),count(DISTINCT name COLLATE NOCASE),count(suggestion)
                              FROM segments WHERE {q}""").fetchone()
            print(q, json.dumps(dict(zip(["sections","named","distinct_names","possible_names"],row))))


if __name__ == "__main__":
    check(Path(sys.argv[1]))
