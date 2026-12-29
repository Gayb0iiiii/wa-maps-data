# Western Australia track library

An offline SQLite overlay for the HZJ105 project. The December 2026 build uses the existing WA atlas selection as a comparison. It adds open road and track records, names, route membership, spatial search and checks for overlapping lines. The [regional pipeline](REGIONAL.md) also builds a tiled edition from each map generation. The driving graph and private trip data remain separate.

**Use this for map display and discovery.** Public access, permits, gates, current conditions and closures remain unknown. A vehicle track can cross private or restricted land. An unsealed surface or 4WD classification does not imply legal access. Check [Main Roads Travel Map](https://www.mainroads.wa.gov.au/travelmap/), [DBCA Park Alerts](https://parkalerts.dbca.wa.gov.au/) and applicable landholder or permit requirements.

## What changed

Open **Compare.html** in the download for eight offline examples. Switch between Original atlas and Combined. Gold highlights the selected section, turquoise shows additional primary linework, including ordinary unsealed roads. The comparison keeps the old historical reference visible for orientation. It is a local sample. The statewide dataset is **WA-Tracks.sqlite**.

| Measure | Result |
|---|---:|
| Original selection on the same input snapshot, within the same bounds | 93,895 sections |
| Preferred display layer, including unsealed roads | 202,861 sections |
| Of those, mapped as a track or explicitly marked for 4WD | 154,657 |
| Of those, at least 100 m long and entirely over 100 m from the original atlas | 36,002 |
| Of those, explicitly marked 4WD | 3,432 |
| Distinct source names in original selection | 4,066 |
| Distinct source names across all records, including ordinary roads and history | 13,249 |
| Possible names on previously blank original sections | 677 |

A section is one line from one source. Several sections can belong to one road. Counts of names use SQLite NOCASE and exclude suggestions, aliases and generated labels. A shared label can occur in unrelated areas. The original comparison re-applies [the existing filter](https://github.com/Gayb0iiiii/wa-maps-data/blob/dc07b8639bcda34c8019fa886cd7b735106a9aee/data-tools/extract.py) plus TOPO250K class Track. It does not read a particular installed device. The extra distance test measures gaps in that collection. Some of these sections already appear in general road maps.

Three examples to check first

- **Break Road**, west of Denmark. The 3.33 km 4WD section `NR-rds6c8092690574-0` lies wholly outside the 100 m buffer around the old collection.
- **Rocky Road**, north of Walpole. National Roads supplies the name. Its alignment supports 58 of 61 samples along unnamed OSM way 461295621. The name stays a suggestion. A separate 32 km way, 252435778, overlaps several named roads and receives no suggestion.
- **Kennedy Range Loop**. Searching for the route now finds unnamed member ways such as 424476985. This is evidence of route membership. It does not establish an individual track's name.

## Use in the headunit

Open the database read-only with SQLite 3 supporting FTS5 and RTree. No online connection or loadable spatial extension is needed. Westward reads the tiled JSON edition directly from its bundled or signed atlas. The queries below are for the full research database. No Orange Pi test has been performed.

Use `overlay` for the default map. It includes 202,861 primary records. `tracks` includes all 322,866 records, comprising primary, 64,985 alternate, 54,984 historical and 36 review records. Keep the historical and review records optional. `fourwd` includes all 16,756 explicitly tagged source sections, including overlapping records and recommendations. It preserves each provider's own wording in `fourwd_tag`.

The application's map query can use the following SQL. Parameters use decimal WGS84 degrees. Each `polyline6` decodes to latitude then longitude, matching the existing atlas. Do not join disconnected sections by label. The returned line can extend outside the viewport.

```sql
SELECT t.key, t.name, t.suggestion, t.area, t.caution, t.fourwd_tag, t.polyline6
FROM bounds b JOIN overlay t ON t.shape_id=b.id
WHERE b.west <= :east AND b.east >= :west
  AND b.south <= :north AND b.north >= :south
  AND (t.kind='track' OR t.fourwd_tag IN ('yes','only','recommended','4WD'));
```

Search all evidence, including alternate spellings, route references, nearby settlements and possible names. Bind the query as a quoted FTS phrase, for example `"Kidson Road"`. Check the corresponding `names.role` before displaying a match. Use the source's own name where available. Show a suggestion explicitly as possible.

```sql
SELECT t.key,t.display_name,t.suggestion,t.layer,t.area,t.area_km,t.latitude,t.longitude
FROM search JOIN tracks t ON t.id=search.rowid
WHERE search MATCH :phrase
ORDER BY t.layer='historical', t.name IS NULL, t.layer!='primary',t.length_m DESC LIMIT 40;
```

In the downloaded folder, the first two commands need only Python 3 with SQLite. GeoJSON export also uses the Python package `polyline`. Exported coordinates are longitude first.

```sh
python lookup.py WA-Tracks.sqlite "Kennedy Range Loop"
python lookup.py WA-Tracks.sqlite --bbox 117.10 -34.88 117.14 -34.83 --primary --fourwd
python lookup.py WA-Tracks.sqlite "Dixie Road" --limit -1 --geojson dixie.geojson
```

## Evidence and limits

- `segments.key` combines provider, original ID and zero-based part. Use the integer `id` only within this snapshot. Some providers reissue object IDs. `attrs` retains source tags or selected attributes as JSON, including available access restrictions, route tags and relevant gate or barrier nodes. A zero `caution` flag means no warning was detected by these rules. All records return unknown public access and closure status.
- Original names stay in the source attributes. Display names use whitespace cleanup, title casing for uppercase government names and removal of obvious placeholders. Unnamed lines keep a null name. The generated fallback includes the nearest OSM settlement and a source key. The settlement can be very distant. `area_km` gives approximate distance from the line midpoint.
- `names` records the evidence role and original ID. `matches` records sample support for each donor. Ordinary Main Roads centrelines serve as naming evidence only, so a donor can have a key without a displayed line. Named track candidates may also be included as references. Nine existing guide links are kept separate in `guides`. No private GPX or travel histories are included.
- The project bounds are 112°E to 129°E, 35.5°S to 13.4°S. Intersecting source lines are retained in full. Data follows this envelope and can cross borders. Coordinates are rounded to six decimal places. Historical GA tracks were already supplied at five decimal places. The collapsed GA object 861 is quarantined.
- The builder compares shapes in Australian Albers (EPSG:3577). It samples 9 to 61 positions per section, accepts lines within 15 m and a local direction difference up to 18° in either orientation. At 95% coverage it keeps the lower-priority record separately. Priority runs from OSM through National Roads, Main Roads pavement and network, Overture, then historical GA. Short lines below 30 m need exact duplication for suppression. Exact duplicate shapes share storage. Historical records remain separately identifiable.
- A possible name requires an unnamed line at least 150 m long, a single normalised label supporting at least 95% of samples and no competing label supporting 20% or more. Historical GA cannot donate names. Multiple sources can share the same upstream data. Parallel roads, offsets, long curves and partial overlaps can still produce errors. These tests never change road access or create new geometry.
- 85,667 original sections lack their own usable name. 677 have spatial suggestions, leaving 84,990 without one. A missing name is common for short forest spurs. Avoid treating a route alias, settlement or description as a signed road name.

## Provenance and reuse

See [SOURCES.md](SOURCES.md), the SQLite `sources` and `metadata` tables and [build notes](BUILD.md). The combined derivative database is offered under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Retain attribution and the provider notices. If publishing a map or app, credit the data visibly and provide the corresponding machine-readable database as required by ODbL. Software is GPL-3.0-or-later. Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI).
