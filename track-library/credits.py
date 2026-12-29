"""Edition and attribution for this particular survey of open data."""
import gzip
import hashlib
import json
from pathlib import Path
from readers import INPUTS

HERE = Path(__file__).resolve().parent
ODBL = "https://opendatacommons.org/licenses/odbl/1-0/"
CCBY = "https://creativecommons.org/licenses/by/4.0/"
MR = ("The Commissioner of Main Roads is the creator and owner of the data and Licenced Material, "
      "which is accessed pursuant to a Creative Commons (Attribution) Licence, which has a disclaimer "
      "of warranties and limitation of liability.")
GA = "© Commonwealth of Australia (Geoscience Australia) 2016"
TOPO = "https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434"
OSM = "© OpenStreetMap contributors via Geofabrik. https://www.openstreetmap.org/copyright"
PBF = "https://download.geofabrik.de/australia-oceania/australia/western-australia/western-australia-261228.osm.pbf"
EDITION = "2026-12-28T21:21:02Z, regional sequence 265"
META = {
    "name": "Western Australia track library", "built_from": "WA public sources accessed 2026-12-29",
    "licence": "Combined derivative database under ODbL 1.0. " + ODBL,
    "changes": "Filtered WA roads and tracks, reprojected and rounded to WGS84 polyline6. "
               "Indexed labels, approximate nearest settlements and possible spatial correspondences. "
               "Names and road classes are source reports. No endorsement or permission is implied.",
    "use": "Reference overlay only. Public access, seasonal conditions, closures and passability unknown.",
    "geometry": "WGS84 latitude then longitude, encoded polyline precision 6. EPSG:3577 approximate metres for comparisons.",
    "software": "Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI).",
    "baseline": "wa-maps-data dc07b8639bcda34c8019fa886cd7b735106a9aee selection applied to the same inputs and bounds.",
}
SOURCES = {
    "OSM": ("OpenStreetMap WA ways and places", PBF, ODBL, OSM, EDITION),
    "OSM_REL": ("OpenStreetMap WA road relations", PBF, ODBL, OSM, EDITION),
    "NR": ("National Roads, Digital Atlas of Australia",
           "https://www.arcgis.com/home/item.html?id=3128b5993f4544b287779afbe76f3d72", CCBY,
           "Geoscape Roads © Geoscape Australia, Copyright and Disclaimer Notice "
           "https://geoscape.com.au/legal/data-copyright-and-disclaimer/ via Geoscience Australia",
           "NationalRoads_112026, received 2026-11-30"),
    "GA": ("TOPO250K Roads, Track", TOPO, CCBY, GA, "Historical, survey dates unknown"),
    "GA_EXTRA": ("TOPO250K Roads, other named unsealed and Vehicle Track", TOPO, CCBY, GA, "Historical"),
    "MRWA": ("Main Roads WA, IRIS Road Network", "https://www.arcgis.com/home/item.html?id=c15168722a9f40a4bf3d1227c6800ec5",
             CCBY, MR, "Layer last edited 2026-12-28T21:17:40Z"),
    "PAVE": ("Main Roads WA, Pavement and Surfacing State",
             "https://catalogue.data.wa.gov.au/dataset/mrwa-pavement-and-surfacing-state", CCBY, MR, "Export 2026-12-29"),
    "OV": ("Overture Maps Transportation, TomTom-only tracks",
           "https://stac.overturemaps.org/2026-12-16.0/transportation/segment/00104/00104.json", ODBL,
           "Overture Maps Foundation, TomTom, © OpenStreetMap contributors. https://docs.overturemaps.org/attribution/",
           "2026-12-16.0"),
    "WD": ("Wikidata aliases", "https://www.wikidata.org/wiki/Wikidata:Licensing",
           "https://creativecommons.org/publicdomain/zero/1.0/", "Wikidata contributors", "2026-12-29"),
    "WA_MAPS": ("WA Maps search aliases", "https://github.com/Gayb0iiiii/wa-maps-data", ODBL,
                "WA Maps, based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI)", "dc07b86")
}


def digests(root):
    data = {}
    for src, path in INPUTS.items():
        if src == "GA":
            data[src] = json.loads((root / path / "state.json").read_text())["sha256"]
        else:
            with (gzip.open if path.endswith(".gz") else open)(root / path, "rb") as f:
                data[src] = hashlib.file_digest(f, "sha256").hexdigest()
    data["OSM_REL"] = data["OSM"]
    data["WD"] = hashlib.sha256((HERE / "wikidata_route_aliases.json").read_bytes()).hexdigest()
    return data
