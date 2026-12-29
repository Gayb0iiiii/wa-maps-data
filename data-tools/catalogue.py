"""Build the separate WA atlas. Run in a clean source workspace after extract.py.

No inferred geometry, access or routing joins. Within one name, OSM ways must
share a node and GA paths must share a recorded endpoint to group together.
A GA component can appear beside one OSM component as a flagged reference if
two distinct GA vertices are within .0009 degrees of its lines and no other
component qualifies. This display heuristic is not a surveyed match. IDs and
geometry remain source-specific. Unnamed lines are explicitly area buckets.
Alias confidence describes name evidence, never road condition or access.
"""
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

import collection
import polyline
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiLineString, Point

from extract import INFO, NAMES, selected
from atlas_identity import overview_order, stabilize

CURATED = {
    "Kidson Track": "WAPET Road", "Gibb River Road": "GRR", "Canning Stock Route": "CSR",
    "Anne Beadell Highway": "ABH", "Gunbarrel Highway": "Gunbarrel Hwy", "Great Central Road": "GCR",
}
GUIDES = [
    ("Holland Track", "holland-track", []),
    ("Gibb River Road", "gibb-river-road", []),
    ("Mt Nameless Access", "mt-nameless-4wd-trail-tom-price", ["Mt Nameless 4WD Trail", "Mount Nameless"]),
    ("Lennard 4WD Track", "lennard-track", ["Lennard Track"]),
    ("Captain Fawcett Track", "captain-fawcett-track", []),
    ("Yeagarup Track", "yeagarup-track-to-yeagarup-beach-pemberton", []),
    ("Thomas River Crossing to Mt Arid", "thomas-river-crossing-to-mt-arid", []),
    ("Kingsford Smith Mail Run", "kingsford-smith-mail-run", []),
    ("The West Kimberley Crossing", "the-west-kimberley-crossing", []),
]


def norm(s):
    return re.sub(r"[\W_]+", "", s.casefold())


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def geometry(points):
    if len(points) < 2 or not all(-90 <= a <= 90 and -180 <= b <= 180 for a, b in points):
        raise ValueError("invalid source geometry")
    if all(p == points[0] for p in points):
        raise ValueError("collapsed source geometry")


def restriction(tags):
    for key, val in tags.items():
        kind = key.partition(":")[0]
        if kind in {"motorcar", "vehicle", "motor_vehicle", "access"} and val not in ("yes", "designated"):
            return True
        if "conditional" in key or kind in ("permit", "opening_hours", "restriction", "construction"):
            return True
        if kind in ("seasonal", "locked", "impassable", "disused", "abandoned") and val != "no":
            return True
    return False


@dataclass
class Record:
    name: str
    pts: list
    source: str
    uid: int | str
    desc: str
    flags: int
    aliases: dict
    nodes: list
    part: int = 0
    supplemental: bool = False
    extra: tuple = ()
    mode: str = ""

    def order(self):
        # Original way IDs outrank GA object IDs, which may be reissued.
        return self.source != "OSM", self.supplemental, self.source, self.uid, self.pts if self.source == "GA" else (), self.part


def ordered(rec, keys):
    return [(k, rec[k]) for k in (*keys, *sorted(set(rec) - set(keys))) if k in rec]


def read_sources(quarantine):
    seen = {}
    with open("roads", encoding="utf-8") as stream:
        for line in stream:
            name, aliases, tags, pts, uid, *tail = json.loads(line)
            if not selected(name, tags):
                continue
            geometry(pts)
            nodes = tail[0] if tail else []
            if nodes and len(pts) != len(nodes):
                raise ValueError("incomplete OSM node list")
            token = digest(json.dumps([name, aliases, tags, pts, nodes], sort_keys=True))
            if uid in seen:
                if seen[uid] != token:
                    raise ValueError(f"conflicting OSM way {uid}")
                continue
            seen[uid] = token
            # Starter field ordering, independent of input tag order.
            desc = " · ".join(k + " " + v for k, v in ordered(tags, INFO) + ordered(aliases, NAMES))
            flags = int(tags.get("4wd_only") in ("yes", "recommended")) + 2 * restriction(tags)
            yield Record(" ".join(name.split()), pts, "OSM", uid, desc, flags, aliases, nodes)

    expected = json.loads(Path("gaids").read_text())
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("GA coverage missing or duplicate expected IDs")
    ids = {}
    for path in sorted(Path("geo").glob("*.json")):
        for item in json.loads(path.read_text()):
            attr = item["attributes"]
            uid = attr["objectid"]
            token = digest(json.dumps(item, sort_keys=True))
            if uid in ids:
                if token != ids[uid]:
                    raise ValueError(f"conflicting GA object {uid}")
                continue
            ids[uid] = token
            parts = item["geometry"]["paths"]
            if not parts:
                raise ValueError("empty GA geometry")
            seen_parts = set()
            for number, part in enumerate(parts):
                pts = [(y, x) for x, y in part]
                # The starter's 5-decimal GA export contains this exact zero-length
                # path. Keep its provenance but do not draw it or infer a replacement.
                if uid == 861 and pts == [(-23.22416, 118.95179)] * 2:
                    quarantine.append(dict(source="GA", id="861", at=pts[0],
                                           reason="coincident endpoints at export precision"))
                    continue
                geometry(pts)
                if tuple(pts) in seen_parts:
                    continue
                seen_parts.add(tuple(pts))
                name = " ".join((attr["name"] or "").split()).title()
                desc = "Topographic reference · " + (attr["formation"] or "unknown surface") + " · access unknown"
                yield Record(name, pts, "GA", uid, desc, 0, {}, [], part=number)
    if set(ids) != set(expected):
        raise ValueError("GA coverage mismatch")


