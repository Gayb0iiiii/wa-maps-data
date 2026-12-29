# WA Maps updater for a separate Linux installation

The client only reads public HTTPS release assets. It has no publisher credentials, updater daemon, service installer, device discovery or commands from the feed. The **default is staging only**. Switching requires a trusted reader supervisor supplied by the integrating application. A compatible phone client can implement the same wire checks and activation transaction with native storage and reader APIs.

## Prepare a separate copy

Use a trusted, read-only package containing `client/`, `data-tools/regions.py`, `data-tools/restore.py`, `LICENSE`, `NOTICE` and the applicable notices. Keep the code, trusted key and managed cache outside all application and personal data directories. Use a private local Linux filesystem supporting durable atomic rename, symlinks, directory fsync and flock. Do not use a shared writable location.

Use Python 3.12 with SQLite FTS5 and RTree. From the package directory on a test machine, the following prepares the client and runs its synthetic tests. Install from a trusted package index or a reviewed wheelhouse for the target architecture.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r client/requirements.txt
.venv/bin/python -m unittest discover -s client -v
```

The tests generate ephemeral Ed25519 keys and use mock readers, synthetic objects and an in-memory HTTP origin. They exercise the wire protocol, object resume, skipped releases, SQLite assembly, disk checks and recovery. They do not prove device support, real CDN behaviour or navigation safety.

Obtain the publisher's **raw 32-byte Ed25519 public key** and confirm its fingerprint independently before provisioning a read-only file. Do not fetch this key from the channel. There is no production key in this package. Keep the first trusted channel and key across upgrades. A fresh installation without history cannot detect replay of an older valid release until a newer watermark has been recorded. Key rotation requires a separately authenticated package transition. Never clear the stored watermark to work around a failed update.

## Seed and check

The examples assume three locally selected environment variables. `CACHE` is a dedicated new directory, `PUBKEY` is the pinned public key file and `PACK` is a **read-only public map-only** source containing `pack/` and `web/atlas/`. An optional `FEED` is an existing trusted regional build with `inventory.json` and `objects/`. Do not point the managed cache at an existing installation. Choose one seed command, then check.

```sh
updater() {
    .venv/bin/python client/update.py --root "$CACHE" --public-key "$PUBKEY" "$@"
}
updater --seed-install "$PACK" --inventory baseline-inventory.json
# Alternative if the corresponding regional objects are available
updater --seed "$FEED"
# Allow a maximum of 10 MiB of metadata and payload response bodies this check
updater --metered-bytes 10485760
```

Seeding is local. The pack option accepts a matching plain inventory and regenerates the old objects in temporary storage using the original partition and gzip rules. A mismatched date, layout, gzip version or hash fails the seed. The alternative imports prebuilt objects after checking compressed and raw bytes. In either case every reused object is checked against the signed target before assembly. No private application files are part of the inventory. No seed is required when a prior compatible client cache is available.

Call on a suitable connectivity event. The client checks at most hourly after success. Failures back off from two minutes to six hours. Each resource gets one network attempt per invocation. `--force-check` bypasses the time delay only. A metered budget of zero forbids network requests. The budget counts response-body bytes read by this process per invocation, including incomplete objects, excluding TLS, redirects, protocol overhead and data buffered by lower layers. A metered host should also enforce a network cap where carrier billing matters.

JSON output reports observed metadata and payload bytes, the target digest, skipped components and exact remaining payload bytes when a plan is available. A fresh or large transfer stops before downloading any map objects when all are missing, more than 25% of compressed bytes are missing or the remainder exceeds 64 MiB. First check the local seed and investigate unexpected changes. Only after explicit approval for the stated reason and byte count may an operator supply `--force-check --approve MANIFEST_SHA256:BYTES` using the reported digest and remaining bytes. Never automate this approval. A change in the digest or remaining amount requires a new decision while the limit applies.

## Trust and local storage

- The fixed channel is `https://github.com/Gayb0iiiii/wa-maps-data/releases/latest/download/channel.json`. Both envelopes use standard base64 Ed25519 signatures over the UTF-8 encoded signed object, with sorted keys and no whitespace. See `protocol.py` for the exact canonical JSON form. Mobile implementations must reproduce the publisher's number rendering, Unicode and escaping rules. Duplicate keys are rejected. Check the complete manifest envelope against the signed length and SHA-256 before parsing it. Sequence numbers must increase or repeat an identical signed channel.
- The schema is `wa-regions-v1` with Valhalla 3.9.3. The complete manifest defines deletions. The client only accepts the regional, atlas and tile paths supported by this layout. Only immutable release URLs in the specified repository are valid source URLs. HTTPS redirects are limited to that release path and GitHub's designated asset hosts. The HTTP client supplies no credentials.
- Resume uses a locally recorded SHA-256 prefix receipt. It detects local changes. A prefix remains untrusted until the complete compressed and raw hashes match the signed metadata. A resume request requires 206 with the exact remaining range and size. A 200 response is closed unread. Objects are individual gzip files. No statewide archive or downloaded executable is used.
- The client preflights free disk for the missing bytes, three times the target raw size and a 64 MiB reserve. Assembly always starts in a fresh directory. The SQLite integrity check, feature index counts, Albany search and atlas coverage must pass before staging is sealed. Navigation and map-specific QA remain publisher and reader responsibilities. Readers use `current/pack`, `current/web/atlas` and the signed `current/manifest.json` together. Read attribution and source dates from that generation even when offline. Missing or expired closure information means unknown. The cache inventory is a build input and never indicates activation.
- A local lock serialises all operations. The active generation and older generations remain available across outages and failed attempts. This version deliberately retains old generations, manifests and compressed objects. Monitor free space and plan maintenance for long-running deployments. Host storage must protect the pin, sequence watermark and seals from modification. A privileged local attacker is outside this threat model.

