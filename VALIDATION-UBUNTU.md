# Isolated Ubuntu validation handoff (not dispatched)

## Scope

Local-only branch `validation/wa-ubuntu`, based on the corrective commit
`d9c10191bedad1b4780cb48f1164ed0379e54aa6`. The original engineering patch
and `fix/feed-reproducibility-churn-transfer` branch are unchanged. This
handoff adds a separate workflow, not a second scheduler or production publisher.

Remote inspection on 28 December 2026: public repository ID 1495134299,
default branch `main`, only remote branch `main`, one active workflow
`.github/workflows/feed.yml` (ID 452382324), no published releases,
no Actions artifacts, no public rulesets, and GitHub Pages disabled.
The existing workflow responds to pushes to main (excluding documentation-only
and history-only changes) and manual dispatch; its job additionally requires
main. It fetches the exact commit, installs locked wheels, runs offline and
statewide checks, and has no publication step. The existing Maps automation
runs daily at 03:00 Australia/Perth and requests validation on main.
Neither that automation nor the original workflow was changed.

External webhooks, installed-app event consumers and private repository
settings cannot be completely enumerated through public metadata. A push to
a public repository makes the branch visible and may notify existing event
consumers. No push or runner execution is authorised by this handoff.

## Trigger

The new `.github/workflows/validate-ubuntu.yml` reacts only to an explicit
future push to the exact branch `validation/wa-ubuntu` in this public
repository, not to tags, pull requests, main, schedules, or workflow-run
events. A first branch creation by push also triggers it. Every subsequent
push to this exact branch triggers it; no path filter is applied. No push
has been made. Manual dispatch of a workflow that exists only on a
non-default branch is not supported by GitHub, so there is deliberately no
workflow_dispatch trigger. The job checks repository name and numeric ID,
exact ref, push event, non-deletion and public visibility. Its concurrency
group is separate from the existing main job. A later authorised push
should be made while the scheduled job is idle to avoid unnecessary parallel
upstream work.

## Runner and input

- Standard GitHub-hosted Linux x86-64 `ubuntu-24.04`, timeout 65 minutes,
  Python 3.12, Valhalla 3.9.3 native executable supplied by pyvalhalla,
  all 22 packages from `requirements-linux-x86_64.lock` using exact wheel
  hashes and official PyPI, no source builds or system-wide installs.
- Existing Bash, Git, GitHub CLI and SQLite FTS5/RTree in the runner.
  The workflow records versions, lock/inventory hashes and free disk space,
  checks the native executable and installed dependency consistency.
- It invokes the unmodified corrected `data-tools/pipeline.py` which
  downloads and verifies upstream Geofabrik WA OSM (regional state,
  sidecars, provenance and sequence checks) and Geoscience Australia
  TOPO250K Roads layer 434, with the original licence, geometry and
  completeness checks. It uses a private temporary cache outside the repo.
- It first requires the repository to have no existing releases, and
  refuses a local publisher public-key file; pipeline's own predecessor
  check also remains. This is strictly a starter comparison, not a
  production-release comparison.
- The committed starter inventory and body hashes are intact. Complete
  verified raw starter atlas bytes are additionally needed for identity
  stabilization. Prior verification found 274 matching atlas files.
  The workflow reads (never uploads) one existing non-expired same-repo
  Actions artifact named:
  `wa-starter-atlas-f633e73b2691b4db1817053f57cf28cc4c77c95c2fc4bdab98b8b488a2752715`.
  The expected contents are only the 274 flat JSON files from the starter
  `web/atlas` directory (not the full map archive, trip data or user files).
  The name is derived from the exact inventory SHA-256. Artifact selection
  rejects incomplete listings, ambiguity and oversize artifacts; download
  is bounded in selection to a declared 64 MiB compressed artifact.
  Existing `verified_atlas` authenticates exact names, lengths and hashes
  before use. A missing artifact permits native diagnostic validation but
  cannot yield successful full starter validation. An invalid artifact
  stops the job. No such artifact exists at assessment time. Provisioning
  a cloud-accessible verified starter is a separate approval/blocker;
  artifacts in a public repo are downloadable by authenticated readers,
  and expire. Only redistributable public atlas data may be staged this way,
  never private material. Long-term cloud storage must be durable rather
  than relying on expiring artifacts.
