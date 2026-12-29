"""Download the Main Roads WA IRIS road network under CC BY 4.0."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from refresh import check_item, iso, public_json

ITEM = "c15168722a9f40a4bf3d1227c6800ec5"
URL = "https://services2.arcgis.com/cHGEnmsJ165IBJRM/arcgis/rest/services/NTWK_IRIS_Road_Network_View2/FeatureServer/0"
FIELDS = "OBJECTID,ROAD,ROAD_NAME,COMMON_USAGE_NAME,NETWORK_TYPE,RA_NAME,LG_NAME,START_SLK,END_SLK,CWY,NETWORK_ELEMENT"
BATCH = 1000


def request(path, **params):
    return public_json(URL + path, {"f": "json", **params})


def revision():
    meta = request("")
    if meta["serviceItemId"] != ITEM or meta["name"] != "RIME.NTWK_IRIS_Road_Network":
        raise ValueError("Unexpected IRIS layer")
    return meta["editingInfo"]["dataLastEditDate"]


def batch(offset):
    response = request("/query", f="geojson", where="1=1", outFields=FIELDS,
                       outSR=4326, orderByFields="OBJECTID ASC",
                       resultOffset=offset, resultRecordCount=BATCH, geometryPrecision=7)
    return response["features"]


def main(target=Path("mrwa.geojsonl")):
    check_item(ITEM, "Mainroads", URL.removesuffix("/0"))
    before = revision()
    count = request("/query", where="1=1", returnCountOnly="true")["count"]
    if type(count) is not int or not 150000 <= count <= 350000:
        raise ValueError("Unexpected IRIS size")
    last = 0
    out = target.with_suffix(".part")
    with out.open("w", encoding="utf-8") as f, ThreadPoolExecutor(4) as pool:
        for i, rows in enumerate(pool.map(batch, range(0, count, BATCH))):
            if len(rows) != min(BATCH, count - i * BATCH):
                raise ValueError("Unexpected IRIS page length")
            for row in rows:
                oid = row["properties"]["OBJECTID"]
                if type(oid) is not int or oid <= last:
                    raise ValueError("Duplicate or unordered IRIS object ID")
                last = oid
                print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=f)
            if f.tell() > 320*2**20:
                raise ValueError("Oversize IRIS layer")
    if before != revision():
        raise ValueError("IRIS changed during extraction")
    out.replace(target)
    return "Layer last edited " + iso(before), before


if __name__ == "__main__":
    print(main())
