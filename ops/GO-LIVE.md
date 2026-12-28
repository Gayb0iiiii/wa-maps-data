# Hosted publication proposal (disabled)

This is an offline-tested candidate for Gayb0iiiii/wa-maps-data. It adds
no live trigger. The existing validation job remains read-only. No GitHub
artifact, runner cache, Actions log or public Git branch is a private journal.

## Decisions required before enabling

1. Approve the complete, permanent public offer in DATABASE.md, including the
   public WA search/address, road, routing and atlas data. Confirm joint
   database and individual content rights, notices and current source terms.
   Assign a continuity owner and backup budget. This is the new generation,
   not the separate historical donor pack. Its public URL is
   https://github.com/Gayb0iiiii/wa-maps-data/releases/download/wa-1-database/database.zip
   for sequence 1. This URL is reserved by convention and is not live.
2. Verify the repository ID, protect main and workflow modifications with
   reviewed changes, enable immutable releases, exclude all other writers
   and prevent main changes throughout a pending publication. No automatic
   escape exists if a pinned commit ceases to be main. The API has no atomic
   compare-and-swap on latest. Keep direct release management restricted.
3. Approve private durable storage or stop. This design requires one private,
   versioned, strongly consistent Amazon S3 bucket with public access blocked,
   encryption, create-only conditional writes enforced by policy, no delete
   or overwrite rights for jobs, version retention, recovery copies and an
   independent backup/recovery test. Do not enable billable usage without
   a separate budget decision. Use an appropriate retention lock. No private
   payloads go to public Actions artifacts. No new repo or VM is needed.
4. Prepare a dedicated Ed25519 seed with controlled offline backup and
   independent verification of the raw public key. Put its 64 hex public
   characters in publisher.pub.hex for validation. Provision the trusted
   raw 32 bytes separately on clients. Store the seed only as Base64
   WA_SIGN_SEED in wa-sign. Never supply it in chat or to the build or
   release job. Keep the offline key for recovery. Test recovery without
   rotating the pin. Put a repository-scoped token (Contents write,
   Administration read and metadata read) only in wa-release as
   WA_PUBLISH_TOKEN. Verify actual endpoint access including the push
   permission response, protected branch and immutable-releases checks.
   Do not grant an administrative write scope. Never echo secrets.
5. Review and move publisher.yml.example to .github/workflows/publisher.yml
   only after approval. Use protected main-only environments wa-build,
   wa-sign and wa-release. Gate their first use with independent review.
   Set WA_APPROVED_COMMIT to the reviewed full main SHA in each environment
   and WA_PIN_SHA256 to the independent SHA-256 of the raw public key.
   Restrict changes to these pins and to all workflows with environment
   access. Do not allow an untrusted workflow to request these roles.
   Review each new code commit before updating pins. Use repository variables
   WA_BUCKET, WA_OWNER (12 digits) and WA_REGION.
6. Configure GitHub OIDC trust for sts.amazonaws.com scoped to the exact
   repository and environment, with separate WA_ROLE_ARN values per
   environment. Require protected refs and reviewed workflow identity.
   Build can create builds/RUN_ID.zip and read the preceding receipt.
   Sign can read candidates and create sequence/N/pending.zip. Release
   can read pending and create sequence/N/receipt.json. Allow GetObject
   for the required HEAD operations. Deny public ACLs, listing and deletes.
   GitHub job permissions are contents read and id-token write. OIDC
   capability is job-wide, so build must have no signing or release rights.
   Validate the installed AWS CLI v2 supports s3api put-object --if-none-match,
   SHA-256 checksums, version IDs and web identity. No CLI is installed here.
   Ubuntu 24.04 x86-64 needs Bash, Git, OpenSSL, Python 3.12, the repository's
   locked wheels and the validator's native packages and pinned Valhalla source.
7. Rehearse with protected test infrastructure and synthetic data before any
   live approval. Test IAM denial, artifact visibility, GitHub API behaviour,
   initial bootstrap, second publication, timeout, lost acknowledgments,
   restoration from backup and a clean anonymous download/restore. Check
   live costs and limits before activation. Obtain explicit approval before
   any public writes, including the first database prerelease. Require
   another decision for unattended signing and publication.

