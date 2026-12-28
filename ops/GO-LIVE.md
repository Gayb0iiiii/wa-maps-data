# WA hosted publisher • local proposal only

The template in publisher.yml.example is inactive. Only the existing validator
runs on main. Keep the Perth schedule as the sole scheduler. Disable any
date-commit fallback before promotion. Never move main or allow parallel
manual releases during a pending transaction. Actions concurrency alone cannot
exclude manual releases or pin main. Preserve a single operational writer
through confirmed success. Never enable paid overflow.

## Secretless rehearsal first

Only after separate approval, prepare a disposable rehearsal branch whose
parent tree is exactly the reviewed local tree. Add only the separately
reviewed mock workflow. Pin the subject tree, run on public Ubuntu 24.04
with permissions {}, no environments, OIDC, artifacts, credentials, data
sources or publication. Use preinstalled Python 3.12, cryptography (raw
Ed25519 methods), requests, Git and Bash. The tests generate only temporary
synthetic signatures. Run the test_checkpoint, test_hosted, test_publish,
test_repair, test_graph_build, test_graph_diagnostics, test_atlas_identity,
test_change_plan, test_migration, test_starter_archive and test_object_delta
modules from data-tools, then the client suite. Stop on missing tools.

## Storage prerequisites and rehearsal

* Primary private R2 Standard bucket wa-maps-checkpoints. Keep both public
  access mechanisms off. Check account identity and default jurisdiction.
  The transport uses https://<account>.r2.cloudflarestorage.com, region auto,
  not an Oceania-specific URL. No S3 version IDs, SSE headers or AWS IAM.
* Recovery design chosen here requires a separate private R2 bucket under
  independent account control. This is a second failure domain for account
  loss, not provider-wide disaster recovery. Maintain an independent export
  of exact release bytes, pinned source, notices, audit, receipts, release
  links and recovery digests outside the primary account. Monitor historical
  downloads indefinitely. Do not enable production without a tested backup.
* Require retention locks on sequence/ in both accounts before use. Protect
  builds/ through signing. No expiration of unresolved transactions. No job
  gets delete, administrative or listing rights. Approve capacity and costs
  before activation. A rolling 30-day window at 180 MB/day takes about 5.4
  GB per copy before overhead. No automatic cleanup is implemented. Permanent
  locks can exhaust free storage. Reconcile retention and cost explicitly.
* Future protected storage-only rehearsal needs a dedicated synthetic prefix
  and temporary R2 credentials limited to HeadObject, GetObject and PutObject
  for exact test paths. Do not use the production sequence namespace. Verify
  installed AWS CLI v2 supports put-object --if-none-match '*' and returns
  ContentRange for get-object --range. Test a small and representative sized
  synthetic object, duplicate and conflicting writes, lost PUT response, full
  readback, failure of each copy, and restoration into a clean isolated
  namespace. Verify 409/412 conflicts never replace bytes. Confirm anonymous
  GET denied. This live harness and cloud permissions are not provisioned.
  The local tests intercept the CLI, not the real R2 endpoint.
* Keep transactions create-only. Candidate names are builds/<digest>.zip.
  Signed checkpoints and receipts are sequence/N/pending.zip and
  sequence/N/receipt.json. Recovery writes precede primary writes. An
  uncertain PUT never causes a blind write retry. Accept only exact full
  readback. Resume rereads the approved checkpoint from both stores. Prior
  receipts are checked against the independently authenticated live channel.
  A lost primary can be repopulated under separate operator approval with
  python3 ops/checkpoint.py restore pending (or receipt), a fresh private
  RUNNER_TEMP and independently recorded WA_EXPECTED, with only read access
  to backup and create/read on primary. Never restore over a conflict. Recheck
  signatures, both digests, approved main and predecessor before resuming.
  Missing backup blocks publication. Reconcile it independently first.

## Protected jobs and approvals

Protect reviewed main, environment configuration and every workflow that
can reach a protected environment. Enable immutable releases and verify the
repository identity. Require main-only environments and an independent
reviewer, prevent self-review and bypass. Approve the exact commit before
any job. In every environment set WA_APPROVED_COMMIT, WA_PIN_SHA256
(SHA-256 of the independently trusted raw 32-byte Ed25519 public key),
R2_ACCOUNT, RECOVERY_ACCOUNT and RECOVERY_BUCKET. Commit only the matching
publisher.pub.hex public pin. Trust the device pin through an independent
path. Keep an offline key backup. Never use any exposed credential.

The Ubuntu runner needs the existing validator wheels and native toolchain.
Only the build job compiles the tile writer. The storage steps need AWS CLI
v2 already on PATH. Supply R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and
R2_SESSION_TOKEN only at the storage steps. Use BACKUP_ prefixes for the
independent recovery account. Never put parent tokens in Actions. Short-lived
credentials must remain valid for each step. A trusted issuer or manual
rotation is still required. No automatic credential broker is included.
Actions permissions are contents read. There is no AWS OIDC role.

1. **prepare / wa-build** reads the prior receipt when needed, validates
   against the starter or verified successor, checks the complete plan and
   writes only a private unsigned candidate (create/read builds). No change
   creates no candidate. Review native QA, all holds, public exposure,
   database rights, watermarks and candidate digest independently.
