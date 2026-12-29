"""Named, historical unsealed roads and Vehicle Track omitted by the Track query."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
from refresh import public_json

URL = "https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434"
WA = dict(geometry="112,-35.5,129,-13.4", geometryType="esriGeometryEnvelope",
          inSR=4326, spatialRel="esriSpatialRelIntersects")
FIELDS = "objectid,name,formation,class,planimetricaccuracy,featurereliability,attributereliability"


def query(**kwargs):
    data = public_json(URL + "/query", {"f": "json", **kwargs})
    if data.get("exceededTransferLimit"):
        raise ValueError("Truncated historical query")
    return data


def selected_ids():
    where = "class <> 'Track' AND formation='Unsealed' AND (name IS NOT NULL OR class='Vehicle Track')"
    ids = sorted(query(where=where, **WA, returnIdsOnly="true")["objectIds"])
    if (not 22000 <= len(ids) <= 60000 or len(set(ids)) != len(ids)
            or not all(type(i) is int and i > 0 for i in ids)):
        raise ValueError("Unexpected historical ID list")
    return ids


def job(ids):
    data = query(objectIds=",".join(map(str, ids)), outFields=FIELDS, outSR=4326, geometryPrecision=7)
    if (data["spatialReference"]["wkid"] != 4326
            or sorted(x["attributes"]["objectid"] for x in data["features"]) != ids):
        raise ValueError("Historical source IDs or CRS changed")
    results = []
    for f in data["features"]:
        paths = f["geometry"]["paths"]
        geom = (dict(type="LineString", coordinates=paths[0]) if len(paths) == 1
                else dict(type="MultiLineString", coordinates=paths))
        attrs = f["attributes"]
        if str(attrs["name"] or "").strip() or attrs["class"] == "Vehicle Track":
            results.append(dict(type="Feature", properties=attrs, geometry=geom, id=attrs["objectid"]))
    return results


def main(target=Path("ga_nontrack.geojsonl.gz")):
    info = public_json(URL, {"f": "json"})
    if (info["id"] != 434 or info["name"] != "TOPO250K_Roads"
            or "Geoscience Australia) 2016" not in info["copyrightText"]
            or "Creative Commons Attribution 4.0" not in info["copyrightText"]):
        raise ValueError("Unexpected TOPO250K service or attribution")
    ids = selected_ids()
    temp = target.with_suffix(".part")
    with ThreadPoolExecutor(3) as pool, gzip.open(temp, "wt", compresslevel=3) as f:
        for rows in pool.map(job, [ids[i:i+450] for i in range(0, len(ids), 450)]):
            for feat in rows:
                f.write(json.dumps(feat, separators=(",", ":")) + "\n")
            if f.tell() > 32*2**20:
                raise ValueError("Oversize historical export")
    if ids != selected_ids():
        raise ValueError("Historical source changed during extraction")
    temp.replace(target)
    return "Historical TOPO250K, survey dates unknown", 0


if __name__ == "__main__":
    print(main())
