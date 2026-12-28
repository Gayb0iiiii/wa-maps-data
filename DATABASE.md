# Western Australia regional database

Each published release offers the entire machine-readable database free of charge. For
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

For releases listing `sources.timezones` in the signed manifest, routing
nodes use timezone assignments derived from [Timezone Boundary Builder
2026f](https://github.com/evansiroky/timezone-boundary-builder/releases/tag/2026f),
© Timezone Boundary Builder and OpenStreetMap contributors under
[ODbL 1.0](https://github.com/evansiroky/timezone-boundary-builder/blob/2026f/DATA_LICENSE).
The builder uses the 1970 grouping with oceans to assign local times for
turn restrictions. The derived assignments are in the routing graph.
The manifest identifies the original archive, its size and SHA-256.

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
