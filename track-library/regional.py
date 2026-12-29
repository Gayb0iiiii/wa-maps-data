"""Build the feed's private staging database from this generation's verified inputs."""
import argparse
import json
from pathlib import Path

from build import save
from readers import read
from refresh import refresh
from spatial import analyse, prepare


def generate(cache, pbf, dest, osm, ga, *, fetcher=None):
    extra, meta = refresh(cache / "track-sources", fetcher=fetcher)
    state = json.loads((cache / "ga/state.json").read_bytes())
    if state["sha256"] != ga["sha256"]:
        raise ValueError("Different TOPO250K snapshot")
    rows, places, quarantine = read(extra, pbf=pbf, ga_cache=cache / "ga")
    rows, lines, duplicates = prepare(rows, quarantine)
    result = analyse(rows, lines, duplicates)
    hashes = {code: row["sha256"] for code, row in meta["sources"].items()}
    hashes.update(OSM=osm["sha256"], OSM_REL=osm["sha256"], GA=ga["sha256"])
    editions = {code: row["edition"] for code, row in meta["sources"].items()}
    editions.update(OSM=osm["timestamp"], OSM_REL=osm["timestamp"])
    save(dest, hashes, (rows, places, quarantine, duplicates, *result), editions=editions)
    return meta


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cache", type=Path)
    cli.add_argument("pbf", type=Path)
    cli.add_argument("sources", type=Path)
    args = cli.parse_args()
    source = json.loads(args.sources.read_bytes())
    meta = generate(args.cache, args.pbf, Path("collection.sqlite"), source["osm"], source["ga"])
    Path("supplement.json").write_text(json.dumps(meta, sort_keys=True))
