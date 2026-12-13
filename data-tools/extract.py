"""Extract WA atlas evidence. Only the build workspace receives intermediate records.

The first five road fields retain the starter format. Field six contains original
OSM node IDs for separating disconnected roads. IDs are never routing instructions.
"""
import json
from pathlib import Path
import sys
import tempfile

import osmium

# Preserve the v1 order of existing fields, then append new fields in sorted order.
NAMES = ("alt_name", "short_name", "loc_name", "old_name", "official_name", "name:en")
INFO = ("highway", "surface", "4wd_only", "access", "vehicle", "motor_vehicle", "motorcar",
        "tracktype", "access:conditional", "motor_vehicle:conditional", "seasonal")
OTHER = {"permit", "access", "motorcar", "motor_vehicle", "vehicle", "locked", "toll",
         "seasonal", "opening_hours", "oneway", "restriction", "ford", "winter_service",
         "smoothness", "impassable", "maxheight", "maxwidth", "maxweight", "barrier",
         "construction", "proposed", "disused", "abandoned", "temporary", "access_control"}
TRACK_NAMES = {
    "gibb river road", "gunbarrel highway", "anne beadell highway", "gary highway",
    "talawana track", "connie sue highway", "great central road", "tanami road",
    "gary junction road", "kidson track", "canning stock road", "canning stock route",
    "old gunbarrel highway", "canning stock route (alternate route)",
}


def selected(name, tags):
    name = name.casefold()
    return (tags["highway"] not in ("steps", "footway", "cycleway", "path", "bridleway", "pedestrian")
            and (tags["highway"] == "track" or tags.get("4wd_only") in ("yes", "recommended")
                 or name.endswith((" track", "stock route")) or name in TRACK_NAMES))


class Extract(osmium.SimpleHandler):
    def __init__(self, out):
        super().__init__()
        self.out = out

    def way(self, w):
        t = w.tags
        if "highway" not in t:
            return
        name = t.get("name", t.get("ref", "")).strip()
        if not selected(name, t):
            return
        aliases = {k: t[k] for k in NAMES if k in t}
        info = {k: t[k] for k in INFO if k in t}
        for k, v in sorted((tag.k, tag.v) for tag in t):
            head = k.split(":")[0]
            if head in (*NAMES[:5], "reg_name", "nat_name", "int_name", "historic_name"):
                aliases[k] = v
            elif head in OTHER or "conditional" in k.split(":") or k == "4wd_only":
                info[k] = v
        points, nodes = [], []
        for n in w.nodes:
            # Dropping a missing node would draw an invented straight connection.
            if not n.location.valid():
                raise ValueError(f"missing node on way {w.id}")
            points.append((round(n.lat, 6), round(n.lon, 6)))
            nodes.append(n.ref)
        if len(points) < 2:
            raise ValueError(f"invalid way {w.id}")
        print(json.dumps([name, aliases, info, points, w.id, nodes], ensure_ascii=False),
              file=self.out)


def extract(src):
    # Publisher always creates a new working directory.
    with Path("roads").open("x", encoding="utf-8") as out:
        with tempfile.TemporaryDirectory(dir=".") as work:
            Extract(out).apply_file(str(src), locations=True, idx=f"sparse_file_array,{work}/coords")


if __name__ == "__main__":
    extract(sys.argv[1])