def components(records):
    """Partition one name. No alias is used to derive a geometry association."""
    records = sorted(records, key=Record.order)
    parent = list(range(len(records)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    touches = {}
    for i, row in enumerate(records):
        keys = row.nodes if row.source == "OSM" and not row.supplemental else [
            (row.source, tuple(row.pts[0])), (row.source, tuple(row.pts[-1]))]
        for key in keys:
            a, b = root(i), root(touches.setdefault(key, i))
            parent[max(a, b)] = min(a, b)
    bins = defaultdict(list)
    for i, row in enumerate(records):
        bins[root(i)].append(row)
    if records[0].supplemental:
        return list(bins.values())
    osm = [rows for rows in bins.values() if rows[0].source == "OSM"]
    topo = [rows for rows in bins.values() if rows[0].source == "GA"]
    result = list(osm)
    if not osm or not topo:
        return result + topo
    lines = [MultiLineString([r.pts for r in rows]) for rows in osm]
    for rows in topo:
        candidates = []
        for i, line in enumerate(lines):
            matched = set()
            for row in rows:
                for p in row.pts:
                    if line.distance(Point(p)) <= .0009:
                        matched.add(p)
                    if len(matched) >= 2:
                        break
                if len(matched) >= 2:
                    candidates.append(i)
                    break
        if len(candidates) == 1:
            result[candidates[0]].extend(rows)
        else:
            result.append(rows)
    return result


def group(key, title, unnamed=False):
    return dict(id=digest(key)[:12], n=title, a=[], area=[], sources=[], files=[],
                count=0, tag=False, r=False, u=unnamed, ambiguous=unnamed, evidence=[])


def evidence(g, alias, source, uid, tag, at, confidence):
    alias = alias.strip()
    if not norm(alias) or norm(alias) == norm(g["n"]):
        return
    item = dict(name=alias, source=source, id=str(uid), tag=tag, at=at, confidence=confidence)
    if item not in g["evidence"]:
        g["evidence"].append(item)


def build(database, dest, prior=None, library=None):
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise ValueError("atlas destination must be empty")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        places = sorted((name, *json.loads(geom)[0], z) for name, geom, z in
                        db.execute("select name,geom,z from features where kind='place' and z<=10"))
        roads = []
        for kind, raw in db.execute("select kind,geom from overview where z<=9 and kind not in ('place','river')"):
            pts = json.loads(raw)
            shape = polyline.encode(list(LineString(pts).simplify(.002).coords), 6) if len(pts) >= 2 else ""
            roads.append((kind, shape))
    if not places:
        raise ValueError("no settlements")
    tree = cKDTree([(a, b * .9) for _, a, b, _ in places])
    def town(p):
        return places[tree.query([p[0], p[1] * .9])[1]][0]
    groups = {}
    chunks = defaultdict(list)
    bounds = {}
    sources = Counter()
    named = defaultdict(list)
    def add(g, r, area):
        for field, value in [("area", area), ("sources", r.source)]:
            if value not in g[field]:
                g[field].append(value)
        for tag, values in sorted(r.aliases.items()):
            for alias in values.split(";"):
                evidence(g, alias, r.source, r.uid, tag, r.pts[len(r.pts)//2], "source-tag")
        if library is not None:
            collection.annotate(g, r, evidence)
        g["count"] += 1
        g["tag"] |= bool(r.flags & 1)
        g["r"] |= bool(r.flags & 2)
        for j in range(0, len(r.pts)-1, 1200):
            part = r.pts[j:j+1201]
            x, y = part[len(part)//2]
            tile = f"{math.floor(-x)}-{math.floor(y)}"
            if tile not in g["files"]:
                g["files"].append(tile)
            lat, lon = zip(*part)
            box = bounds.setdefault(tile, [90, 180, -90, -180])
            box[:] = [min(box[0], min(lat)), min(box[1], min(lon)), max(box[2], max(lat)), max(box[3], max(lon))]
            chunks[tile].append([g["id"], r.source, str(r.uid), r.desc, r.flags, polyline.encode(part, 6)])
        sources[r.source] += 1

    quarantine = []
    records = read_sources(quarantine)
    if library is not None:
        records = collection.extend(records, library, Record)
    for r in records:
        key = norm(r.name)
        if key:
            # Supplements get independent identities. Only exact endpoints within
            # one provider can group adjacent sections, never a shared alias.
            if r.supplemental:
                key = f"+{r.source}:{key}"
            if r.mode in ("possible", "route"):
                key = f"?{r.source}:{r.mode}:{key}"
            named[key].append(r)
        else:
            area = town(r.pts[len(r.pts)//2])
            key = "@" + area
            if key not in groups:
                groups[key] = group(key, "Unnamed near " + area, True)
            add(groups[key], r, area)
    curated = {norm(k): v for k, v in CURATED.items()}
    for name, rows in sorted(named.items()):
        sets = components(rows)
        for pos, members in enumerate(sets):
            first = members[0]
            key = name if not pos else f"{name}:{first.source}:{first.uid}"
            if key in groups:  # Distinct paths in a multipart GA object.
                key += ":" + digest(encode(first.pts))
            g = groups[key] = group(key, first.name)
            g["ambiguous"] = len(sets) > 1
            for r in members:
                add(g, r, town(r.pts[len(r.pts)//2]))
            if "GA" in g["sources"] and "OSM" in g["sources"]:
                g["referenceMatch"] = "proximity-only"
                g["ambiguous"] = True
            if name in curated:
                evidence(g, curated[name], "WA Maps", name, "search", first.pts[len(first.pts)//2],
                         "curated-search-only")
    # Guide references are standalone when multiple sections or names could match.
    for title, slug, aliases in GUIDES:
        key = norm(title)
        if key in groups and groups[key]["ambiguous"]:
            key = "guide:" + slug
        g = groups.setdefault(key, group(key, title))
        g["guide"] = slug
        g["sources"].append("Trails WA")
        for alias in aliases:
            src = "DBCA" if alias == "Lennard Track" else "Trails WA"
            ref = "023854.pdf" if src == "DBCA" else slug
            evidence(g, alias, src, ref, "guide", None, "reference-only")

    names = defaultdict(set)
    for key, g in groups.items():
        g["evidence"].sort(key=encode)
        aliases = {}
        for e in g["evidence"]:
            aliases.setdefault(norm(e["name"]), e["name"])
        g["a"] = [aliases[k] for k in sorted(aliases)]
        for field in ["area", "sources", "files"]:
            g[field].sort()
        for label in [g["n"], *g["a"]]:
            names[norm(label)].add(key)
    for keys in names.values():
        if len(keys) > 1:
            for key in keys:
                groups[key]["ambiguous"] = True
    if prior is not None:
        stabilize(groups, chunks, prior)
    if len({g["id"] for g in groups.values()}) != len(groups):
        raise ValueError("group id collision")
    def dump(key, data):
        (dest / (key + ".json")).write_text(encode(data), encoding="utf-8")
    for tile, rows in chunks.items():
        dump(tile, sorted(rows))
    dump("overview", overview_order(dict(roads=sorted(roads), places=places), prior))
    extension = {}
    if library is not None:
        by_id = {g["id"]: g for g in groups.values()}
        extension = dict(collectionVersion=1, osmGroups={
            uid: gid for rows in chunks.values() for gid, src, uid, *_ in rows
            if src=="OSM" and not by_id[gid]["u"]})
    dump("index", dict(**extension, groups=[groups[k] for k in sorted(groups)], tiles=dict(sorted(bounds.items())),
                       sources=sources, defaultAccess="unknown", closureStatus="unknown",
                       overlayOnly=True, quarantine=quarantine, unnamedGrouping="nearest town",
                       aliasCoordinates="WGS84 latitude,longitude or null for an unlocated reference"))
    print(sources, len(groups), "groups", len(chunks), "tiles")


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser()
    cli.add_argument("database", type=Path)
    cli.add_argument("dest", type=Path)
    cli.add_argument("prior", type=Path, nargs="?")
    cli.add_argument("--library", type=Path)
    args = cli.parse_args()
    build(args.database, args.dest, args.prior, args.library)
