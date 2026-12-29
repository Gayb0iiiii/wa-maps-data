"""Adapt reviewed library rows to the existing regional atlas and Westward directory."""
from collections import defaultdict
from contextlib import closing
import json
import sqlite3

import polyline
from atlas_identity import validate_source

# Keep the raw atlas useful for research without filling Mapped with ordinary gravel roads.
# A provider's explicit 4WD observation is retained even when its line overlaps OSM.
SELECTION = """baseline=0 AND (layer IN ('primary','historical','review') OR fourwd_tag='4WD')"""


def details(row):
    src, kind, surface = row["source"], row["kind"], row["surface"]
    tags = json.loads(row["attrs"])
    if src == "OSM":
        way = tags["way"]
        return " · ".join(k + " " + v for k,v in sorted(way.items()) if k in (
            "highway", "tracktype", "surface", "smoothness", "seasonal", "permit", "4wd_grade",
            "4wd_only", "barrier", "locked", "ford") or k.split(":")[0] in (
            "access", "motorcar", "motor_vehicle", "vehicle") or "conditional" in k)
    desc = {"NR":"National Roads", "OV":"Overture", "GA_EXTRA":"Historical TOPO250K",
            "MRWA":"Main Roads WA · review only", "PAVE":"Main Roads WA"}[src]
    fields = [desc]
    if kind == "track":
        fields.append("vehicle track")
    if surface:
        fields.append(surface)
    if src == "NR" and tags.get("trafficability"):
        fields.append(tags["trafficability"])
    if row["layer"] == "alternate":
        fields.append("overlapping reference")
    fields.append("access unknown")
    return " · ".join(fields)


def enrich(r, row, extra):
    r.flags |= int(row["fourwd_tag"] in ("yes", "recommended", "4WD", "only"))
    if row["caution"]:
        r.flags |= 2
        if "check restrictions" not in r.desc:
            r.desc += " · check restrictions"
    if r.source == "OSM":
        attrs = json.loads(row["attrs"])
        for rel in attrs.get("routes", []):
            for key, value in sorted(rel["tags"].items()):
                if key in ("access", "motorcar", "motor_vehicle", "vehicle", "permit") or "conditional" in key:
                    r.desc += f" · route {key} {value}"
        if attrs.get("nodes"):
            r.desc += " · barrier, crossing or access warning"
    r.extra = extra
    route = sorted({v[0] for v in extra if v[1] == "route_name"})
    # Unnamed lines with evidence must be individually searchable. Never attach the
    # label to a whole nearest-town bucket or silently turn it into a way name.
    if not row["name"]:
        r.name = ""
        if len(route) == 1:
            r.name, r.mode = "Route · " + route[0], "route"
            r.desc += " · unnamed route member"
        elif row["suggestion"]:
            r.name, r.mode = "Possible · " + row["suggestion"], "possible"
            r.desc += " · possible spatial match, name unverified"
    elif row["kind"] != "other" and r.flags & 1:
        r.mode = "4wd"
    elif row["kind"] == "track":
        r.mode = "track"
    return r


def extend(original, path, record):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if db.execute("""SELECT 1 FROM segments GROUP BY source,source_id,part
                          HAVING count(*) > 1 LIMIT 1""").fetchone():
            raise ValueError("Duplicate source segment")
        aliases = defaultdict(list)
        for e in db.execute("""SELECT segment,label,role,source,source_id FROM names
                               WHERE role NOT IN ('name','curated') ORDER BY segment,role,label"""):
            aliases[e[0]].append(tuple(e)[1:])
        # Match by source, ID and part, never by order, label or proximity. The
        # Geofabrik extract includes some offshore ways outside the library bounds.
        old = {(r['source'],r['source_id'],r['part']):r for r in db.execute(
            "SELECT * FROM segments WHERE baseline=1")}
        for r in original:
            match = old.pop((r.source, str(r.uid), r.part), None)
            if match is not None:
                enrich(r, match, aliases[match["id"]])
            yield r
        if old:
            raise ValueError("Library and atlas baseline disagree")
        for row in db.execute("SELECT * FROM tracks WHERE "+SELECTION+" ORDER BY id"):
            src, uid = row["source"], row["source_id"]
            validate_source(src, uid)
            pts = polyline.decode(row["polyline6"], 6)
            if (len(pts) < 2 or all(p == pts[0] for p in pts)
                    or any(not -37 <= a <= -12 or not 110 <= b <= 131 for a,b in pts)):
                raise ValueError("Invalid WA extension line")
            r = record(row["name"] or "", pts, src, uid, details(row), 0, {}, [],
                       part=row["part"], supplemental=True)
            yield enrich(r, row, aliases[row["id"]])


def annotate(g, r, evidence):
    point = r.pts[len(r.pts)//2]
    for label, tag, source, uid in r.extra:
        confidence = ("spatial-suggestion" if tag=="possible" else
                      "route-membership" if tag.startswith("route_") else "source-tag")
        evidence(g, label, source, uid, tag, point, confidence)
    if r.mode in ("route","possible"):
        g["u"] = g["ambiguous"] = True
    if r.mode and r.name and ("mapped" not in g or (r.mode=="4wd" and g["mapped"]["kind"]!="4wd")):
        g["mapped"] = dict(at=point, kind=r.mode, source=r.source, id=str(r.uid))
