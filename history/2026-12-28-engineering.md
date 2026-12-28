# Feed engineering follow-up — 28 December 2026

Scope: local branch `fix/feed-reproducibility-churn-transfer`, base commit
`187da2da994ba37f6805f550857992621591ca3f`, complete Git tree
`a97beb7718fb19ac17f82f82351799ee2694f5f9`. No remote writes, releases,
deployment, credential or access changes. The exact Git objects were recovered
through the authorised GitHub read connector after direct Git TLS verification
failed; shallow commit and tree IDs were independently reproduced locally.

## Verified evidence

- [28 December validation](https://github.com/Gayb0iiiii/wa-maps-data/actions/runs/52157001399)
  job 161280880393 finished with exit 1 after 37 + 14 offline tests passed.
  Verified OSM sequence 263, SHA-256
  `54f4a13cd57c545215a302fd33704e094864405ae3758c8225a41793b4d85d65`;
  GA digest `eba057a54ee7161204426c02980dd7ac4f3c22bedcc8451983cfad83d9ff57a3`.
  4,213 components, 170,872,030 compressed bytes; 635 projected download
  objects, 130,302,992 projected payload bytes; 189 atlas components and
  350 routing tiles requiring transfer (2,743 graph bodies potentially reusable).
  Three native bodies differed between independent builds:
  `0/001/333.gph`, `0/001/423.gph`, `2/000/335/263.gph`.
  Exact raw tiles: 0/3,093; equal bodies: 3,090/3,093.
  Holds: over 25 MiB, atlas churn, non-reproducible routing graph.
- Original local public map pack and saved WA-Maps-Atlas.zip: 3,093 graph raw
  hashes, 3,093 graph body hashes, 3,093 gzip hashes and 274 atlas raw/gzip
  hashes match the committed starter. Complete re-regionalisation matched
  all 4,213 inventory entries, 170,548,796 compressed bytes. Zero-change
  corrected planner: 0 bytes, 0 objects, 4,213 skipped, no holds.
- Prior 13 December recorded comparison found zero added/removed nonzero
  line shapes, 1,726 OSM description/flag-only changes, 4,363 to 5,428 groups.
  Original archive catalogue grouped by name, allowed inferred name
  substitution and had less restriction/provenance evidence. Current
  catalogue separates disconnected same names, adds provenance, quarantines
  collapsed geometry and retains restrictions. Original feature code also
  did not retain vehicle, seasonal, permit and additional conditional tags.
  Do not undo these safety-relevant corrections or declare the starter
  superseded just to satisfy a churn or transfer gate.

## Changes and limitations

- `graph_build.py`, `core.sh`, `pipeline.py`, `audit.py`: remove a
  confounder in repeat builds (old second run used a different cwd and
  absolute tile directory). Keep the same native input/config/clean cwd and
  exact-byte hold; report differing byte locations without editing headers.
  Native root cause not proven without the actual pinned builder.
- `atlas_identity.py`, `catalogue.py`, `pipeline.py`: retain existing
  display group IDs when one uniquely matching source membership/title is
  present in the verified predecessor; a newly inserted earlier component
  cannot steal that identity. No geometry or access rules changed. The
  verified starter atlas simulation retained four original row IDs and
  gave the unrelated synthetic group a distinct ID. Existing metadata
  migration still requires a real statewide comparison.
- `change_plan.py`, `manifest.py`: compare actual selected gzip digests
  and lengths, deduplicate compressed objects, reject impossible same-body
  size mismatch, show exact per-layer projected payload and fallback
  bytes. Original algorithm reproduced 0-byte incorrect estimates for
  different starter compressed bytes and impossible body sizes. All
  original transfer/churn/deletion thresholds retained. Accounting fix
  does not by itself compress a large candidate.
- `pipeline.py`: validate full starter body hash coverage, authenticate
  prior atlas files, persist per-component metadata and log evidence
  without new GitHub Actions dependencies. Missing prior atlas on a changed
  candidate is an additional hold. No generated map payloads in Git.

No installed Valhalla 3.9.3, Osmium, Polyline, Shapely, Flask or Requests in
the Python 3.12 runtime. No dependencies or tools downloaded or installed.
No statewide candidate generated on this branch; no claim that any live
hold cleared. A full run needs an already provisioned locked build
environment, pinned verified input, and starter atlas provided on its
persistent cache. Production Ed25519 pin, trusted persistent publisher and
publication configuration remain separate unverified blockers.

## Local test results

- 10 new dependency-free regression tests passed (3 transfer, 4 graph orchestration/diagnostics, 3 atlas identity).
- 14/14 existing update-client tests passed.
- Full publisher discovery attempted: 20 reported cases, 10 passed, 5 failed and 5 errored due to missing dependencies (same 5 failures and 5 errors before changes; original 37-test suite cannot fully load).
- Existing real starter isolated Albany edit test passed: only `features/35-117.jsonl` changed; 617,281 compressed bytes.
- Python compilation, shell syntax and Git whitespace checks passed.
