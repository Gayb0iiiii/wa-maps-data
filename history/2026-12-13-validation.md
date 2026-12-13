# WA feed validation · 13 December 2026

**Held. No release or signed channel.** [Build source](https://github.com/Gayb0iiiii/wa-maps-data/commit/2a4a9be224a6e39dd67a0c3e58150ec65f6f267b) · [Final workflow](https://github.com/Gayb0iiiii/wa-maps-data/actions/runs/49125352546) · [Recorded measurements](2026-12-13-validation.json) · [Source review and baseline tests](2026-12-13.md) · [Releases](https://github.com/Gayb0iiiii/wa-maps-data/releases)

The hosted validation job finished at 23:14 AWST. It compared the new data to the supplied regional inventory. No previous signed release existed. The first [workflow](https://github.com/Gayb0iiiii/wa-maps-data/actions/runs/49123660214) detected an oversized statewide delta. A [second run](https://github.com/Gayb0iiiii/wa-maps-data/actions/runs/49124493062) received HTTP 403 during GitHub repository lookup. The final workflow used the job's read-only token for the GitHub repository metadata API and reached all data checks. The map distribution protocol remains anonymous.

## Effective sources

| Source | Evidence | Treatment |
| --- | --- | --- |
| OpenStreetMap via Geofabrik | WA replication 249 through 13 December 2026 at 05:21:21 AWST, matching checksum and PBF header | Verified WA snapshot, no newer compatible change on repeat poll |
| Geoscience Australia TOPO250K Roads 434 | 44,931 original objects retrieved 13 December 2026. The selected export matched the earlier canonical digest. The 2016 attribution does not establish a survey date. | Historical reference only. One zero-length line, object 861, quarantined. |
| Main Roads WA WebEOC | Layer metadata read at revision 13 December 2026 22:55:19 AWST. Three public caution records returned. The textual UpdateDate field read 13/12/2026 22:06:27 without an explicit zone or expiry. | No verified expiry or road status. Excluded. |
| DBCA and guides | No verified current DBCA alert licence or timestamp. Trails WA used for factual name references and links. | No guide geometry or access inference. |

## Observations

The validation run passed 37 publisher and data tests and 14 client tests. It verified 272 regional atlas files plus SQLite, RTree, five search locations, two access probes, the route seam at 118 E, GPX and synthetic recorder recovery. All four routes from Albany passed. The isolated synthetic edit affected only features/35-117.jsonl and measured 617,856 compressed bytes in the final build. Earlier tests on the original baseline used a different object size.

| Target | Final hosted build |
| --- | ---: |
| Complete candidate | 4,213 files, 170,606,392 compressed bytes |
| Identical compressed objects | 886 |
| Further native tiles with equal bodies | 3,066 |
| Total potentially skipped | 3,952 |
| Remaining objects | 261 |
| Projected payload using compatible locally verified state | 102,515,789 bytes |
| Actual released payload | 0 bytes |

No production metadata byte count exists. The projection assumes the cache contains the baseline and local recompression produces exact signed bytes. It excludes metadata. The final hosted run did not send a payload to a client. Local simulated transfer measurements are recorded separately.

There were 45 affected display components, 189 atlas files including shared metadata and 27 native tiles with different bodies from baseline. [Local regional paths](2026-12-13-areas.json) identify the display and atlas keys from two isolated builds. Search, overview and land components were unchanged. [Track comparisons](2026-12-13-tracks.json) found no added or removed nonzero line shapes. The alias result changed by 14 additions and one removal after separating ambiguous names. A metadata change is not evidence of a new road.

Two independent hosted builds disagreed in the following native bodies.

- tiles/0/001/333.gph
- tiles/0/001/423.gph
- tiles/2/000/335/263.gph

The difference propagated to the Valhalla build ID, so none of the complete routing tile files was byte-identical across those two runs. Local repeat tests also varied. Alternative allocator settings reduced variation in local trials but did not eliminate it. The exact source of the byte differences remains unresolved. No headers were patched. The release checks rejected the repeat failure, extensive atlas changes and the projected payload above 25 MiB. Do not approve a migration to work around failed reproducibility.

## Before publication

Resolve native build repeatability and review the one-time display and alias data changes. Configure a trusted publisher, its Ed25519 public pin and repository-limited upload access outside chat. Verify GitHub immutable releases are enabled. The anonymous setting query required authentication. The hosted validator uses a clean temporary workspace with no durable base cache. The separate private runner provides persistent caching and staged signing. No live signing, anonymous release round trip, ARM64 integration, actual reader handoff or device installation was tested.