## Reusing identical graph bytes

A signed Valhalla 3.9.3 `tiles/…gph` entry may include a `reuse_body` object. Only a previously sealed active generation or a successfully verified seed supplies donor data, and only at the same tile path. The client validates the prior tile, then compares the SHA-256 of its bytes after the first 272 with `body_sha256`. If they match, it concatenates the publisher's exact 272 bytes from `prefix_b64` with that unchanged remainder in memory. It requires the complete target raw length and SHA-256, then recompresses with gzip level 5 and mtime zero. Both the full compressed length and SHA-256 must match the signed object before it enters the cache.

Neither the old tile nor any graph field is modified. A missing hint, donor mismatch or different gzip implementation falls back to the regular signed object and the same transfer approval and budget checks. The JSON result reports successful reconstructions as `reconstructed_tiles`. These are included in files skipped on the network. The hints themselves count toward metadata bytes. A phone implementation may omit this optimisation and use the standard immutable objects.

## Reader interlock

No reader adapter is installed by this package. A trusted local supervisor on a protected Unix socket must own all map readers, navigation and recording admission, and must block ordinary startup while `transaction.json` exists. The adapter must confirm that it supports the configured graph engine version. Never simulate idle status on a live system.

Use `updater --offline` to check a cached signed generation without network access. Passing `--supervisor "$SOCKET"` additionally permits the following transaction. The client sends one compact JSON line per step on the same connection, each with `op` and `generation`. A generation is the manifest SHA-256 or null when returning to the unmanaged baseline. Each response is one JSON line under 4096 bytes, within 60 seconds.

