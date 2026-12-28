# WA starter atlas for historical comparison

The machine-readable database is [starter-atlas.zip](starter-atlas.zip).
It contains only the unchanged 272 WA cells, directory index and overview
from the original WA-Maps-Atlas.zip web/atlas directory. The flat container
was repacked for verification. [SHA256SUMS](SHA256SUMS) lists the file hashes.
This historical snapshot does not establish current access or navigability.

## Data rights and changes

© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via [Geofabrik WA](https://download.geofabrik.de/australia-oceania/australia/western-australia.html),
12 December 2026. The OSM derivative and joint directory are available
under the [Open Database Licence 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
Keep attribution and licence notices with redistribution and comply with
the applicable share-alike and machine-readable database requirements.
The generators selected tracks and display features, grouped names and
aliases, simplified overview lines and encoded regional geometry.

© Commonwealth of Australia (Geoscience Australia) 2016.
[TOPO250K Roads, layer 434](https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), retrieved
13 December 2026. The original build selected the WA envelope and Track
class, transformed coordinates to EPSG 4326, rounded them and grouped
names. GA reference geometry is identified separately by GA source IDs.
The survey date is unknown. No endorsement is implied.

Nine [Trails WA guide references](https://trailswa.com.au/trails/trail-types/4wd)
and the [DBCA Lennard Track name](https://library.dbca.wa.gov.au/FullTextFiles/023854.pdf)
are provided for identification. Search aliases include manually curated
terms. No third-party guide text or GPX files are supplied.

## Corresponding atlas source

Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI)

The original [NOTICE](NOTICE) and [GPL v3 text](LICENSE) accompany the code.
The [source directory](source/) contains unchanged atlas generators, the
historical [feed notes](source/FEED.md) and original requirements list.
The notes describe a larger kit. This subset excludes the application,
installer, routing build, private data and full map pack.

For the original atlas build, index_map.py consumed the WA PBF and created
the display database. overview.py derived its overview. In a fresh input
directory, data-tools/extract.py processed that same PBF, download_ga.py
queried the GA envelope and IDs, and catalogue.py used these files and the
display database to write the atlas. The atlas generators used Python 3.12,
osmium 4.4.0, polyline 2.x, Shapely 2.x, NumPy, SciPy and requests. The
historical requirements list also references non-atlas packages and is
incomplete on its own. These scripts are archival source only. The validator
uses the ZIP directly and never executes them.

The repository's 13 December source record identifies WA OSM sequence 249
at 2026-12-12T21:21:21Z, PBF SHA-256
`f3b87625fdb428252b4874987c2a8b95e35e1044a61b39b4ae28e07e19a28df6`.
Live upstream inputs may differ. The original raw snapshots are not part
of this distribution. The reference inventory SHA-256 is
`f633e73b2691b4db1817053f57cf28cc4c77c95c2fc4bdab98b8b488a2752715`.
