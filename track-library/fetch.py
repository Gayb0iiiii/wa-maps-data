"""Download all inputs for review into a fresh cache. No app, repo or feed writes."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import requests
from credits import HERE, PBF, digests
from readers import download_ga


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=False)
    pinned = json.loads((HERE / "snapshot.json").read_text())
    target = folder / "western-australia-latest.osm.pbf"
    with requests.get(PBF, stream=True, timeout=120) as response, target.open("xb") as dest:
        response.raise_for_status()
        for data in response.iter_content(1024**2):
            dest.write(data)
    with target.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != pinned["OSM"]:
            raise ValueError("Dated WA snapshot differs from the checked file")
    download_ga.refresh(folder / "ga")
    for name, scripts in {"national": ["download_national", "fetch434"],
                          "wa-gov": ["fetch_mrwa", "fetch_unsealed"],
                          "community": ["overture_tracks", "wikidata_route_aliases"]}.items():
        home = folder / name
        home.mkdir()
        for script in scripts:
            subprocess.run([sys.executable, str(HERE / (script + ".py"))], cwd=home, check=True)
    if (folder / "community/wikidata_route_aliases.json").read_bytes() != (HERE / "wikidata_route_aliases.json").read_bytes():
        raise ValueError("Aliases changed")
    hashes = digests(folder)
    (folder / "download.json").write_text(json.dumps(hashes, indent=2)+"\n")
    if hashes != pinned:
        raise ValueError("Source editions changed. See download.json and review before building.")


if __name__ == "__main__":
    fetch(Path(sys.argv[1]).resolve())