2. **Private sealing service** runs outside public Actions. Do not attach a
   self-hosted runner to the public repository. Use an authenticated protected
   prepare dispatch, verifying the event, repository ID, protected main SHA
   and reviewer decision independently. Relay its verified context to an
   ephemeral private cloud worker. Environment strings alone prove nothing.
   A separate reader runs checkpoint.py get candidate with WA_EXPECTED set to
   the approved candidate hash and hosted.py baseline with metadata read.
   Independently authenticate the starter or current signed channel and
   retain SHA-256 of the exact canonical baseline.json as WA_APPROVED_BASELINE.
   Pass candidate.zip, baseline.json and donors/ read-only under RUNNER_TEMP.
   Use a pinned, clean checkout and an image with reviewed dependencies
   preinstalled. No installs, network, storage tokens or repository tokens
   in the signing sandbox. Reject changed inputs and unreviewed native QA.
   Run python3 data-tools/hosted.py sign with WA_APPROVED_CANDIDATE,
   the protected context, key pin and fixed WA_INITIAL_UNTIL for sequence 1.
   The secret manager supplies exactly 32 raw seed bytes over a private pipe
   on stdin and closes it. Never use the environment or a command argument.
   Only pending.zip and recovery.json leave the sandbox privately. The
   service, dispatch verifier, secret store and volume handoff are prerequisites.
   The CLI does not create isolation or authenticate its own environment.

   Before either PUT, store recovery.json in an independently controlled,
   durable append-only ledger indexed by commit and sequence. It pins both
   pending.zip and the future successful receipt, without claiming success.
   Require independent readback. A separate storage worker runs
   python3 ops/checkpoint.py put pending with WA_EXPECTED from approval
   and WA_RECORDED_PENDING from that ledger. Freeze on any mismatch.
   Never source both from the upload. The worker cannot itself prove ledger
   independence. Set WA_APPROVED_RECEIPT and WA_RECORDED_RECEIPT from the
   corresponding approval and ledger before resume or confirm. Supply the
   confirmed predecessor receipt digest as WA_PRIOR_RECEIPT at next prepare.
   Both copies must match it. No digest may come from an untrusted R2 read.

   Allow ample ticket lifetime for queueing and upload, up to seven days.
   Draft creation, restart and final publication require more than 180 seconds
   remaining. This margin covers normal API latency, not an outage. If a
   pending ticket expires before publication, hold for operator reconciliation.
   Never edit a locked checkpoint or regenerate signatures in place. Already
   immutable offers can still be verified and promotion completed after expiry.
3. **resume / wa-release** requires protected WA_APPROVED_PENDING and separate
   approval for permanent public distribution. Read pending from both stores,
   create/read the receipt in both. Only release steps get WA_PUBLISH_TOKEN
   (repository Contents write, Administration read, metadata read). The first
   job publishes the complete database and any initial ticket before shards.
   Remaining shards are serialized. Finish requires all immutable shards and
   verified anonymous bytes before manifest and stable channel, in that order.
   This operation makes public writes even when the stable channel fails.
4. **confirm / wa-confirm** uses a separate WA_CONFIRM_TOKEN (Contents read,
   Administration read, metadata read), WA_APPROVED_PENDING and the same
   private receipt rights. It verifies the exact live release after an
   ambiguous stable response. GitHub non-GET requests are forbidden. Record
   the matching receipt only after confirmed success. Never decrement a
   sequence. Restore known-good data via a higher reviewed signed sequence.

Manual dispatch only for prepare, resume and confirm. Private sealing is separate.
No live publisher is authorised. Rehearse a protected test transaction, key
recovery and second generation before considering unattended approvals.
Failures, stale heads, expired credentials, unexpected tags, draft conflicts,
hash failures and changed predecessors require inspection before resumption.
Never treat a skipped job as a verified release.

## Protected storage rehearsal and issuer contract

After separate approval use a dedicated wa-r2-rehearsal environment with a
reviewed workflow SHA, protected ref, required reviewer and no release or
signing secrets. Use a separate storage-only harness. Production layout()
never accepts test paths. Reserve rehearsal/<run-id>-<attempt>/ in each
account with exactly small.bin (1 KiB) and sample.bin (180,000,000 bytes)
and a primary restore.bin. Precompute deterministic synthetic bytes and
record both hashes offline. Test anonymous denial, conditional PUT, range
readback, conflict without overwrite, dropped response after commit,
failure between stores and recovery to restore.bin from the independent
copy. Compare the entire restored content to the offline pin. Log counts,
status classes and hashes only. No listing or deletion. Plan up to 541 MB
including restore. Approve a test-only 24-hour lock and cleanup after 48
hours, then verify absence independently. Never apply expiry to sequence/.

Use two separately administered credential issuers. Keep bucket-limited
parent secrets in their respective cloud secret stores. Each issuer should
validate a single-use short-lived GitHub OIDC assertion against GitHub keys,
issuer, dedicated audience, repository ID 1495134299, owner, environment,
approved workflow path and SHA, ref, event, run and attempt. Deny replay,
forks, pull requests and unexpected requests. Grant id-token write only to
the future protected caller. Derive the bucket and exact keys server-side.
Use local R2 temporary credential signing with explicit actions instead of
a broad read-write scope. Give 30 minutes per small rehearsal batch and
refresh only on a new authorised request. Limit to HeadObject/GetObject,
adding PutObject only for approved destinations. Never grant list/delete.
Mask all three temporary values before use. Do not log tokens or pass them
as job outputs. The existing template consumes step secrets and lacks this
broker. Require a new review before connecting it. Rehearse denial of
wrong ref, path, expired assertion, replay and access outside the prefix.

## Capacity

330 minutes per job against a 360-minute hosted ceiling. 800 uploads plus
two release writes take about 120 minutes of pacing before reads or delays.
4,213 objects plus 186 illustrative patches require seven shard jobs. Allow
roughly 11 hours pacing plus build, transfer, runner queues and verification.
Small anonymous verification reads have at most four concurrent workers per
shard. All must pass. Slow reads or throttling can still block finish.
Checkpoint cap 768 MiB, database ZIP cap 512 MiB, early installation cap
500,000,000 bytes. 128 MiB object and 8 MiB manifest limits remain. Test
actual timings, capacity and pricing before enabling.
