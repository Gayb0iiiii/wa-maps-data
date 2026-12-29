"""Fetch the WA unsealed road and vehicular track subset of GA National Roads.

Geoscape Roads © Geoscape Australia. CC BY 4.0 via Geoscience Australia.
https://www.arcgis.com/home/item.html?id=3128b5993f4544b287779afbe76f3d72
https://geoscape.com.au/legal/data-copyright-and-disclaimer/
"""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import re
import tempfile
from refresh import check_item, iso, public_json

SERVICE = 'https://services-ap1.arcgis.com/ypkPEy1AmwPKGNNv/arcgis/rest/services/National_Roads/FeatureServer/0'
FILTER = ("state='WA' AND (surface='UNSEALED' OR hierarchy='VEHICLE TRACK' "
          "OR feature_type='VEHICULAR TRACK' OR trafficability='4WD' OR street_type='TRACK')")
FIELDS = ('OBJECTID,road_id,full_street_name,street_alias_name,street_alias_type,street_alias_suffix,'
          'feature_type,hierarchy,subtype,status,surface,trafficability,state,source,'
          'horizontal_accuracy,jurisdiction_control,date_modified,one_way,travel_direction')
STEP = 42000

ITEM = "3128b5993f4544b287779afbe76f3d72"


def request(endpoint, **kwargs):
    return public_json(SERVICE + endpoint, {"f": "json", **kwargs})


def edition():
    meta = request("")
    name = meta["name"]
    if meta["serviceItemId"] != ITEM or not re.fullmatch(r"NationalRoads_(?:0[1-9]|1[012])20[0-9]{2}", name):
        raise ValueError("Unexpected National Roads service or publication name")
    return name, meta["editingInfo"]["dataLastEditDate"]


def download(block):
    folder, lo, hi = block
    path = folder / f"{lo:08}.jsonl.gz"
    cursor = lo
    ids = []
    with gzip.open(path, "wb", compresslevel=3) as fh:
        while True:
            data = request("/query", where=f"OBJECTID > {cursor} AND OBJECTID <= {hi} AND {FILTER}",
                           orderByFields="OBJECTID ASC", f="geojson", outSR=4326, outFields=FIELDS,
                           geometryPrecision=7, resultRecordCount=2000)
            for feature in data["features"]:
                oid = feature["properties"]["OBJECTID"]
                if type(oid) is not int or not cursor < oid <= hi:
                    raise ValueError("Invalid National Roads page order")
                cursor = oid
                ids.append(oid)
                fh.write((json.dumps(feature, separators=(",", ":")) + "\n").encode())
            if fh.tell() > 96*2**20:
                raise ValueError("Oversize National Roads block")
            if (len(data["features"]) < 2000 and not data.get("properties", {}).get("exceededTransferLimit")
                    and not data.get("exceededTransferLimit")):
                break
            if not data["features"]:
                raise ValueError("Empty National Roads page reported more features")
    return path, ids, path.stat().st_size


def source_ids(lo):
    where = f"OBJECTID > {lo} AND OBJECTID <= {lo+5*STEP} AND {FILTER}"
    reply = request("/query", where=where, returnIdsOnly="true")
    if reply.get("exceededTransferLimit"):
        raise ValueError("Partial National Roads ID list")
    return sorted(reply["objectIds"] or [])


def main(target=Path("national_wa.geojsonl.gz")):
    check_item(ITEM, "aus_digitalatlas", SERVICE.removesuffix("/0"))
    name, revision = edition()
    top = request("/query", where="1=1", outFields="OBJECTID", orderByFields="OBJECTID DESC",
                  resultRecordCount=1, returnGeometry="false")["features"][0]["attributes"]["OBJECTID"]
    if type(top) is not int or not 3000000 <= top <= 9000000:
        raise ValueError("Unexpected national ID range")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp)
        blocks = [(folder, i, min(i+STEP, top)) for i in range(0, top, STEP)]
        ids = []
        combined = folder / "national.gz"
        with ThreadPoolExecutor(4) as pool, combined.open("wb") as out:
            for file, rows, size in pool.map(download, blocks):
                ids.extend(rows)
                if out.tell() + size > 200*2**20:
                    raise ValueError("Oversize national export")
                out.write(file.read_bytes())
        with ThreadPoolExecutor(3) as pool:
            expected = [i for batch in pool.map(source_ids, range(0, top, 5*STEP)) for i in batch]
        if ids != expected or (name, revision) != edition():
            raise ValueError("National Roads ID set or publication changed during export")
        combined.replace(target)
    return name + ", layer last edited " + iso(revision), revision


if __name__ == "__main__":
    print(main())
