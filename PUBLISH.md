# Publishing to GitHub Releases

This is a staged backend for an **authorised external runner**. No production publication has been verified. The offline tests use an in-memory GitHub stand-in. Keep credentials out of Actions validation jobs, untrusted checkouts and clients.

See the [disabled hosted proposal](ops/GO-LIVE.md) for private checkpoints, protected jobs and recovery. The external runner below remains separate. Use only one publisher.

## Access and deployment

- Use only `Gayb0iiiii/wa-maps-data`. The backend refuses an inaccessible, archived, private or non-writable target. It cannot create a repo, modify repository settings or change visibility. If the repository is private, keep it private and obtain approval for a separate anonymous static host before adapting this backend.
- The owner must enable immutable releases. Provision a repository-specific fine-grained publishing credential with Contents write, Administration read for the [immutability check](https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository), and normal metadata access. Inject `WA_PUBLISH_TOKEN` from the trusted runner's secret store only for the publishing process. Never paste it into chat, source files, arguments or logs. A token with a short lifetime may expire during initial seeding. Reissue securely and resume from the same bundle.
- Run only reviewed code from the exact protected default-branch commit represented in the signed manifest. Keep one exclusive publisher lock across preparation, signing, publication, anonymous verification and local success recording. Maintain a single writer across all runners. The Releases API has no compare-and-swap operation for the latest pointer. The backend rechecks the predecessor just before final publication. Prevent concurrent manual releases and other writers.
- Preserve the signed bundle, approved commit and predecessor digest on private durable runner storage until verification succeeds. Keep all map objects outside the repository. Keep the Ed25519 private key in a protected signing context. Distribute its pinned public key separately through a trusted path. No downloaded file is an executable input.

## Promotion order

The runner calls `publish` in `data-tools/publish.py` only after the candidate passes all checks. Pass the bundle directory, SHA-256 of the **entire previous channel.json file** (or `None` for sequence 1), the full 40-character commit SHA, and the trusted 32-byte Ed25519 public key. The backend verifies both signed envelopes against this independently pinned key and rechecks any predecessor signatures. The release tags are bound to that commit. The bundle contains only the public metadata envelopes and content-addressed objects selected for upload. Staging directories must be private to the trusted runner.

1. Compare the REST latest tag and anonymous channel with the verified prior state. Check the previous full signed-manifest hash. Reject an unchanged file map. Retain previously verified immutable URLs and check the old shard releases still exist. Recheck reintroduced objects over anonymous HTTPS. Avoid fetching the entire state each day.
2. Publish and anonymously verify the complete [database offer](DATABASE.md) at wa-N-database first. Preserve it even after an interruption. Upload new `objects/<sha256>.gz` individually to `wa-N-S` drafts, with release sequence N and shard number S. Maximum 800 assets per shard. Check upload receipts and enumerate every draft asset to verify size and digest. Publish each shard as an immutable prerelease, excluded from latest, and compare the bytes of every new asset with its expected digest using clean unauthenticated sessions.
3. Publish `manifest.json` at `wa-N` as an immutable prerelease. Verify the anonymous file before advancing the pointer.
4. Publish `channel.json` last, using the stable release `wa-N-channel`. Check the immutable tag, repository latest tag and [anonymous latest pointer](https://github.com/Gayb0iiiii/wa-maps-data/releases/latest/download/channel.json) before recording success. Retain all previously referenced releases. API and asset writes never follow redirects. Anonymous downloads allow only HTTPS on the dedicated repository release paths and recognised GitHub asset hosts.

## Time, failures and recovery

For a historical estimate excluding the additional database offer and optional patches, at the supplied baseline size of 4,213 distinct objects, one initial upload per object plus two metadata assets and 16 draft or publication operations totals 4,231 writes. At nine seconds between writes the minimum pacing time is about **10 hours 35 minutes**, plus verification and network delays. The delay targets at most 400 writes per hour and provides room under [GitHub's documented secondary limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api#about-secondary-rate-limits). Limits can be lower. Use a free authorised runner with adequate time and storage. Do not enable a second scheduler or paid overflow.

Reads make up to three attempts for transient errors. A write timeout, authentication failure or rate limit halts the run. Inspect the remote state first. An interrupted upload can already have succeeded. Resume with the identical bundle, predecessor and commit after resolving the issue. The backend reuses matching drafts and immutable prereleases and refuses conflicting assets. An abandoned or conflicting draft needs review. Nothing is automatically deleted, overwritten, retagged or republished.

If the final write may have succeeded, check the REST latest tag, anonymous channel hash, signature, manifest and objects before deciding to resume. A post-publication verification failure leaves promotion status uncertain. Never assume the previous pointer is still current, never decrement sequence numbers, and never discard the previous known-good generation. Restore a previous data generation through a higher signed sequence after investigation if necessary.

Run the offline publication tests from the repository root with `python3 -m unittest discover -s data-tools -p test_publish.py -v`.

## Private runner entry point

Configure a clean reviewed checkout on the trusted server and one private 0700 cache outside it. Install the pinned build dependencies as in README.md. A public verification key can be supplied as a pinned raw 32-byte file. For the read-only CI validator alone, a reviewed public key may also be committed as publisher.pub.hex. Do not use the latter as a device's initial source of trust.

Prepare with the signing credential mounted only during the trusted preparation job. The key file must be a 32-byte Ed25519 seed owned by the runner and readable only by that owner. Never use the signing key in the untrusted validation job. No upload credential is present during preparation.

    python3 data-tools/runner.py prepare --cache "$CACHE" --public-key "$PUBLIC_KEY_FILE" --key-file "$SIGNING_KEY_FILE"

The process builds in a new folder, validates the restored data, rejects any hold, signs only eligible changed targets and leaves a durable pending bundle in the runner cache. Once the separate publishing phase is authorised, unmount the signing key, inject the limited WA_PUBLISH_TOKEN, use the same protected checkout and cache, and run the following command.

    python3 data-tools/runner.py publish --cache "$CACHE" --public-key "$PUBLIC_KEY_FILE"

No shell process should receive the secret as a command line argument. Do not trigger a second scheduler. Save the source audit from a successful sequence in Git after reviewing it for public-only data. Already published, interrupted or conflicting remote states require reconciliation as described above. Stop if the exact pending commit cannot be verified.

## Westward companion

For generations with `sources.tracks.archive`, publish and independently verify `atlas.zip` on the same immutable `wa-N-database` prerelease before making the channel current. The existing publisher does this as part of normal assembly and verification. Both signing paths recompute the archive from the complete regional inventory. Keep the reviewed `track-library/snapshot.json` with the checkout used by the signer. This adds no authority to install routing data or executable code. See [the first migration and later refreshes](track-library/REGIONAL.md).
