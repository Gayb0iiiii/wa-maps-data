"""Refresh the track evidence outside the checkout. Only verified generations become current."""
from datetime import datetime, timedelta, timezone
from http.client import IncompleteRead
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

HERE = Path(__file__).resolve().parent
LIVE = ("NR", "GA_EXTRA", "PAVE", "MRWA")
# Conservative minimum object counts and maximum decompressed MiB for each reviewed extract.
BOUNDS = {"NR": (160000, 640), "GA_EXTRA": (8000, 32), "PAVE": (100, 8),
          "MRWA": (150000, 320), "OV": (1, 1), "WD": (2, 1)}
# Layer revisions in Unix milliseconds. Zero denotes historical data with no revision clock.
BASELINE = {"NR": 1797481136546, "GA_EXTRA": 0, "PAVE": 1798045369000, "MRWA": 1798492660808}
MIB = 2**20
MAX_LINE = 4 * MIB


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected redirect from a data service")


def public_json(url, params=None, *, limit=24*MIB, headers=False):
    """Public HTTPS endpoints only. urllib does not load .netrc or ambient cookies."""
    if urlsplit(url).scheme != "https":
        raise ValueError("HTTPS required")
    if params:
        url += "?" + urlencode(params)
    for attempt in range(4):
        try:
            start = time.monotonic()
            with build_opener(_NoRedirect).open(url, timeout=90) as response:
                size = response.headers.get("Content-Length")
                if response.status != 200 or (size and not 0 < int(size) <= limit):
                    raise ValueError("Unexpected response size or status")
                body = bytearray()
                while chunk := response.read1(256*1024):
                    body.extend(chunk)
                    if len(body) > limit or time.monotonic() - start > 180:
                        raise ValueError("Data service exceeded download limit")
                if size and len(body) != int(size):
                    raise ValueError("Truncated response")
                data = json.loads(body)
                if not isinstance(data, dict) or "error" in data:
                    raise ValueError("Invalid response from data service")
                return (data, response.headers) if headers else data
        except (OSError, IncompleteRead, json.JSONDecodeError) as exc:
            delay = max(2**attempt, int(getattr(exc, "headers", {}).get("Retry-After", 0)))
            if attempt == 3 or delay > 120:
                raise
            time.sleep(delay)


def check_item(item, owner, service):
    record = public_json("https://www.arcgis.com/sharing/rest/content/items/" + item,
                         {"f": "json"}, limit=MIB)
    if (record["id"] != item or record["owner"] != owner or record["url"] != service
            or record["access"] != "public"
            or not re.search(r"""href=['"]https?://creativecommons.org/licenses/by/4\.0/['"]""",
                             record.get("licenseInfo") or "")):
        raise ValueError("ArcGIS publisher, service or CC BY 4.0 licence changed")


