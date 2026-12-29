"""Extract unsealed state road sections from the CC BY 4.0 MRWA dataset."""
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
from refresh import check_item, iso, public_json

ITEM = "1e5c86eef9f94f53ae0c118173f16da1"
SERVICE = "https://gisservices.mainroads.wa.gov.au/arcgis/rest/services/OpenData/RoadAssets_DataPortal/MapServer/12"
# Fixed target of the Hub bulk export, avoiding a cross-origin or uncontrolled redirect.
URL = f"https://hub.arcgis.com/api/v3/datasets/{ITEM}_12/downloads/data?format=geojson&spatialRefId=4326&where=1%3D1"


def main(target=Path("unsealed.geojsonl")):
    check_item(ITEM, "Mainroads", SERVICE)
    data, headers = public_json(URL, limit=180*2**20, headers=True)
    if (data["name"] != "Pavement_and_Surfacing_State" or data["type"] != "FeatureCollection"
            or not data["crs"]["properties"]["name"].endswith("CRS84")
            or not 35000 <= len(data["features"]) <= 100000):
        raise ValueError("Unexpected state pavement export")
    revision = int(parsedate_to_datetime(headers["Last-Modified"]).timestamp()) * 1000
    sections = [row for row in data["features"] if row["properties"]["UNSEALED"] == "Yes"]
    if not sections:
        raise ValueError("No unsealed roads")
    out = target.with_suffix(".part")
    with out.open("w", encoding="utf-8") as f:
        for row in sections:
            print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=f)
    out.replace(target)
    return "Hub export last modified " + iso(revision), revision


if __name__ == "__main__":
    print(main())
