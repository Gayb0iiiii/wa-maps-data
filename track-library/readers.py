"""Input adapters for the read-only WA track library. All coordinates here are lon, lat."""
from collections import defaultdict
from dataclasses import dataclass
import gzip
import json
from pathlib import Path
import re
import sys

import osmium
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data-tools"))
from catalogue import CURATED, GUIDES, restriction
from extract import selected
import download_ga


@dataclass(slots=True)
class Line:
    source: str
    uid: str
    part: int
    shape: object
    name: str | None
    kind: str
    surface: str | None
    fourwd: str | None
    warning: bool
    attrs: dict
    baseline: bool = False

    @property
    def key(self):
        return f"{self.source}-{self.uid}-{self.part}"


def clean(s):
    s = " ".join((s or "").split())
    if re.match(r"^(?:u+nk[n]?own|un[ -]?named|no name)\b", s, re.I):
        return None
    if s.casefold().strip("() ") in {"4wd", "4wd only", "overgrown", "overgrown track", "private road",
                                      "firebreak", "no thru road", "closed", "access track"}:
        return None
    if s.casefold() in {"", "-", "unknown", "unnamed", "unnamed road", "unnamed track",
                        "no name", "un-named", "un-named road", "n/a", "null", "track", "road"}:
        return None
    return s


def title(s):
    s = clean(s)
    if s and s.isupper():
        return re.sub(r"\b(4Wd|4X4|Wa|Dbca|Wapet)\b", lambda m: m[0].upper(), s.title())
    return s


def norm(s):
    # For comparing candidate labels only. Never modify the underlying source text.
    words = re.findall(r"[^\W_]+", s.casefold())
    expand = dict(rd="road", trk="track", hwy="highway", mt="mount", st="street",
                  dr="drive", ln="lane", tce="terrace", ave="avenue", cr="crescent")
    return " ".join(expand.get(w, w) for w in words)


UNSEALED = {"unpaved", "unsealed", "gravel", "dirt", "compacted", "fine_gravel", "ground",
            "earth", "clay", "sand", "mud", "laterite", "rock", "pebblestone"}
ROAD_TYPES = {"unclassified", "service", "road", "tertiary", "secondary", "primary", "trunk"}
TRACK = re.compile(r"\b(?:4wd|4x4|fire ?trail|fire ?track|fire ?break|stock route|beach access|trk|track)\b", re.I)
NAME_KEYS = {"alt_name", "short_name", "reg_name", "official_name", "loc_name", "nat_name",
             "int_name", "old_name", "historic_name", "name:en", "ref"}


def osm_kind(t):
    if "highway" not in t:
        return None
    name = t.get("name", t.get("ref", "")).strip()
    if selected(name, t):
        if t["highway"] == "raceway" or t.get("area") == "yes":
            return "other"
        return "track" if t["highway"] == "track" else "atlas_road"
    if t["highway"] not in ROAD_TYPES or t.get("area") == "yes":
        return None
    if t.get("service") in {"driveway", "parking_aisle", "drive-through", "alley",
                            "haul_road", "haulroad", "slipway", "emergency_access"}:
        return None
    if t.get("4wd_only") == "only" or t.get("4wd_grade") or TRACK.search(name):
        return "track_candidate"
    if t.get("surface") in UNSEALED or t.get("tracktype") in {"grade2", "grade3", "grade4", "grade5"}:
        if t["highway"] != "service" or name or t.get("tracktype") or t.get("surface") in {"sand", "rock", "mud"}:
            return "unsealed"
    return None


