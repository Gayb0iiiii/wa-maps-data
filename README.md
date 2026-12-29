# Western Australia offline map data

Development build. No signed production channel exists yet. This repository maintains the regional data feed only. The separate read-only updater is in [client](client/README.md). No device installation is performed by this project.

A single external task schedules daily checks. There is no cron here. The validation workflow accepts a manual dispatch or a code push to main. It has read access only, publishes no artifacts and deploys nothing. A large change is a failed gate even if route checks pass.

## 4WD collection

Every regional build also refreshes the [WA track library](track-library/README.md) and packages its linework and search names in the existing atlas. [Westward integration](track-library/REGIONAL.md) covers the daily inputs, signed offline ZIP, review gate and validation. There is no second scheduler or manual SQLite import.

## Running the validator

Use a clean Linux x86-64 environment with Python 3.12, at least 5 GiB free on the build volume and a persistent cache outside the checkout.

    python3.12 -m venv /tmp/wa-build-env
    . /tmp/wa-build-env/bin/activate
    python -m pip install --only-binary=:all: --require-hashes -r requirements-linux-x86_64.lock
    python -m unittest discover -s data-tools -v
    python -m unittest discover -s client -v
    bash native/build-tiles.sh /var/tmp/wa-native
    mapfile -t writer < /var/tmp/wa-native/builder.env
    env "${writer[@]}" python data-tools/pipeline.py --cache /var/tmp/wa-cache

Use Bash and a fresh private native build directory outside the checkout. See the Ubuntu 24.04 build packages in [.github/workflows/feed.yml](.github/workflows/feed.yml). Prepare the writer in a trusted build environment without release credentials. The private runner needs the same two environment entries from that build. The digest detects executable changes between builds. It cannot authenticate an untrusted environment.

The script checks the [Valhalla 3.9.3 source](https://github.com/valhalla/valhalla/tree/5c7f918e61306521d79cc4496d40c19c5305fa4b), submodules and local patch, then builds the tile writer and runs timed and untimed serialization tests. The patch initializes all fields of ComplexRestriction before setters run. Inactive time bits previously entered body checksums, which feed the global build ID. The locked Python wheel still configures and reads tiles. Both clean builds must match byte for byte.

After publication, supply the separately trusted verification key via --public-key. A missing key blocks validation of existing releases. A new runner can bootstrap from a verified Geofabrik snapshot. A persistent runner uses sequential regional changes and refreshes the GA reference at most every 28 days under normal operation. The first-run comparison inventory contains metadata only. Unsigned inventories never authorise installations.

See [source review](history/2026-12-13.md), [publisher requirements](PUBLISH.md), [client protocol](client/README.md) and [source format](FEED.md). The server module exists solely for synthetic offline compatibility tests. No real GPS, trip, pin or configuration data belongs in the feed.

## Credits

© OpenStreetMap contributors via Geofabrik. The OSM derivative and joint directory are available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). [OSM copyright and terms](https://www.openstreetmap.org/copyright). Geoscience Australia TOPO250K Roads © Commonwealth of Australia (Geoscience Australia) 2016 under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Western Australian envelope and track class selected, transformed to WGS84, rounded and grouped. Historical reference only. Links and factual search names confer no access rights. Missing, stale or expired closures mean status unknown.

Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI). Retain this credit and the [notice](NOTICE). Code is GPL-3.0-or-later. Data licences are separate.
