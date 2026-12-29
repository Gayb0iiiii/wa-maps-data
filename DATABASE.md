# Western Australia regional database

Each release offers the entire machine-readable database free of charge. For
sequence N follow the release's **Complete database** link to
`wa-N-database/database.zip`. Keep this permanent URL available for every
published generation, including superseded and interrupted ones.

The ZIP contains the signed manifest, its complete ordinary objects (no
predecessor or delta required), inventory.json for restore.py, and notices.
Verify manifest.json with the independently trusted Ed25519 key. The inventory
is the canonical signed body. Check each objects/<sha256>.gz against its
compressed and decompressed lengths and SHA-256 in the manifest. Use the
linked commit's data-tools/restore.py on the verified directory and a fresh
destination. FEED.md describes the layers. No account, device or live feed
is needed to read the data.

© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)
via [Geofabrik WA](https://download.geofabrik.de/australia-oceania/australia/western-australia.html).
The OSM derivative and joint directory are available under
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Display, land,
overview, places, addresses, search and routing data are selected, simplified,
indexed, grouped and geographically partitioned. See the manifest for source
dates and hashes. Individual contents may carry separate rights.

TOPO250K Roads © Commonwealth of Australia (Geoscience Australia) 2016,
[layer 434](https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Historical WA tracks
selected, reprojected, rounded and grouped. Guide links from
[Trails WA](https://trailswa.com.au/trails/trail-types/4wd) and Lennard Track
name from [DBCA](https://library.dbca.wa.gov.au/FullTextFiles/023854.pdf).
No endorsement or assurance of access, closures or road condition.
Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI).
See NOTICE and LICENSE for software terms.

For the hosted sequence-one bootstrap, initial.json is a separate, signed,
expiring authorisation for this exact ZIP. It binds the original signed
channel and archive length and SHA-256. Expiry affects first installation only.
The machine-readable database offer must remain available after expiry.

## 4WD attribution and downloads

The additional `wa-N-database/atlas.zip` contains just the flat regional atlas JSON files. Use its byte length and SHA-256 in the verified `sources.tracks.archive` field. The regional database above contains the same data.

- Geoscape Roads © Geoscape Australia, [copyright and disclaimer](https://geoscape.com.au/legal/data-copyright-and-disclaimer/), via [Geoscience Australia](https://pid.geoscience.gov.au/dataset/ga/147684).
- [Main Roads Western Australia](https://catalogue.data.wa.gov.au/dataset/mrwa-road-network) and [pavement data](https://catalogue.data.wa.gov.au/dataset/mrwa-pavement-and-surfacing-state). The Commissioner of Main Roads is the creator and owner of the data and Licenced Material, which is accessed pursuant to a Creative Commons (Attribution) Licence, which has a disclaimer of warranties and limitation of liability.
- These layers and additional historical TOPO250K roads are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Lines were selected, transformed, rounded, compared and grouped. Search labels include inferred possible names.
- [Overture Maps Foundation transportation](https://docs.overturemaps.org/attribution/), TomTom, © OpenStreetMap contributors, ODbL 1.0. [Wikidata contributors](https://www.wikidata.org/wiki/Wikidata:Licensing), CC0.

Check current permissions and closures independently.