def osm(path, places):
    members = defaultdict(list)
    for r in osmium.FileProcessor(str(path), osmium.osm.RELATION):
        if r.tags.get("route") != "road" or r.tags.get("type") != "route":
            continue
        tags = dict(r.tags)
        for m in r.members:
            if m.type == "w":
                members[m.ref].append({"id": r.id, "role": m.role, "tags": tags})
    hazards = {}
    keys = ["place", "access", "barrier", "motorcar", "motor_vehicle", "vehicle", "ford",
            "locked", "access:conditional", "motor_vehicle:conditional", "seasonal"]
    for n in osmium.FileProcessor(str(path), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter(*keys)):
        if n.tags.get("place") in {"city", "town", "village", "hamlet"} and clean(n.tags.get("name")):
            places.append((n.id, clean(n.tags["name"]), n.lon, n.lat))
        elif "barrier" in n.tags or "ford" in n.tags or restriction(dict(n.tags)):
            hazards[n.id] = {"id": n.id, "tags": dict(n.tags)}
    if not places:
        raise ValueError("Missing OSM settlements")
    ways = osmium.FileProcessor(str(path)).with_locations("flex_mem").with_filter(
        osmium.filter.EntityFilter(osmium.osm.WAY)).with_filter(osmium.filter.KeyFilter("highway"))
    for w in ways:
        kind = osm_kind(w.tags)
        if not kind:
            continue
        t = dict(w.tags)
        routes = members.get(w.id, [])
        obstacles = [hazards[n.ref] for n in w.nodes if n.ref in hazards]
        caution = (restriction(t) or bool(obstacles) or any(restriction(r["tags"]) for r in routes)
                   or kind == "other" or t.get("smoothness") == "impassable"
                   or any(re.search(r"\b(closed|impassable|overgrown|private|permit|restricted|no public access|management access)\b",
                                    t.get(k, ""), re.I) for k in ("name", "note", "description"))
                   or t.get("route") == "mtb" or "mtb:scale" in t or "sac_scale" in t)
        attrs = {"way": t}
        if routes:
            attrs["routes"] = routes
        if obstacles:
            attrs["nodes"] = obstacles
        # Invalid coordinates raise. Never bridge a gap by dropping a node.
        shape = shapely.LineString([(n.lon, n.lat) for n in w.nodes])
        yield Line("OSM", str(w.id), 0, shape, clean(t.get("name")), kind, t.get("surface"),
                   t.get("4wd_only"), caution, attrs, selected(t.get("name",t.get("ref","")).strip(), t))


def topo(cache):
    state = json.loads((cache / "state.json").read_text())
    root = cache / state["sha256"]
    if download_ga.digest(root) != state["sha256"]:
        raise ValueError("TOPO250K snapshot mismatch")
    for f in sorted((root / "geo").glob("*.json")):
        for item in json.loads(f.read_bytes()):
            a = item["attributes"]
            for i, pts in enumerate(item["geometry"]["paths"]):
                yield Line("GA", str(a["objectid"]), i, shapely.LineString(pts), title(a["name"]),
                           "historical", a["formation"], None, False, a, True)