1. On `hold`, atomically reject new activity, verify idle, stop readers and hold that lock. Only then return `{"held":true,"idle":true,"navigation":false,"recording":false}`. Otherwise decline without affecting the running pack. The client writes a durable recovery journal before replacing the single `current` symlink.
2. On `reload`, reopen **both** pack and atlas for the indicated generation in maintenance mode. Invalidate every SQLite handle, routing actor and cached map asset. On `health`, confirm the actual reader generation, SQLite search, known route and atlas load. For both commands return `{"ok":true,"generation":"<digest>"}` only when verified. For a null generation restore the original reader configuration and respond with JSON null for the generation.
3. A failed reload or health check restores the previous pointer and repeats reload and health there. If rollback cannot be confirmed, keep normal startup inhibited. Once the journal has been durably removed, `finish` authorises normal activity and expects `{"ok":true}`. Loss of that final acknowledgement requires checking the supervisor state before resuming.
4. On disconnect with a journal present, stay in maintenance mode. Before starting readers, run `updater --recover --supervisor "$SOCKET"` to recover the prior generation offline. The supervisor must accept a recovery hold and health-check the restored generation. If communication fails with no journal, reconcile the durable current pointer under the same idle lock before starting readers.

No command here changes the existing app, device settings, personal records or live services. Integration, target ARM64 testing and actual anonymous download checks remain separate steps.

Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI). See the accompanying LICENSE and NOTICE. Keep source attribution and licence information available with the maps.

## Optional delta downloads

Include `client/object_patch.py` with the updater. No additional client
package is needed. Older v1 clients can continue using the full file table.
The updater prefers verified cached data, then exact local tile reconstruction.
It considers an authenticated patch only when its remaining bytes cost less
than the remaining full transfer and the same component's donor is already
verified. See [the feed specification](../FEED.md) for wire details.

`delta_objects` counts selected recipes and `delta_bytes` counts their
remaining body bytes. `missing_objects` counts distinct targets still needing
a download. Verified patch prefixes resume independently of full objects.
The updater reserves space for the reconstructed objects as well as the
ordinary download, staging and recovery allowance.

A corrupt patch or incompatible recompression stops that attempt before
activation. A later check with `--full-objects` can replan without delta
downloads, under the same metered budget and large-transfer approval rules.
It never silently expands a failed patch request into a whole-object fetch.

## Optional initial installation before the first stable channel

Only for a new client with the independently provisioned verification key.
After an authorised publication, obtain the small signed initial.json file
from the verified wa-1-database release through a trusted provisioning path.
Check that the operator still authorises that first release and the device
clock is correct. This is a local input. Any external transfer of that ticket
is outside the updater's meter. Never take a public key from the download.

Use the normal --root and --public-key options with --initial /path/to/initial.json.
The first request reports the exact MANIFEST_SHA256:BYTES consent string
before fetching any ZIP. After explicit consent, repeat with --approve set to
that string, the same --initial file, the desired --metered-bytes budget and
--force-check if the previous refusal triggered backoff. The signed time window
is at most seven days. Tickets cannot replace an active or cached channel.
There is no automatic full download fallback. An interrupted ZIP is discarded
and the next attempt requires the full transfer budget again.

The client stages by default. Use the ordinary supervised activation and
recovery procedures. After staging, --offline with the configured supervisor
can activate the verified generation. Online checks may report no channel
until stable promotion. The later channel must match this exact first
manifest or advance to a valid higher sequence. Never erase trusted state
to reuse a ticket.

### Website status

Bundle web-channel.mjs in a separately trusted HTTPS application. Only
the public verification key is present. Call verifyChannel(bytes, floor)
with the exact canonical channel.json bytes and an independently provisioned
{sequence, digest} for a confirmed channel. The digest is the lowercase
SHA-256 of the complete signed envelope. Never bootstrap it from the same
untrusted response. Limit the transport to 65,536 bytes before buffering.
If cross-origin reads are unavailable, serve the exact bytes from a fixed
same-origin mirror. Do not accept arbitrary proxy targets.

Serialize verification and state updates across tabs. Persist the returned
sequence and digest atomically before showing the verified OSM date. Use
the higher trusted floor on restart and fail closed on conflicting digests.
Metadata alone cannot prove freshness, validate an installation, authorize
downloads or replace the device's separately pinned key. This helper makes
no network requests and never downloads or activates maps.

When a signed channel provides `sources.tracks`, the result also includes a frozen `atlas` descriptor with SHA-256, byte length and a stale-source flag. Westward has its own data-only companion reader. The regional installer continues to verify the individual atlas objects with all other maps.
