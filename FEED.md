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

## Publication format

The full inventory uses wa-regions-v1. A signed envelope holds a signed JSON value and its standard Base64 Ed25519 signature. The signed bytes are UTF-8 JSON using Python 3.12 json.dumps with sort_keys=True, ensure_ascii=False, allow_nan=False and separators (comma, colon). Implement the same number rendering on other platforms. See client/protocol.py for acceptance checks. All raw lengths and compressed lengths are bytes. Payloads are individual gzip members, compression level 5, modification time zero. SHA-256 is lowercase hex. A file name under objects is the compressed digest followed by .gz. No pack archive, HTTP indexing or client secret is required.

The channel has schema, valhalla, sequence, osm, sources with effective watermarks, manifest_url, manifest_size and manifest_sha256. The latter two cover the complete manifest envelope bytes. The complete target repeats the common values and includes the exact commit, graph identifiers, attribution and files keyed by logical path. Each value has version, url, sha256, size, raw_sha256, raw_size, semantic_sha256 and bounds ordered west, south, east, north in WGS84. The version is the first publication sequence for that reused object. Global metadata uses conservative world bounds. Regional bounds may extend beyond their one-degree assignment. A missing key means deletion only after a complete authenticated manifest has been verified.

Preserve the numeric ordering and SQLite types used by regions.py and restore.py. The land blobs are WKB in the starter's latitude-first coordinate order. Geometry arrays use latitude then longitude. Atlas files contain polyline6 geometries with original source IDs. The atlas directory has alias evidence, source references, approximate area labels, ambiguous matches and quarantined source records. Never infer a navigable edge from these references. The routing graph receives only the verified OSM PBF. Conditional restrictions and private access still require independent reader and field verification.

## Graph integrity

The pinned Valhalla 3.9.3 native API checks the complete build ID, common dataset, file size, version, graph ID and serialised header. Never replace a native field or suppress an unexplained byte difference. A different global build ID can change every raw file even where the body is unchanged. See [Valhalla change identification](https://valhalla.github.io/valhalla/concepts/change-identification/).

The optional reuse_body value carries the exact Base64 prefix from the target file and the SHA-256 of the remaining body. Unmodified clients can ignore it and fetch the independently available complete object. A client can concatenate that prefix with an authenticated body from the same tile in a previous generation and recompress in scratch. Require the exact target raw and gzip lengths and SHA-256 values. Otherwise return to the ordinary metered, approval-gated plan. The signed prefix is a byte string, never code or a patch program. The publisher rebuilds the entire graph twice when any tile changes. A byte mismatch stops signing even if all route probes pass.

Map layer rows are stable-sorted before hashing. For JSON atlas comparisons semantic hashes normalise ordering. Graph semantic hashes cover the complete native tile body. These are conservative content fingerprints. They do not prove route equivalence. A full raw SHA-256 remains mandatory. Baseline tile body hashes in history derive from all 3,093 objects restored after both SHA-256 checks against baseline-inventory.json.

## Daily operation

The existing Perth automation is the only schedule. It may invoke the manual dispatch once on main or update build-request.json once per Perth date with the date and public source state to trigger the workflow through the push event. Do not do both. Keep every invocation free of secrets, user paths and device data. Inspect the actual run and its final log. Save effective public watermarks and comparison results in history. The job has read-only permissions, no credentials for signing or uploading and no persistent artifact storage. A fresh hosted runner must bootstrap a new server-side snapshot. The locked persistent runner can apply sequential verified diffs and retain a verified GA cache. On a fresh runner GA refresh failure blocks the build.

Reject payload plans above 25 MiB, churn above 20 percent of all components, churn of more than 25 percent of a layer and more than five keys, or deletions above one percent and more than four keys. These are initial conservative publisher settings. A hold is a failure for publication. Inspect source changes, track provenance, graph determinism and byte counts. Large migrations also require separate explicit approval. No approval permits a corrupt or non-reproducible generation.

## Repeat-build and transfer diagnostics

Both native builds use the identical configuration bytes, absolute verified PBF input, single-thread invocation and freshly recreated graph working directory. Neither graph is edited. The repeat result retains raw/body hashes and bounded byte-offset ranges for differing tile bodies, plus samples of header-only mismatches. The exact-byte requirement remains mandatory.

The transfer estimate follows the actual immutable compressed digest selected by the manifest assembler, not just raw content equality. It reports unique compressed bytes by layer, logical files skipped and the fallback bytes if graph body reconstruction fails. Body reuse requires a same-key prior body fingerprint, equal raw length, a valid native-prefix hint and the exact candidate gzip selection. The client still independently verifies every target hash. These are projections for a fully verified predecessor cache, excluding metadata and transport overhead; the 25 MiB gate is unchanged.

For stable atlas identity and source-level comparisons, place a copy of the original starter's `web/atlas` directory at `<cache>/starter/atlas` (or use the previous signed generation's `<cache>/sequence-N/atlas`). Every file must match its existing inventory entry before use; missing or altered bytes do not create a new baseline. Only unique identical original source membership and title may retain a group ID. No grouping, geometry, restriction or provenance is discarded. If atlas components changed and the prior atlas bytes are unavailable, hold the candidate rather than silently stabilising against a different baseline. This deliberately requires provisioning the verified starter atlas on a persistent publisher; a clean hosted validator can still produce held-build diagnostics.

The validator writes the full report to its external cache and emits changed/missing component hash and size records, per-layer payload totals and graph mismatch diagnostics in the workflow log. Logs remain available under the workflow's existing retention; no new upload action or credentials are needed. Preserve the report on the trusted persistent runner. Hosted temporary directories are still discarded.
