# WA track data sources

The combined data is available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The build selects, projects and rounds road geometry, normalises names, adds search aliases and indexes potential overlaps. Source details and licences also travel inside the SQLite database.

© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) via [Geofabrik WA](https://download.geofabrik.de/australia-oceania/australia/western-australia.html), sequence 265, 28 December 2026 at 21:21:02 UTC. ODbL 1.0. The WA extract matched the distributor's MD5 and regional state. The additional reference layers below have their own notices.

## Western Australian government track data

Reviewed 29 December 2026. The two Main Roads acquisition scripts use Python 3 standard libraries only. Run each from a writable data directory. Both generate one WGS84 GeoJSON Feature per line with longitude first. The two files intentionally overlap. Use the full road network for name matching and the subset for surface evidence. Do not add their lengths or treat a road name, surface or presence as proof of public access, current passability or 4WD suitability.

## Main Roads Western Australia

[Main Roads Road Network, IRIS](https://www.arcgis.com/home/item.html?id=c15168722a9f40a4bf3d1227c6800ec5) · [WA catalogue](https://catalogue.data.wa.gov.au/dataset/mrwa-road-network) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

`fetch_mrwa.py` produced `mrwa.geojsonl` with 190,163 unique LineStrings. The source reported its last edit on 28 December 2026 at 21:17:40 UTC. The script checks for missing or duplicate IDs, preserves selected network attributes and requests coordinates to seven decimal places. It includes 174,411 local road, 11,122 state road and 3,602 miscellaneous road segments plus 991 controlled path, 34 proposed road and 3 crossover segments. Exclude the latter three classes for road matching. No surface classification exists in this layer. Official abbreviated names include Holland Trk and Talawana Trk. Avoid assigning names from a single crossing, nearby parallel road, unknown name or disconnected continuation. Retain administrative suffixes and common names in the source record even if display names are normalised. Object IDs may change between refreshes.

[Pavement and Surfacing State](https://catalogue.data.wa.gov.au/dataset/mrwa-pavement-and-surfacing-state) · [bulk GeoJSON](https://hub.arcgis.com/api/download/v1/items/1e5c86eef9f94f53ae0c118173f16da1/geojson?layers=12) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

`fetch_unsealed.py` produced `unsealed.geojsonl` with 241 unique LineStrings where `UNSEALED = Yes` out of 46,557 state road segments, totalling 739.08 km by the source's true-distance fields. The sections belong to Gibb River Rd, Nanutarra Munjina Rd, Goldfields Hwy, Marble Bar Rd, Parker Range Rd, Old Marble Bar Rd (Nullagine) and Monkey Mia Rd. Apply the flag to the actual sections, since other sections of the same roads may be sealed. This does not cover local roads.

Include the following notice with shared material and describe subsequent changes.

> The Commissioner of Main Roads is the creator and owner of the data and Licenced Material, which is accessed pursuant to a Creative Commons (Attribution) Licence, which has a disclaimer of warranties and limitation of liability.

## Other sources reviewed

- [Landgate Roads (Simplified), LGATE-195](https://catalogue.data.wa.gov.au/dataset/roads-simplified-lgate-195) is intended for display. Its [personal use licence](https://www.landgate.wa.gov.au/siteassets/documents/location-data-and-services/licensing/slip-transaction-personal-use-licence-300523.pdf) clauses 1.1 and 4.1 limit reproduction, adaptation and redistribution. The full Roads LGATE-012 product is listed as fee-based. Neither was used.
- [City of Albany 4WD Beach Access Tracks](https://www.arcgis.com/home/item.html?id=9a2a0add506d4a4caa958d514df1bc94) is a useful official planning reference. The city advises against using it for navigation. Its published terms do not clearly grant redistribution rights. The city's [Road and Track Network](https://www.arcgis.com/home/item.html?id=a87ec3be4e4341f590c728f801a67785) requires requests to its custodian for data exports.
- [WA Off-road vehicle map](https://catalogue.data.wa.gov.au/dataset/off-road-vehicle-map) has 25 area records in its [JSON feed](https://www.dlgsc.wa.gov.au/api/off-road-vehicle-map/offroadareas). It uses CC BY-NC 4.0. Area polygons cannot establish road access. Some markers and titles differ. Check access independently.
- [DBCA Long Trails](https://catalogue.data.wa.gov.au/dataset/long-trails) covers walking and cycling trails under CC BY-NC 4.0. [DBCA Roadside Conservation](https://catalogue.data.wa.gov.au/dataset/roadside-conservation-roadside-centerline-dbca-030) concerns vegetation surveys under CC BY-NC 4.0. Neither is a 4WD inventory.

## National source notes for Western Australia

## National Roads, November 2026

Geoscape Roads © Geoscape Australia, [Copyright and Disclaimer Notice](https://geoscape.com.au/legal/data-copyright-and-disclaimer/), supplied through [Geoscience Australia, Digital Atlas of Australia](https://www.arcgis.com/home/item.html?id=3128b5993f4544b287779afbe76f3d72) under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). [Catalogue](https://pid.geoscience.gov.au/dataset/ga/147684) and [feature layer](https://services-ap1.arcgis.com/ypkPEy1AmwPKGNNv/arcgis/rest/services/National_Roads/FeatureServer/0). Metadata describes receipt from Geoscape on 30 November 2026, with a final update planned for December. The layer accessed on 29 December 2026 was named NationalRoads_112026. A publication date does not establish a survey date for a road.

The acquisition script selects state WA where any of the following is present — surface UNSEALED, hierarchy VEHICLE TRACK, feature_type VEHICULAR TRACK, trafficability 4WD or street_type TRACK. ArcGIS exports the lines from GDA2020 into WGS84 at seven decimal places. State is attributed by predominant intersection. Some boundary segments can extend outside WA. The local export retains applicable source identifiers, names, aliases, lifecycle, trafficability and accuracy. Use road_id as the durable ID. ArcGIS OBJECTID identifies a record within a publication and may change between publications.

Status OPERATIONAL is a lifecycle label. Public access, gates, closures, conditions and road ownership require separate evidence. A null trafficability is unknown. In particular vehicle track does not necessarily imply four-wheel-drive-only, and unsealed includes many ordinary roads. National Roads includes data from jurisdictions. Matches to underlying WA datasets are not independent confirmations.

## TOPO250K Roads supplement

© Commonwealth of Australia (Geoscience Australia) 2016. [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). [Layer 434](https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434). The supplementary export contains 10,027 named unsealed road records outside class Track and 4 unnamed Vehicle Track records omitted by an exact class Track filter. There are 1,191 distinct nonblank road labels. The selection uses the same WA bounding box as the project. Many planimetric accuracy values are 100 m and field reliability dates can be decades old. Use as historical evidence only. The export retains nonblank names unchanged and reprojects to WGS84 at seven decimal places.

## WA community and supplementary sources

Checked 29 December 2026. These figures describe the source audit, before comparison with state or national data.

## Open data for the build

- [Overture transportation](https://docs.overturemaps.org/guides/transportation/), [attribution](https://docs.overturemaps.org/attribution/) and [release item](https://stac.overturemaps.org/2026-12-16.0/transportation/segment/00104/00104.json). The December 16 release has a single segment partition intersecting WA. Its source is mainly OpenStreetMap, with TomTom Orbis additions. Within a broad WA rectangle, 32 out of 46,605 track features have TomTom as sole source. The 32 candidate sections total 50.257 km on the WGS84 ellipsoid. No name, surface, or access tags accompany them. Some join roads marked private or permit only. No line has even 19% of its length within 10 m of all highway ways combined in the WA OSM extract. A further 28,031 TomTom road segments have unknown road class, so there is no basis for calling those tracks. Files `overture_tracks.geojson` and `overture_tracks.py` contain just the 32 track candidates and export code. GERS IDs are preserved. Credit Overture Maps Foundation transportation, TomTom, © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Parquet SHA-256 is 87649a53d6ac58eb3165726da1f7507a5f9e1b57a245f56b1419c53214c7b8a5.
- [Wikidata structured data](https://www.wikidata.org/wiki/Wikidata:Licensing) is CC0. Checked 224 direct WA road items and linked WA OSM route and way IDs. Two useful extra search aliases have a reciprocal Wikidata P402 ID and OSM wikidata tag. [Q1033411](https://www.wikidata.org/wiki/Q1033411) adds CSR to relation 8251232 (Canning Stock Route). [Q2548591](https://www.wikidata.org/wiki/Q2548591) adds Kidson Road to relation 9426242 (Kidson Track, also known as Wapet Road). Use for route search only. See `wikidata_route_aliases.json` and `wikidata_route_aliases.py`.
- [Geofabrik WA OSM](https://download.geofabrik.de/australia-oceania/australia/western-australia.html) has 375 route=road relations. Named type=route, route=road direct member ways provide searchable context for unnamed segments including Kennedy Range Loop, Loongana-Madura Road, Bedford Stock Route and Woodland Drive Trail. The one route=tracks relation is a railway. Keep the route name separate from the signed way name and preserve restrictions. Jackie Junction Road is marked access=no and Old Gunbarrel Highway access=private, with permit notes.

## Other sources checked

| Source | Finding |
| --- | --- |
| [GeoNames Australian export](https://download.geonames.org/export/dump/AU.zip) | No useful WA vehicle track features in the R class. The sole WA TRL record was a snorkelling trail. |
| [GRIP4](https://www.globio.info/download-grip-dataset) | CC0 global modelling dataset. The publishers explicitly describe it as unsuitable for navigation. |
| [Bushtrax](https://bushtrax.com/index.php/gpx-files) | 19 WA GPX download groups including Holland Track, Bremer Bay, Black Point, Kennedy Ranges, and Summertime Track. The [publisher](https://bushtrax.com/) invites personal use in navigation software and reserves rights. A good candidate for direct personal overlays or a permission request. No redistribution grant identified. |
| [Trans Australia Trails](https://transaustraliatrail.com.au/pages/disclaimer) | Free motorcycle rides shared by individuals. No open licence for republishing the uploaded GPX files identified. |
| [4x4Earth](https://tracks.4x4earth.com/) | WA track pages exist. The [forum terms](https://4x4earth.com/forum/help/terms/) leave contributors with copyright. No open licence covering the tracks identified. |
| [Trails WA](https://trailswa.com.au/terms-of-use) | Section 12.2 bars adapting or incorporating material in another application. |
| [Newtracs](https://newtracs.com/terms) | Personal use only. The terms prohibit copying, distribution, and derivative works. |
| [ExplorOz](https://www.exploroz.com/termsofuse) | Product licences and contributor permission for ExplorOz products. No open reuse grant identified. |
| [Wikiloc](https://www.wikiloc.com/wikiloc/terms.do) | Terms page refused automated access. No licence established. |
