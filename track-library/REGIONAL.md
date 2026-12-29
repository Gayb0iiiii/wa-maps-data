# Regional 4WD atlas

Every run of `data-tools/pipeline.py` builds the track library in temporary storage and passes it to `catalogue.py --library`. The normal validation, review and signing process still applies. The separate SQLite survey remains reproducible using [BUILD.md](BUILD.md).

## Inputs

- Use the same Geofabrik WA PBF and TOPO250K Track snapshot as the map. Preserve original way and object IDs, parts and the existing quarantine.
- Refresh National Roads, additional historical TOPO250K roads, Main Roads WA road network and unsealed state pavement in the existing external cache under `track-sources/`. A good snapshot can be reused for 24 hours. Recheck revision clocks, minimum counts, source IDs and content hashes. If a service fails and verified data exists, keep the prior layer, mark it stale and retry next run. A cold failure stops the build. A hosted runner without a cache needs all four services online.
- The 32 reviewed Overture candidates and two Wikidata alias records are pinned. Refresh them by reviewing the new data, licence, counts and digests in the seed files, `snapshot.json`, credits and independent signer checks. The extra historical TOPO250K layer is checked online but has no revision clock. Changed bytes require review. See [sources](SOURCES.md).
- Feed builds need the locked Python dependencies, scratch space outside the repository and the same native writer as the rest of the map. Allow room for the PBF, graph builds, refreshed inputs and temporary SQLite database. The working database, raw downloads, trip logs and private user data are never uploaded.

## From lines to search

Original sections are enriched by provider, ID and part. The primary, historical and review layers are included with overlapping explicit 4WD observations retained as separate references. Ordinary overlapping alternatives are omitted. Same-name additions can group at shared endpoints within one source. An alias never merges geometry. Cautions from ways, relations and gates survive the conversion. The driving graph only uses the map PBF.

The `atlas/index.json` extension uses `collectionVersion` 1. Each optional `mapped` object records an anchor as latitude and longitude, a source and original ID, and one of `4wd`, `track`, `possible` or `route`. Unconfirmed matches and route memberships keep explicit labels. A simple town bucket never becomes a named destination. `osmGroups` maps named OSM way IDs to their current groups so that reviewed sections can survive regrouping. The curated recreational directory remains independently maintained. The atlas includes additional layers for raw browsing. Counts are search groups or source sections, never verified drives.

## Publication and first migration

The regular manifest and channel bind the companion as `sources.tracks.archive` with `size` and `sha256`. The source summary records individual revisions, counts, editions, digests and stale state. The signer regenerates the ZIP from verified raw objects. The publisher puts it on the immutable `wa-N-database` prerelease and verifies it before exposing the channel. The flat ZIP has the same JSON content as the regional atlas. Its caps are 48,000,000 compressed bytes and 112,000,000 expanded bytes. Older channels without a companion remain readable.

The first migration requires explicit review through the existing [feed gates](../FEED.md). A development build with Geofabrik sequence 265 and the December survey changed 271 atlas paths, added one cell and removed no files. The atlas-only plan against the original starter reported `atlas churn`. It does not qualify for the older 201-file exception. Recompute and review the current inventory with the rest of the map before approval. The normal publisher cannot release a held generation.

The development build produced 263,362 source sections in 28,065 groups, with 8,943 mapped anchors. Of those, 1,746 are suggestions, 14 are route labels, 1,113 have an explicit 4WD indication and 6,070 are other named track groups. Westward filters cautions and suggestions from unprompted results and suppresses already-reviewed duplicates.

| Development check | Value |
| --- | --- |
| Atlas inventory digest | `d96874ecf4b820ee66cf2b579ee71b9014fe8563b93e2286d9bfa739e3d295d9` |
| Flat ZIP SHA-256 | `018f7e5e2839a791c0473bc04426df4186b9b3abe253e37f417b77e8136d6cae` |
| Flat ZIP size | 29,680,691 bytes |
| Atlas-only regional payload | 29,765,280 bytes |
| Same-input rebuild against the new atlas | 0 changed files |

To verify a candidate, run the [normal validator](../README.md) with authenticated prior atlas bytes. Review the printed collection summary and source audit, compare the prior and restored directories with `python data-tools/tracks.py OLD NEW`, and inspect changed cells and approval reasons. In Westward search for Break Road near Denmark, Possible · Rocky Road and Kennedy Range Loop offline. Never infer passability, public access or current closures from these references.