- The workflow uses only GitHub's already-issued ephemeral job token for
  metadata and existing artifact read access (`contents: read`,
  `actions: read`). All other token permissions are absent/none. It
  uses neither signing keys nor a production token. No upload/release,
  deployment, cache-save, third-party workflow action, OIDC or repo write.

This reproduces the original hosted OS label and pinned package versions,
not an immutable Ubuntu image build; actual image, PyPI and upstream
availability still require a run. The current pipeline refreshes verified
latest sources, which may be newer than the sequence-263 candidate from
28 December. Exact historical replay also requires the original raw
sequence-263 PBF and GA snapshot, which were not retained locally. Do not
claim identical input across dates or bypass the current source checks.

## Coverage and holds

The entire publisher and client test discovery runs before the native build.
The corrected pipeline checks source checksums/replication, geometry, SQLite
and RTree, towns/coverage, road-access probes, statewide routes and cross-seam
routes, GPS/GPX/recorder recovery, deterministic regional objects, repeated
native builds, isolated Albany edit, atlas identities/churn, deletions,
object reuse, and estimated unique compressed payload (metadata separately).
The 25 MiB aggregate limit, 20% statewide churn, per-layer threshold,
deletion limit, exact native bytes, and prior-atlas verification remain
unchanged. Any pipeline hold fails the job; even a successful pipeline
without verified starter atlas data fails the final check. Diagnostics
remain in Actions logs and runner-local report.json; runner-local files
are temporary, no artifact upload added. The workflow does not sign,
promote or publish even on success.

## Cloud-only target architecture

Keep GitHub-hosted scheduled validation/build jobs and use separately
approved cloud storage outside Git for the verified starter, pinned
upstream snapshots, sequential diffs, GA cache and durable diagnostic
reports. New runners verify all generations and watermarks before using
cached inputs. Store the final immutable map objects and signed manifests
in approved cloud hosting (the existing GitHub Releases design is one
candidate), not the local PC or head unit. Keep a dedicated trusted cloud
signing/publishing boundary, separate from read-only validation, using
least-privilege repository-limited access and independently provisioned
Ed25519 public pin. A failed validation leaves the last-known-good signed
pointer active. The publisher verifies anonymous object delivery and
changes the signed channel pointer last. The head unit periodically checks
that pointer, downloads changed verified objects plus metadata, stages and
activates atomically when idle, and remains usable offline; no backend
credential or user trip data belongs in the public map feed.

Remaining steps: approve cloud baseline/inputs and durable storage within
cost constraints, authorise a branch push/run separately, investigate the
actual native differences/atlas churn/bytes from a real validation, only
then review the main merge, persistent source and release retention,
signing/public-pin and repository-limited publishing access, immutable
release configuration, anonymous availability and ARM64 client acceptance.
No new schedule is needed. The existing production holds, signing rules and
large-migration approval rules must be kept. No signing, publishing,
credential/access changes, deployment, push, install or run occurred here.

## Local verification

Parsed the workflow with installed YAML tooling using a loader that
preserves the `on` key; statically checked exact branch/event, job guards,
read-only permissions, separate concurrency, and absence of external
actions/continue-on-error. All five shell blocks passed `bash -n`. Eight
synthetic artifact selector cases passed (absent, expired, wrong name,
eligible, duplicate, oversized, invalid run ID, incomplete listing).
No workflow or network build was executed. Original engineering patch
SHA-256 remained
`c01185646fdbb5ef29c0ede645adbbabeeff0e25d4316568587afca8ac946408`.
