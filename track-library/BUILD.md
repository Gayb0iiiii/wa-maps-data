# Rebuilding the WA track library

Use the included builder on a separate build machine. The SQLite file and the HTML comparison both work offline. Extract the ZIP first. No map server, web framework or SQLite extension download is required to view the comparison.

The source tree starts in `builder/track-library` in the download or `track-library` in the wa-maps-data checkout. The sibling `data-tools` directory supplies the atlas selection, attribution and alias helpers. These instructions reproduce the standalone survey. For the current map generation use the [regional pipeline](REGIONAL.md).

## Reproduce from the verified input cache

The build used Linux x86-64 and Python 3.12 with FTS5 and RTree support. Use a fresh virtual environment. Choose a new output path for each build.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python build.py /workspace/scratch /workspace/rebuilt.sqlite
python verify.py /workspace/rebuilt.sqlite
python preview.py /workspace/rebuilt.sqlite /workspace/comparison.html
```

The input cache in the working environment is separate from the ZIP. The ZIP includes the resulting machine-readable data and build code. The source data exceeds the space needed for the final database. The build can use several GB of memory.

## Obtain new inputs

`python fetch.py /path/to/new-cache` runs the individual acquisition scripts in new directories. It uses the checked dated OSM snapshot, the public government services, the Overture December release and two Wikidata alias checks. The archived downloads can expire. The ArcGIS services are live and can return a newer edition or a different serialisation. A hash mismatch stops the build to avoid applying these credits or comparison counts to a different edition. The individual source exports were run for this snapshot. The convenience wrapper has not been used for a second live download.

For a deliberate refresh, check licence and schema changes, compare source ID sets and inspect the geographic and name changes. Update the dated URLs, input hashes, credits, fixtures and sample report to the newly reviewed edition. The hashes in snapshot.json cover file bytes for the OSM and plain inputs, decompressed bytes for gzip exports and the repository's canonical digest for GA Track. The National Roads extract in this edition was cross-checked against 203,014 independently queried ArcGIS IDs before filtering. The geographic filter removes external territories and keeps border-crossing features. The import also excludes non-operational or unknown lifecycle National Roads records and busways.

## Verification for this edition

Two assemblies from the checked inputs produced identical SQLite files of 248,856,576 bytes. SHA-256 is `f42a0b9218f840db635486324cace1a741c65e027241db25c1313d4777ba76b2`. All 322,866 geometries were decoded and checked against the spatial index. SQLite integrity, foreign keys, FTS5, RTree and the local examples passed. Eight library tests, 137 existing data tool tests and 30 updater tests passed. The offline comparison was tested in Chromium with all eight examples at 1200×760, 1024×600 and 390×844. Hardware, route safety and legal vehicle access have not been verified.

Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI). See LICENSE and NOTICE.