def features(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
        for line in stream:
            obj = json.loads(line)
            geom = obj["geometry"]
            coords = geom["coordinates"]
            if geom["type"] == "LineString":
                coords = [coords]
            elif geom["type"] != "MultiLineString":
                raise ValueError("Non-linear input")
            if not coords:
                raise ValueError("Empty feature")
            for i, pts in enumerate(coords):
                yield obj["properties"], i, shapely.LineString(pts)


def national(path):
    for a, i, g in features(path):
        if a["state"] != "WA":
            raise ValueError("Wrong National Roads subset")
        if a["status"] != "OPERATIONAL":
            continue
        if a["hierarchy"] == "BUSWAY":
            continue
        if a["feature_type"] == "VEHICULAR TRACK" or a["hierarchy"] == "VEHICLE TRACK":
            kind = "track"
        elif a["surface"] == "UNSEALED":
            kind = "unsealed"
        else:
            kind = "track_candidate"
        flag = a["trafficability"]
        yield Line("NR", a["road_id"], i, g, title(a["full_street_name"]), kind, a["surface"],
                   "4WD" if flag == "4WD" else None, flag == "4WD" and a["surface"] == "SEALED",
                   {k: v for k, v in a.items() if v is not None})


def main_roads(path, pavement=False):
    for a, i, g in features(path):
        if a["NETWORK_TYPE"] not in {"Local Road", "State Road", "Miscellaneous Road"}:
            continue
        name = clean(a["ROAD_NAME"]) or clean(a["COMMON_USAGE_NAME"])
        if not name:
            continue
        if pavement:
            if a["UNSEALED"] != "Yes":
                raise ValueError("Unexpected sealed section")
            kind = "unsealed"
        elif TRACK.search(name) or TRACK.search(a["COMMON_USAGE_NAME"] or ""):
            kind = "track_candidate"
        else:
            kind = "name_only"
        yield Line("PAVE" if pavement else "MRWA", str(a["OBJECTID"]), i, g, name, kind,
                   "unsealed" if pavement else None, None, "restricted" in name.lower(), a)


WD = {(r["osm_relation"], r["wikidata"]): r["alias"] for r in
      json.loads(Path(__file__).with_name("wikidata_route_aliases.json").read_bytes())}


def labels(row):
    """Yield (name, role, source, source ID). Route membership is distinct from a way name."""
    if row.name:
        yield row.name, "name", row.source, row.uid
        if row.name in CURATED:
            yield CURATED[row.name], "curated", "WA_MAPS", row.name
    if row.source == "OSM":
        tags = row.attrs["way"]
        for k, v in tags.items():
            if k in NAME_KEYS or k.partition(":")[0] in NAME_KEYS:
                for value in v.split(";"):
                    if clean(value):
                        yield clean(value), k, "OSM", row.uid
        for rel in row.attrs.get("routes", []):
            wd = rel["tags"].get("wikidata")
            if (rel["id"], wd) in WD:
                yield WD[rel["id"], wd], "route_alias", "WD", wd
            for k in ("name", "alt_name", "ref", "old_name"):
                for v in rel["tags"].get(k, "").split(";"):
                    if clean(v):
                        yield clean(v), "route_" + k, "OSM_REL", str(rel["id"])
    if row.source == "NR":
        a = row.attrs
        if a.get("street_alias_name"):
            alias = " ".join(a[k] for k in ("street_alias_name","street_alias_type","street_alias_suffix") if a.get(k))
            yield title(alias), "alias", "NR", row.uid
    if row.source in {"MRWA", "PAVE"}:
        alias = clean(row.attrs["COMMON_USAGE_NAME"])
        if alias and alias != row.name:
            yield alias, "common_usage", row.source, row.uid


def extra_topo(path):
    for a, i, g in features(path):
        yield Line("GA_EXTRA", str(a["objectid"]), i, g, title(a["name"]),
                   "historical", a["formation"], None, False, a)


def overture(path):
    for f in json.loads(path.read_text())["features"]:
        a = f["properties"]
        if a["license"] != "ODbL-1.0" or a["class"] != "track" or a["source"] != "TomTom Orbis":
            raise ValueError("Unexpected Overture record")
        yield Line("OV", a["gers_id"], 0, shapely.LineString(f["geometry"]["coordinates"]),
                   None, "track", None, None, False, a)


INPUTS = {"OSM": "western-australia-latest.osm.pbf", "GA": "ga",
          "NR": "national/national_wa.geojsonl.gz", "GA_EXTRA": "national/ga_nontrack.geojsonl.gz",
          "PAVE": "wa-gov/unsealed.geojsonl", "MRWA": "wa-gov/mrwa.geojsonl",
          "OV": "community/overture_tracks.geojson"}


def read(root, *, pbf=None, ga_cache=None):
    paths = {k: root / v for k, v in INPUTS.items()}
    if pbf is not None:
        paths["OSM"] = pbf
    if ga_cache is not None:
        paths["GA"] = ga_cache
    places, rows, quarantine = [], [], []
    seen = set()
    # Order matters for exact duplicates. OSM has richer restrictions, GA is historical.
    for source in (osm(paths["OSM"], places), national(paths["NR"]),
                   main_roads(paths["PAVE"], True), main_roads(paths["MRWA"]),
                   overture(paths["OV"]), topo(paths["GA"]), extra_topo(paths["GA_EXTRA"])):
        batch = sorted(source, key=lambda r: (r.uid, r.part))
        if not batch:
            raise ValueError("Missing layer")
        print(batch[0].source, len(batch), flush=True)
        for r in batch:
            if r.key in seen or not r.uid:
                raise ValueError(f"Duplicate or missing source ID {r.key}")
            seen.add(r.key)
            if r.shape.is_empty or r.shape.length == 0:
                quarantine.append((r.key, "collapsed input", r.shape.wkt))
                continue
            rows.append(r)
    return rows, places, quarantine