## Operation and recovery

Use the existing Perth task only. After approval, replace its validation
dispatch and build-request commit fallback with a single protected workflow
dispatch on main for the next sequence. Do not commit date changes or history
during a pending transaction. Confirm task dispatch capability first. No cron,
push trigger or automatic workflow chaining is included. Keep the same
wa-regions-v1 concurrency group and exclusive operational lock until receipt.
Do not queue requests behind a pending transaction. A green skipped job is
not proof of publication. Confirm the receipt, latest and anonymous bytes.

- **prepare** with sequence 1 uses the verified starter. Next sequences need
  the preceding verified receipt and signed channel, and rehydrate donors
  from the exact public archive. No-change builds create no signed bundle.
  A hold stops the run. The build rechecks the transfer plan and delta replay.
  The signing job checks the independent digest from the successful build,
  object hashes, audit, exact graph evidence, pin, commit and sequence.
  It binds the audit digest and predecessor in the signed manifest.
- Store the signed bundle before any public write. Keep private pending
  bundles and receipts as long as needed for recovery. Expire unsigned
  candidates only after confirming a durable signed copy or reconciliation.
  A pending key is unique per sequence. Never overwrite it or rebuild a
  partially published sequence. If storage returns an uncertain result,
  independently verify versions, hashes and signatures first.
- **resume** with the same sequence and approved commit reads the private
  checkpoint, verifies existing drafts and immutable uploads, and fills
  only missing assets. Job 0 publishes and anonymously checks the exact
  offer before its shard. Remaining jobs run serially. Finish rechecks all
  shards, refuses missing/incomplete shards, verifies the manifest and
  rechecks the predecessor before publishing the stable pointer last.
  A failed upload may have succeeded. A digest conflict, damaged draft,
  mismatched tag, token expiry, changed main or changed predecessor requires
  inspection. Never force, retag, delete, or automatically retry an uncertain
  write. Existing matching assets incur reads only.
- **confirm** after an uncertain stable write requires the exact live
  sequence, immutable releases, commit, all assets and anonymous latest.
  It cannot write to GitHub. It attempts to create the private success
  receipt. If that receipt already exists, compare it independently instead
  of overwriting it. No rollback by decrement. Restore known-good data
  through a higher reviewed signed sequence.
- Preserve the exact public offer indefinitely, including for interrupted
  and superseded releases. Back up signed bundles, the exact ZIP bytes,
  release metadata, code, source audit and notices independently. The ZIP
  can be reconstructed from the checkpoint and pinned commit. Verify its
  digest against the upload receipt. Monitor historical URLs, perform
  periodic unauthenticated restores and maintain a continuity plan for
  loss of the host. Immutability alone does not guarantee retention.
  Backup administration and monitoring remain operator responsibilities.

## Limits and budget

Every job has a 330-minute timeout under the previously documented 360-minute
hosted cap. Each shard has at most 800 uploads and two release writes, about
120 minutes at nine seconds per write before network delays. Six full-object
jobs cover 4,213 objects. One more handles 186 example patches. Including
the database archive, manifest, channel and ten draft/release pairs, that
example takes 4,422 writes, about 11.1 hours of pacing, plus builds and reads.
Actual counts depend on the new build. Finish still verifies all new assets
anonymously. Slow service can exceed the timeout, particularly at finish.
No successful time or rate-limit guarantee comes from a mock. A repeated
verification timeout needs explicit engineering review, never bypass checks.

Checkpoint cap 768 MiB. Complete offer cap 512 MiB. Existing 128 MiB regional
object, 8 MiB manifest, 500 MB aggregate and all client limits remain.
An example ~180 MB checkpoint retained daily adds ~66 GB/year privately,
before backups and temporary candidates. Nine checkpoint reads per initial
example (candidate, seven stages and finish) are roughly 1.6 GB outbound.
Public releases also grow by one complete database plus new objects per
generation. Budget versioned storage, requests, restore/backup, egress and
runner usage. Standard public Ubuntu runners are the intended free tier.
No live quota, account, dollar price or free entitlement was verified offline.
Do not enable paid overflow or assume storage is free.
