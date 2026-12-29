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

Reject aggregate compressed payload plans above 500,000,000 bytes (500 MB), churn above 20 percent of all components, churn of more than 25 percent of a layer and more than five keys, or deletions above one percent and more than four keys. These are initial conservative publisher settings. A hold is a failure for publication. Inspect source changes, track provenance, graph determinism and byte counts. Large migrations also require separate explicit approval. No approval permits a corrupt or non-reproducible generation.

The sole layer exception covers the approved 201-of-274 starter transition
observed at regional sequence 265 in [run 52438556178](https://github.com/Gayb0iiiii/wa-maps-data/actions/runs/52438556178).
It replaces the prior sequence 264 target. Against that target, cells 17-122,
31-115 and 32-116 changed, along with the index and overview. Counts alone
do not qualify a migration. All 201 changes count toward statewide churn,
download consent and normal transfer accounting. This decision does not
approve any routing migration.

To reproduce the two fingerprints in change_plan.py, start with baseline-inventory.json and overlay each logged atlas COMPONENT after checking its before hash. This run had zero deletions. For each inventory hash the concatenated UTF-8 rows of atlas path, tab, lowercase raw SHA-256 and newline in ascending path order. Any other pair or a signed predecessor uses the usual 25 percent rule (68 of 274). A later high-churn snapshot needs fresh review.

## Repeat-build and transfer diagnostics

Both native builds use the identical configuration bytes, absolute verified PBF input, single-thread invocation and freshly recreated graph working directory. Neither graph is edited. The repeat result retains raw/body hashes and bounded byte-offset ranges for differing tile bodies, plus samples of header-only mismatches. The exact-byte requirement remains mandatory.

The transfer estimate follows the actual immutable compressed digest selected by the manifest assembler, not just raw content equality. It reports unique compressed bytes by layer, logical files skipped and the fallback bytes if graph body reconstruction fails. Body reuse requires a same-key prior body fingerprint, equal raw length, a valid native-prefix hint and the exact candidate gzip selection. The client still independently verifies every target hash. These object counts assume a fully verified predecessor cache. The transfer check below adds the signed metadata before applying the 500 MB ceiling.

For stable atlas identity and source-level comparisons, place a copy of the original starter's `web/atlas` directory at `<cache>/starter/atlas` (or use the previous signed generation's `<cache>/sequence-N/atlas`). Every file must match its existing inventory entry before use; missing or altered bytes do not create a new baseline. Named group inheritance requires unique identical original source membership and title. No grouping, geometry, restriction or provenance is discarded. If atlas components changed and the prior atlas bytes are unavailable, hold the candidate rather than silently stabilising against a different baseline. This deliberately requires provisioning the verified starter atlas on a persistent publisher; a clean hosted validator can still produce held-build diagnostics.

The validator writes the full report to its external cache and emits changed/missing component hash and size records, per-layer payload totals and graph mismatch diagnostics in the workflow log. Logs remain available under the workflow's existing retention; no new upload action or credentials are needed. Preserve the report on the trusted persistent runner. Hosted temporary directories are still discarded.

### Stable display identities

Named components may inherit an earlier ID only on a unique match of title,
kind and source membership. A shared multipart source also needs the same
part multiset and owner count. A default name hash cannot take over a
different component's ID. Guide-only references must retain their slug.

An unnamed nearest-town key is computed from the area itself. A pure
addition or deletion can leave that generated key in place only if it is
canonical and unique on both sides, retains an unambiguous source, and
no changed member moves between groups. Splits, merges, disjoint replacement
and changed titles get no such exception. This keeps remote rows stable
when a town gains one road. The index and every affected row are regenerated
from the current records.

For the background overview only, a verified predecessor's draw order can
be retained if the complete typed road and place multisets match, including
all duplicates. A changed record requires the current overview. No projection
of narrower historical access, description or geometry fields enters the data.

### Optional exact-object transfers

An optional signed `deltas` map is keyed by final compressed SHA-256. The
ordinary v1 file table remains complete. Every entry still has an immutable
whole-object URL, both hashes and both lengths. A recipe contains a
`wa-copy-v1` format marker, one same-component `base` with those four
integrity fields, and one gzip `patch` object with its own four fields and
a current-sequence immutable URL. The patch cannot reference other recipes.
The client accepts only a cached donor that agrees with the sealed active
manifest or an explicit verified seed. No donor is downloaded.

After gzip verification, the stream starts with ASCII `WAD1`. Each operation
is a pair of unsigned 32-bit big-endian integers giving donor offset and
nonzero byte count. Offset `0xffffffff` is followed by that many literal
bytes. Copies read only the original raw donor. The decoder consumes every
byte and permits at most 1,048,576 operations. The 128 MiB raw and compressed
object bounds, 8 MiB signed manifest limit and 800-asset shard limit still apply.
Reconstruction must reproduce the complete target, including native headers,
and its exact level-5 gzip with zero mtime. The final object goes through the
ordinary integrity, staging, reader health and recovery paths.

