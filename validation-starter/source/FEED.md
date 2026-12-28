# WA Maps publisher starter

This is an offline build and validation kit. No remote repository, unattended publisher, signing key, cloud storage, installed updater or recurring job is configured. The suggested repo name is unreserved. The recurring task text describes the requested future automation. Select the schedule separately in the task UI. Use a dedicated repo and keep local trip data and developer workspaces out of Git.

The starter includes only the source needed for data builds, a baseline inventory and tests. The full head-unit ZIP contains the same files plus the map. Keep the extracted WA Maps folder on permanent storage. Run commands from its root with Python 3.12 and the dependencies in requirements.txt. Use a clean working folder outside the repo for inputs. The atlas generators also use osmium 4.4.0, requests, numpy and scipy. Install pyvalhalla 3.9.3 with its command line utilities on PATH.

## Build

The existing rebuild.sh creates a fresh OSM display database, local search index and Valhalla graph in a new working folder. The atlas must be regenerated against the same PBF. Use a fresh temporary input directory with ample disk, run extract.py with an absolute path to the verified PBF, run download_ga.py there, then catalogue.py with the absolute path to the new pack/map.db and a fresh absolute destination at web/atlas. Use the same snapshot date for all OSM attribution. The downloader assumes the WA bounding box and must be run with a fresh ID list on refresh. Match every ID before accepting output. The atlas contains selected WA tracks and reference roads, with separate source IDs. Broad geographic filters can include border lines. Town assignments are approximate, no access is implied. The joint directory is a database under ODbL 1.0. Retain source notices and provide the generated database and corresponding build source when redistributing. Source geometry from Geoscience Australia remains CC BY 4.0. Guide links give no rights to republish third party GPX files.

## Local verification

Use a directory with pack and web/atlas together. Each line below is a separate command. Replace the temporary paths with fresh paths as required.

    python data-tools/regions.py . /tmp/wa-feed
    python data-tools/test_change.py . /tmp/wa-feed/inventory.json
    python data-tools/restore.py /tmp/wa-feed /tmp/wa-stage
    cp test_atlas.py test_maps.py server.py /tmp/wa-stage/
    (cd /tmp/wa-stage && python test_atlas.py && python test_maps.py)

Regions.py emits a complete inventory plus gzip objects stored by SHA-256. The bundled baseline-inventory.json describes the supplied snapshot. Use a locked build environment and preserve existing object bytes where raw hashes match. Road features and overview lines belong to the 1-degree cell containing the centre of their bounding box. Search entries use their coordinates. Coast polygons and the overview can have a wider footprint than the assigned cell. Track geometry uses the middle vertex. Valhalla retains its own native tile hierarchy. The directory index and coarse overview are shared metadata. A change to one road may affect multiple components and neighbouring graph tiles.

Restore.py reconstructs the existing SQLite and routing layout on local disk from already trusted, authenticated objects. It does not fetch or verify signatures. Run it only against trusted local builds. It never writes to an existing destination. The whole local database is rebuilt in staging even for small edits. Network transfers can be regional. This separation avoids relying on unstable SQLite page offsets. The web/atlas directory in a staged release must switch in sync with pack. The current installer copies web assets at install time. A new updater must handle both, separate from any app binaries, and leave the trip database alone. No GPU or vehicle hardware is needed to test the kit.

## Sources

- © OpenStreetMap contributors via Geofabrik, 12 Dec 2026, https://www.openstreetmap.org/copyright and https://download.geofabrik.de/australia-oceania/australia/western-australia.html
- © Commonwealth of Australia (Geoscience Australia) 2016, TOPO250K Roads, https://services.ga.gov.au/gis/rest/services/Topographic_Base_Map/MapServer/434 under https://creativecommons.org/licenses/by/4.0/ . WA envelope and track class selected, coordinates rounded, names grouped. Retrieved 13 Dec 2026. Historical reference only.
- https://trailswa.com.au/trails/trail-types/4wd for nine linked guides. https://library.dbca.wa.gov.au/FullTextFiles/023854.pdf for the Lennard Track name. Short search terms such as CSR are manually curated. Other variants come from OSM way tags.
- Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI). See NOTICE and LICENSE.
