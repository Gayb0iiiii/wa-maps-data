# Regional format and baseline

See [README](README.md) for the build entry point. Run builds in a fresh server workspace outside the repository. Preserve the bundled SHA-256 inventory as the comparison baseline. The current CLI passes the verified GA cache path to download_ga.py. The atlas contains approximate town labels and may include border roads. A line alone cannot establish permission or traversability.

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
