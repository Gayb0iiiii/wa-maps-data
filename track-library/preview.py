"""Make an offline comparison for a few areas, using only the delivered database."""
import json
import math
from pathlib import Path
import sqlite3
import sys

import polyline

EXAMPLES = [
    ("NR-rds6c8092690574-0", "Break Road", "West of Denmark", "New section"),
    ("OSM-461295621-0", "Rocky Road", "North of Walpole", "Possible name"),
    ("NR-rds3df00e831111-0", "Dixie Road", "North-west of Walpole", "New section"),
    ("NR-rds0b2bcce1744d-0", "Hammersley Road", "Augusta area", "New section"),
    ("NR-rds9faaa40895e1-0", "Perimeter Road", "Wandering area", "New section"),
    ("NR-rds5f6a635e6a21-0", "Wandoo Road", "Muchea area", "New section"),
    ("OSM-424476985-0", "Kennedy Range Loop", "Gascoyne", "Route name"),
    ("NR-rds349b3e8b9859-0", "Diamond Well-Doolgunna Road", "Mid West", "New section"),
]


def example(db, key, name, area, title):
    r = db.execute("SELECT * FROM tracks WHERE key=?", (key,)).fetchone()
    x, y = r["longitude"], r["latitude"]
    dx = 111.32 * math.cos(math.radians(y))
    dy = 111.1
    span = max(5, r["length_m"] / 850)
    w, h = 2 * span / dx, 2 * span / dy
    rows = db.execute("""SELECT t.key,t.name,t.baseline,t.polyline6 FROM bounds b
        JOIN tracks t ON t.shape_id=b.id WHERE b.west<=? AND b.east>=? AND b.south<=? AND b.north>=?
        AND (t.baseline=1 OR t.layer='primary') ORDER BY t.id""", (x+w,x-w,y+h,y-h))
    lines = []
    for line in rows:
        # Local coordinates in metres, relative to the selected line midpoint.
        pts = [[round((lon-x)*dx*1000),round((y-lat)*dy*1000)] for lat,lon in polyline.decode(line["polyline6"],6)]
        lines.append([line["key"] == key, line["baseline"], line["name"], pts])
    if title == "New section":
        assert r["name"] == name and r["fourwd_tag"] == "4WD" and not r["baseline"]
        detail = ("This whole section sits more than 100 m from the original atlas." if r["separated_100m"]
                  else "Most of this section fills a gap northwest of Walpole. One end approaches an existing track.")
        detail += " National Roads marks it 4WD."
    elif title == "Possible name":
        assert r["suggestion"] == name and not r["name"]
        detail = "National Roads labels the parallel line Rocky Road. The original OpenStreetMap way remains unnamed. This match needs checking."
    else:
        assert db.execute("SELECT 1 FROM names WHERE segment=? AND label=? AND role='route_name'", (r["id"],name)).fetchone()
        detail = "The unnamed dirt track belongs to OpenStreetMap’s Kennedy Range Loop relation. You can now find it by searching for the loop."
    return dict(key=key, name=name, area=area, type=title, detail=detail, lat=y, lon=x, length=r["length_m"],
                span=round(span * 1000), lines=lines)


if __name__ == "__main__":
    db = sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+"?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    data = [example(db, *e) for e in EXAMPLES]
    template = Path(__file__).with_name("preview.html").read_text()
    output = template.replace("/*DATA*/[]", json.dumps(data,separators=(",",":")).replace("<", r"\u003c"))
    credits = [list(r) for r in db.execute("SELECT title,url,licence,attribution FROM sources WHERE source!='OSM_REL'")]
    output = output.replace("/*CREDITS*/[]", json.dumps(credits).replace("<", r"\u003c"))
    Path(sys.argv[2]).write_text(output,encoding="utf-8")
