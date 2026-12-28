# WA signing integration — inactive

For cloud signing use [CUSTODY.md](CUSTODY.md). The seed-pipe path below is for isolated offline fixtures only. Do not transfer private keys to Actions.

No signing key belongs in public Actions. No environment string proves approval.
The independent approval key signs only the fixed wa-seal-v1 record. The long-lived
map key signs only in the isolated verifier. Do not reuse the two keys or the
storage Worker. No credentials, live authority, runner or scheduler are provisioned.

## Rehearse before setup

1. After approval only, stage signer-rehearsal.yml.example as
   .github/workflows/wa-signing-test.yml on validation/wa-signing-free.
   Push triggers one public Ubuntu job on that branch. No actions, installs,
   secrets, OIDC, artifact upload or publishing. Expect public code, commands,
   test names, errors and timings. No production data. Requires installed Node
   with Web Crypto Ed25519, Git, system Python 3.12 with requests and cryptography
   supporting raw Ed25519 serialization, and libseccomp.so.2 on x86-64 Linux.
2. Separately test a private Linux runner with a reviewed immutable image,
   /usr/bin/docker and a non-root service account. Check account quota and
   disable overage before use. A private GitHub runner is only a candidate.
   Never put a map key in GitHub Actions secrets or rely on private GitHub Free
   environment protection. The public rehearsal does not exercise Docker.
3. Test the authority on Free with a disposable key, a separate empty D1 database,
   synthetic approvals and actual GitHub assertions. Measure CPU, fail-closed
   replay, loss after insert, readback, expiry, wrong branch/run and quota.
   No approval can reach storage or publish directly.

## Deployment prerequisites, in order

1. Retain the gates and private storage setup in GO-LIVE.md. Establish a
   separately controlled secret manager and private supervisor with an authenticated
   job identity. Have that manager create the production Ed25519 key only after
   authorization. Keep it out of Git, public runners, arguments, logs and files.
   Commit the public hex pin, independently distribute the pin to clients, and
   record SHA-256 of its raw 32 bytes. Separately pin the approval authority's
   raw public key in private policy. Pin and verify the exact public commit.
2. Deploy signing-approval.mjs with rehearsal-issuer.mjs as a module to its own
   Worker, with fetch_redirect_error, request logging off, no R2/GitHub token,
   CLAIMS bound to a private D1 initialized with signing-approval.sql, ORIGIN
   set to its exact HTTPS workers.dev origin. APPROVAL_PKCS8 is a distinct
   encrypted secret (base64 Ed25519 PKCS8 DER). No map key in this service.
3. Protect wa-approve (main only, independent reviewer, no self-review or bypass).
   After prepare and independent baseline retrieval, verify current protected
   main, native QA, candidate, source rights, costs and prior confirmed sequence.
   Create a canonical JSON record with exactly these fields in lexical order,
   no whitespace, hashes lowercase hex. baseline and candidate are SHA-256 of
   baseline.json and candidate.zip. commit is the full SHA, expires is integer
   UTC epoch seconds within 24 hours, initial_until is null after sequence 1
   and otherwise more than 180 seconds after expires and within seven days
   of now. pin is the raw map public key hash, purpose is wa-seal-v1 and
   sequence is a positive integer. Use ample time for initial distribution.
4. Set protected Worker variables APPROVED_RECORD, APPROVED_SHA and
   APPROVED_SEQUENCE (decimal string). Set wa-approve variables
   WA_APPROVED_COMMIT, WA_APPROVAL_ISSUER, WA_RECORD_SHA256 (canonical record
   digest) and WA_APPROVED_SEQUENCE. Dispatch authorize with that sequence
   in the reviewed wa-publisher.yml. While waiting for independent review,
   bind APPROVED_RUN to the exact GitHub run ID and attempt joined with a
   hyphen. Approve after checking both. Read approvals.envelope through the
   private read-only control plane. The public job only receives success.
   On timeout check D1 first. A duplicate or conflicting grant is refused.
   Reuse the identical stored grant only while valid. Expired or lost grants
   require operator reconciliation. Never reset the ledger to force a retry.
5. The private controller must independently check current sequence, predecessor,
   authenticated dispatch and policy, lock one sequence and mount disjoint,
   immutable inputs. Use a trusted fresh checkout with .git and no extra files,
   trust/policy.json containing authority (public hex), commit, pin and sequence,
   and input/{approval.json,baseline.json,candidate.zip,donors/}. Use a new
   empty output directory. Build a reviewed image with /usr/bin/python3,
   Git, libseccomp2, and the relevant hash-locked Python dependencies from
   requirements-linux-x86_64.lock. Use the same Python 3.12 runtime as publisher.
   No credentials, additional environment variables or online installs inside.
6. Invoke seal_session.seal(image_id,checkout,trust,inputs,out,read_seed) from
   that trusted supervisor. Use a locally verified sha256 image ID. The callback
   supplies exactly 32 bytes from the manager after READY only. It must enforce
   job authorization and a short timeout. No hosted secret-manager adapter
   is configured yet. Docker network none, read-only mounts, dropped capabilities
   and the process socket filter are complementary. Bound resources and destroy
   the whole ephemeral runner on cancellation. Reject all output after failure.
7. Independently inspect pending.zip against the trusted pin, recompute and
   durably record recovery.json outside R2 before either PUT. Continue the
   pending readback, resume and confirm steps in GO-LIVE.md. No automatic
   production release. The approval ledger is not the recovery ledger.

Local checks exercise a subprocess with seccomp, synthetic identities, temporary
keys, SQLite and mocked D1. They do not demonstrate real OIDC approval, private
host isolation, secret provisioning, Docker, service quotas or unattended release.

## Private handoff and first download

Use docker-rehearsal.yml.example for synthetic data only, on a separate
validation/wa-signing-docker branch of wa-maps-data. No additional repository
is required to test Docker. Never place real keys or private inputs on this
public runner. Public logs show commands, timings, status and any failures.
No repository secrets, image pulls, external actions, publishing or
production data. The test
uses a throwaway image built from preinstalled Ubuntu components; do not
promote this image. Keep production code, image and authority pins independent.

Load handoff.sql in a private, durable ledger independent of R2. Ledger.query
must return committed rows in order, never stale reads. Use separate
permissions for recording recovery, verifying storage and claiming dispatch.
No recovery row can be replaced. The operator supplies an authenticated
approval digest independently, never computed by the job requesting release.
Keep the 03:00 Perth Maps task as sole scheduler. It currently requests
validation only. Do not enable automatic release or bypass human approval.

1. In an authenticated, isolated supervisor call private_handoff.seal with a
   non-inheritable pipe FD from a trusted key manager. No GitHub job, API key,
   storage token, public worker or clipboard handles the map seed. The private
   control service and manager still need provisioning and testing.
2. A separate worker invokes stage with a verified policy, approval and public
   key. It independently reconstructs the candidate and first offer. A
   conflicting ledger record stops before R2. Use an exact two-key create/read
   R2 grant, with both sequence paths locked. Recover interruptions using the
   same durable bytes. Open no grant until recovery metadata verifies.
3. dispatch_once accepts an externally approved recovery digest after both
   readbacks and a current protected main check. A durable claim precedes
   resume. A lost response requires inspecting the actual run. The controller
   needs a restricted dispatch adapter and the real protected grants wired
   before use. Do not give the scheduler direct access to the signer.
4. The first immutable database.zip and initial.json are staged before the
   regional shards. Verify the anonymous files and signed ticket against the
   independently installed pin before a consenting first installation.
   Announce incremental availability only after the final channel verifies.