The generator uses content-defined chunks, coalesces adjacent copies, and
requires a net saving after recipe overhead. It uses verified cached objects
in `<cache>/starter/objects` or `<cache>/sequence-N/objects`. For an atlas
file it can also use the verified raw predecessor if exact recompression
matches the inventory. Missing donors receive no credit. Present corrupted
donors stop generation. Planning and assembly replay each offer against
its full target and compare the plan digest before packaging. Patch assets
are verified alongside the full objects in separate release shards.

The report keeps object-only totals for comparison with earlier runs.
`delta_projection` counts whole objects plus verified patches. Its recipe
table is already part of the complete manifest and is counted once.

For changed targets, `transfer` includes the complete signed channel and
manifest response bodies. The validator uses the assembler's actual URL layout,
canonical UTF-8 encoding and fixed Ed25519 signature length. It holds a plan
above 500,000,000 bytes before any optional patch savings. The 64 KiB channel,
8 MiB manifest, 128 MiB object, churn and consent limits still apply.

| Field | Included after metadata |
| --- | --- |
| `ordinary_bytes` | Whole required objects after verified tile reconstruction |
| `delta_bytes` | Same cache with eligible patches in place of whole objects |
| `fallback_bytes` | Required whole objects without patches or tile reconstruction |
| `empty_cache_bytes` | Every distinct ordinary object once |

These estimates assume no partially downloaded files and an uncached target
manifest. A null transfer means there is no changed target to publish.
The client meters actual response bodies, including interruptions. Network
headers, TLS framing, retries and cache damage depend on the connection and
client state. No estimate grants download consent or authorises publication.

## Time-dependent routing review

A departure time and graph timezones are required to evaluate timed turns.
This change requires separate routing migration approval before merge. Do not treat a green
build of an older writer as evidence for the new graph. Test the target
ARM64 reader separately with the same synthetic inputs. The repository
server is a compatibility fixture only.

- Use [Timezone Boundary Builder 2026f](https://github.com/evansiroky/timezone-boundary-builder/releases/tag/2026f)
  with oceans and 1970 groupings, as referenced by the pinned Valhalla source.
  Credit Timezone Boundary Builder and OpenStreetMap contributors under
  [ODbL 1.0](https://github.com/evansiroky/timezone-boundary-builder/blob/2026f/DATA_LICENSE).
  The immutable ZIP has 77,208,520 bytes and SHA-256
  `1e9829c867229c1cbc9ebd20a3d77211e63e54e20376583b056f642802dcc3d3`.
  Preserve this credit in the machine-readable database offer. The verified
  polygons are an input to graph node timezone assignment only. No synthetic
  roads or fabricated access tags are added to the real graph.
- Validate the archive before opening it. Check 304 unique timezone records,
  SpatiaLite integrity, five WA towns and Eucla. Use the same read-only source
  for both graph builds. Reject altered inputs or missing endpoint timezones.
- Apply both digest-pinned patches to the locked Valhalla 3.9.3 source. The
  second preserves time domains on restrictions with an actual via way.
  Build a separate tiny test graph with that writer and require the expected
  route shape and distance for all 18 cases. Each via-node and via-way matrix
  checks unrestricted, permanent and conditional turns on a weekday morning,
  weekday afternoon and weekend morning. There is no alternative writer.
- Review changes to every affected level and shortcut. Enabling timezone
  assignment can change most graph bodies. Keep all existing churn limits,
  transfer accounting, exact graph comparison and migration approvals.

### Proposed initial routing migration (requires owner approval before merge)

[Audit 52464346229](https://github.com/Gayb0iiiii/wa-maps-data/actions/runs/52464346229)
compared the exact 19ce7642 control inventory from run 52443553199 attempt 2
against c8a6cc2a. The new graph repeated exactly across 3,093 tiles.
2,621 bodies differed from control (25, 178 and 2,418 by level). All
827,635 nodes went from zero to an assigned timezone. Outside node timezone
bits the only permitted differences were header checksum and build ID.
This is distinct from 2,623 tile transfers relative to the original starter.

Only the exact unsigned starter including its tile body index and exact
target inventory in initial_graph.py qualify, with no path changes and the
recorded layer counts. Recompute the target in regions.build order including
all raw and compressed hashes and sizes, both when building and when checking
the manifest. For this pair alone apply the existing tile and statewide
percentages to the independently verified control count of 358 and the full
other layers (662 of 4,213 total). Retain actual change counts, both full
transfer budgets, approval and metering. A different target, a signed
predecessor or a later sequence receives no routing exception.
