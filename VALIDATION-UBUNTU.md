# Isolated Ubuntu validation handoff (not dispatched)

## Scope

The local amendment on `review/pinned-starter` extends the original
`validation/wa-ubuntu` proposal at `d8446d39eeda0ed5fb506505ea4e74422dcc9491`.
The sole proposed validator ref on GitHub remains `validation/wa-ubuntu`.
This proposal does not authorise a push, a run or publication.
The existing feed scheduler and production process remain unchanged.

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
- The validator checks the committed inventory SHA-256
  `f633e73b2691b4db1817053f57cf28cc4c77c95c2fc4bdab98b8b488a2752715`.
  It requires a fresh runner cache. Only the GitHub release metadata check
  and pipeline metadata step receive the ephemeral job token. Permissions
  are limited to `contents: read`. No artifact access, OIDC or write grant.

## Proposed public starter commit

The separate local staging bundle adds only `validation-starter/` on
`validation/starter-atlas-20261213`, based on main at
`187da2da994ba37f6805f550857992621591ca3f`. Its proposed commit is
`d24811af2c21a1eab58ffdcd09553c23a51e6fc7`. It has no workflow changes.
A push there would make the atlas, matching original generator sources
and notices public worldwide. There is no automatic expiry. Copies can
survive branch deletion. This requires explicit approval for redistribution
and a one-time exception to keeping payloads out of Git. Keep this branch
out of main and out of the validator branch's ancestry.

The intended anonymous GET is fixed to the following URL.

    https://raw.githubusercontent.com/Gayb0iiiii/wa-maps-data/d24811af2c21a1eab58ffdcd09553c23a51e6fc7/validation-starter/starter-atlas.zip

This local commit has not been staged remotely. If a different transport
recreates a commit, compare its exact parent, tree, archive and notices,
review the new full commit ID and retest the pin before any validator push.
Never substitute a movable branch, user URL, release or arbitrary artifact.
Confirm anonymous availability of the exact content first.

The helper rejects redirects and non-200 responses. It bounds the body
read to one byte beyond 7,865,312 bytes and verifies the exact length and
SHA-256 `b2f1abf084904b09f04f95c44f09109369749c0adfe0543d91fed60467152964`
before opening the ZIP. It requires 274 unique, flat, regular JSON members
totalling 17,995,923 raw bytes. It rejects links, unexpected names, member
type or size changes, raw or regional gzip mismatches, and failed CRCs.
Only a completely verified directory is renamed into
`$RUNNER_TEMP/wa-cache/starter/atlas/`. No source from the data branch
is executed. A missing or invalid starter now stops the job before the
statewide build. The final presence check and the pipeline's independent
predecessor checks remain in force.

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

The standard publisher test discovery includes `test_starter_archive.py`.
Those tests exercise packaged fixtures without fetching data. The separate
offline review uses the real archive from the staging bundle as a simulated
HTTPS response. Hosted runner behaviour, public availability, upstream
refreshes and statewide outcomes still require an authorised validation run.