def iso(revision):
    return datetime.fromtimestamp(revision / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _files():
    from readers import INPUTS
    names = {k: v for k, v in INPUTS.items() if k not in ("OSM", "GA")}
    names["WD"] = "community/wikidata_route_aliases.json"
    if set(names) != set(BOUNDS):
        raise ValueError("Supplementary source list changed")
    return names


def _live(code, target):
    import download_national, fetch434, fetch_mrwa, fetch_unsealed
    loader = {"NR": download_national, "GA_EXTRA": fetch434,
              "MRWA": fetch_mrwa, "PAVE": fetch_unsealed}[code]
    return loader.main(target)


def reviewed(root):
    """Offline integration helper. Accept only exact reviewed, decompressed input hashes."""
    from credits import SOURCES
    names = _files()
    pins = json.loads((HERE / "snapshot.json").read_bytes())

    def fetch(code, target):
        shutil.copyfile(Path(root) / names[code], target)
        if _digest(code, target) != pins[code]:
            raise ValueError("Unreviewed input " + code)
        return SOURCES[code][-1], BASELINE[code]

    return fetch


def _digest(code, path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > BOUNDS[code][1]*MIB:
        raise ValueError("Invalid input file " + code)
    h = hashlib.sha256()
    size = 0
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
        while data := stream.read(MIB):
            size += len(data)
            if size > BOUNDS[code][1]*MIB:
                raise ValueError("Oversize extract " + code)
            h.update(data)
    return h.hexdigest()


def _check_feature(code, f):
    a, g = f["properties"], f["geometry"]
    if f["type"] != "Feature" or g["type"] not in ("LineString", "MultiLineString"):
        raise ValueError("Expected road linework")
    parts = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
    if not parts or any(len(p) < 2 or any(not (90 < x < 132 and -37 < y < -8) for x, y in p)
                        for p in parts):
        raise ValueError("Invalid coordinates or CRS")
    if code == "NR":
        if (a["state"] != "WA" or not re.fullmatch(r"rds[A-Za-z0-9_-]{12}", a["road_id"])
                or not {"status", "hierarchy", "feature_type", "surface",
                        "trafficability", "full_street_name"} <= a.keys()
                or not (a["surface"] == "UNSEALED" or a["hierarchy"] == "VEHICLE TRACK"
                        or a["feature_type"] == "VEHICULAR TRACK" or a["trafficability"] == "4WD"
                        or "TRACK" in (a["full_street_name"] or "").split())):
            raise ValueError("Invalid National Roads attributes")
        return a["road_id"]
    if code == "GA_EXTRA":
        if a["formation"] != "Unsealed" or a["class"] == "Track" or "name" not in a:
            raise ValueError("Unexpected historical road")
        return a["objectid"]
    if (not {"NETWORK_TYPE", "ROAD_NAME", "COMMON_USAGE_NAME"} <= a.keys()
            or (code == "PAVE" and a["UNSEALED"] != "Yes")):
        raise ValueError("Unexpected Main Roads attributes")
    return a["OBJECTID"]


def _count(code, path):
    ids = set()
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
        while line := stream.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                raise ValueError("Oversize GeoJSON row")
            uid = _check_feature(code, json.loads(line))
            if (code != "NR" and (type(uid) is not int or uid <= 0)) or uid in ids:
                raise ValueError("Invalid or duplicate source ID")
            ids.add(uid)
    if len(ids) < BOUNDS[code][0]:
        raise ValueError("Incomplete " + code + " extract")
    return len(ids)


def _key(records):
    # Stable across attempts and changes to gzip headers.
    signature = {k: [v["sha256"], v["edition"], v["revision"], v["objects"]] for k,v in records.items()}
    return hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()


def _verify(cache, meta, names, now):
    records = meta["sources"]
    if (set(records) != set(names) or meta["sha256"] != _key(records)
            or meta["stale"] != any(v["stale"] for v in records.values())):
        raise ValueError("Supplementary cache manifest mismatch")
    root = cache / meta["sha256"]
    if root.is_symlink() or datetime.fromisoformat(meta["retrieved"]) > now:
        raise ValueError("Invalid cached generation")
    for code, rel in names.items():
        info = records[code]
        path = root / rel
        if (not path.resolve().is_relative_to(root) or info["sha256"] != _digest(code, path)
                or datetime.fromisoformat(info["retrieved"]) > datetime.fromisoformat(meta["retrieved"])
                or not BASELINE.get(code, 0) <= info["revision"] <= now.timestamp()*1000
                or info["objects"] < BOUNDS[code][0]):
            raise ValueError("Invalid cached " + code)
    return root


def _pinned(stage, names, stamp):
    from credits import SOURCES
    pins = json.loads((HERE / "snapshot.json").read_bytes())
    records = {}
    for code, source in (("OV", HERE / "seed/overture_tracks.geojson"), ("WD", HERE / "wikidata_route_aliases.json")):
        target = stage / names[code]
        shutil.copyfile(source, target)
        if _digest(code, target) != pins[code]:
            raise ValueError("Reviewed seed changed " + code)
        obj = json.loads(target.read_bytes())
        records[code] = dict(edition=SOURCES[code][-1], sha256=pins[code], retrieved=stamp,
                             revision=0, stale=False, pinned=True,
                             objects=len(obj["features"] if code == "OV" else obj))
    return records


def refresh(cache: Path, force=False, *, fetcher=None):
    """Return (immutable input directory, metadata). On cold failure publish nothing."""
    cache = Path(cache).resolve()
    if cache.is_relative_to(HERE.parent):
        raise ValueError("Use a cache outside the checkout")
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / ".lock").open("a") as lock, tempfile.TemporaryDirectory(dir=cache) as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = datetime.now(timezone.utc)
        stamp = now.isoformat()
        state = cache / "state.json"
        stage = Path(temp) / "inputs"
        names = _files()
        for rel in names.values():
            (stage / rel).parent.mkdir(parents=True, exist_ok=True)
        records = _pinned(stage, names, stamp)
        old = {}
        if state.exists():
            if state.is_symlink() or state.stat().st_size > MIB:
                raise ValueError("Invalid cache state")
            previous = json.loads(state.read_bytes())
            current = _verify(cache, previous, names, now)
            old = previous["sources"]
            if (not force and not any(v["stale"] for v in old.values())
                    and all(records[k]["sha256"] == old[k]["sha256"] for k in records)
                    and now - datetime.fromisoformat(previous["retrieved"]) < timedelta(days=1)):
                return current, previous
        pins = json.loads((HERE / "snapshot.json").read_bytes())
        for code in LIVE:
            target = Path(temp) / Path(names[code]).name
            try:
                edition, revision = (fetcher or _live)(code, target)
                if (type(revision) is not int or revision < BASELINE[code]
                        or revision > int(datetime.now(timezone.utc).timestamp()*1000)
                        or (old and revision < old[code]["revision"])):
                    raise ValueError("Out of date or future revision")
                digest = _digest(code, target)
                if revision == BASELINE[code] and digest != pins[code]:
                    raise ValueError("Reviewed edition changed without a new revision")
                if old and revision == old[code]["revision"] and digest != old[code]["sha256"]:
                    raise ValueError("Same revision has conflicting content")
                records[code] = dict(edition=edition, revision=revision, retrieved=stamp,
                                     sha256=digest, objects=_count(code, target), stale=False)
                target.replace(stage / names[code])
            except Exception as exc:
                if not old:
                    raise
                print(code, "retaining verified stale source", old[code]["edition"],
                      type(exc).__name__, flush=True)
                shutil.copyfile(current / names[code], stage / names[code])
                records[code] = dict(old[code], stale=True)
        generation = _key(records)
        meta = dict(sha256=generation, retrieved=stamp, sources=records,
                    stale=any(v["stale"] for v in records.values()))
        dest = cache / generation
        if not dest.exists():
            stage.rename(dest)
        _verify(cache, meta, names, datetime.now(timezone.utc))
        pending = Path(temp) / "state.json"
        pending.write_text(json.dumps(meta, sort_keys=True) + "\n")
        os.replace(pending, state)
        return dest, meta
