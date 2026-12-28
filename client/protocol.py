"""Wire and object verification for the WA regions feed. No credentials."""
import base64
import contextlib
import datetime
import gzip
import hashlib
import io
import json
import math
import os
import re
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

BASE = "https://github.com/Gayb0iiiii/wa-maps-data/releases/"
CHANNEL = BASE + "latest/download/channel.json"
ASSET = BASE + "download/wa-"
REDIRECT = re.compile(re.escape(ASSET) + r"[1-9][0-9]{0,15}(?:-channel/channel\.json"
                      r"|/manifest\.json|(?:-[1-9][0-9]{0,5})?/[0-9a-f]{64}\.gz)")
MIB = 1 << 20
COMMON = ("schema", "valhalla", "sequence", "osm", "sources")
KEY = re.compile(
    r"(?:(?:features|search|overview|land)/[0-9]{1,2}-[0-9]{3}\.jsonl"
    r"|atlas/(?:index|overview|[0-9]{1,2}-[0-9]{3})\.json"
    r"|tiles/(?:[01]/[0-9]{3}/|2/[0-9]{3}/[0-9]{3}/)[0-9]{3}\.gph)"
)
HASH = re.compile(r"[a-f0-9]{64}")


class Refused(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode()


def parse(data):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate JSON key")
        return obj
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def integer(x, maximum):
    return type(x) is int and 0 < x <= maximum


def check_common(d):
    require(d["schema"] == "wa-regions-v1" and d["valhalla"] == "3.9.3",
            "unsupported schema or graph version")
    require(datetime.date.fromisoformat(d["osm"]).isoformat() == d["osm"], "bad date")


def verify(data, public_key):
    envelope = parse(data)
    require(set(envelope) == {"signed", "signature"}, "unexpected envelope")
    d = envelope["signed"]
    Ed25519PublicKey.from_public_bytes(public_key).verify(
        base64.b64decode(envelope["signature"], validate=True), canonical(d))
    check_common(d)
    require(integer(d["sequence"], 2**53 - 1) and isinstance(d["sources"], dict)
            and d["sources"], "missing sequence or sources")
    return d


def channel(data, key):
    c = verify(data, key)
    require(c["manifest_url"] == f"{ASSET}{c['sequence']}/manifest.json" and
            HASH.fullmatch(c["manifest_sha256"]) and integer(c["manifest_size"], 8*MIB),
            "bad manifest reference")
    return c


def check_files(files, sequence=None):
    require(isinstance(files, dict) and 0 < len(files) <= 30_000, "invalid file count")
    objects = {}
    for name, o in files.items():
        require(KEY.fullmatch(name), "invalid component path")
        require(all(HASH.fullmatch(o[k]) for k in ["sha256", "raw_sha256"]) and
                integer(o["size"], 128*MIB) and integer(o["raw_size"], 128*MIB),
                "invalid hash or size")
        if "semantic_sha256" in o:
            require(HASH.fullmatch(o["semantic_sha256"]), "invalid semantic hash")
        related = (o["raw_sha256"], o["size"], o["raw_size"])
        require(objects.setdefault(o["sha256"], related) == related, "conflicting object")
        if sequence is None:
            continue
        url = re.fullmatch(re.escape(ASSET) + r"([1-9][0-9]{0,15})(?:-[1-9][0-9]{0,5})?/" +
                           o["sha256"] + r"\.gz", o["url"])
        require(url and int(url[1]) <= sequence, "bad asset URL or version")
        b = o["bounds"]
        require(isinstance(b, list) and len(b) == 4 and
                all(type(v) in (float, int) and math.isfinite(v) for v in b)
                and -180 <= b[0] <= b[2] <= 180 and -90 <= b[1] <= b[3] <= 90,
                "invalid bounds")
    require({"atlas/index.json", "atlas/overview.json"} <= files.keys() and all(
        any(k.startswith(layer + "/") for k in files)
        for layer in ("features", "search", "land", "overview", "tiles/0", "tiles/1", "tiles/2")),
        "missing required layer")
    require(sum(v["raw_size"] for v in files.values()) <= 4096*MIB, "generation too large")


def check_deltas(deltas, files, sequence):
    """Optional signed alternatives. Every target still needs its ordinary v1 URL."""
    targets = {v["sha256"]: v for v in files.values()}
    require(isinstance(deltas, dict) and len(deltas) <= len(targets), "invalid delta table")
    patches = set()
    donors = {}
    fields = {"sha256", "raw_sha256", "size", "raw_size"}
    for code, recipe in deltas.items():
        require(code in targets and isinstance(recipe, dict)
                and set(recipe) == {"format", "base", "patch"}
                and recipe["format"] == "wa-copy-v1", "unknown delta target or format")
        base, patch = recipe["base"], recipe["patch"]
        for obj, keys in ((base, fields), (patch, fields | {"url"})):
            require(isinstance(obj, dict) and set(obj) == keys and
                    all(isinstance(obj[k], str) and HASH.fullmatch(obj[k])
                        for k in ("sha256", "raw_sha256")) and
                    all(integer(obj[k], 128*MIB) for k in ("size", "raw_size")),
                    "invalid delta object")
        # One exact predecessor may also be an unchanged ordinary file. Never
        # depend on another recipe's output, even when it precedes us in JSON.
        donor = base["sha256"]
        known = donors.setdefault(donor, targets.get(donor, base))
        require(donor not in deltas and all(known[k] == base[k] for k in fields),
                "chained or conflicting delta donor")
        digest = patch["sha256"]
        require(digest not in targets and digest not in patches
                and patch["size"] < targets[code]["size"] and isinstance(patch["url"], str)
                and re.fullmatch(re.escape(f"{ASSET}{sequence}-") + r"[1-9][0-9]{0,5}/"
                                 + digest + r"\.gz", patch["url"]), "invalid delta binding")
        patches.add(digest)
    require(patches.isdisjoint(donors), "delta patch used as donor")


def manifest(data, c, key):
    require(len(data) == c["manifest_size"] and sha(data) == c["manifest_sha256"],
            "manifest size or hash mismatch")
    d = verify(data, key)
    require(all(canonical(d[k]) == canonical(c[k]) for k in COMMON), "incompatible manifest")
    check_files(d["files"], c["sequence"])
    check_deltas(d.get("deltas", {}), d["files"], c["sequence"])
    return d


def verify_object(path, entry):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == entry["size"],
            "object size or type mismatch")
    compressed = path.read_bytes()
    require(sha(compressed) == entry["sha256"], "object SHA-256 mismatch")
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as source:
        data = source.read(entry["raw_size"] + 1)
    require(len(data) == entry["raw_size"] and sha(data) == entry["raw_sha256"],
            "decompressed size or hash mismatch")
    return data


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(path, data):
    tmp = path.with_name(path.name + ".new")
    tmp.unlink(missing_ok=True)
    with tmp.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)
    fsync_dir(path.parent)


class ReturnRedirect(urllib.request.HTTPRedirectHandler):
    # urllib's default handler reads the entire redirect body. Close it unread.
    def http_error_302(self, req, fp, code, msg, headers):
        return fp

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class HTTP:
    """Count HTTP response-body bytes, including metadata and partial transfers."""
    def __init__(self, budget=None):
        self.budget = budget
        self.received = {"metadata": 0, "payload": 0}
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), ReturnRedirect())

    def allow(self, n):
        require(self.budget is None or sum(self.received.values()) + n <= self.budget,
                "metered byte limit exceeded")

    @contextlib.contextmanager
    def open(self, url, headers):
        for _ in range(5):
            with self.opener.open(urllib.request.Request(url, headers=headers), timeout=25) as r:
                if r.status not in (301, 302, 303, 307, 308):
                    yield r
                    return
                url = urllib.parse.urljoin(url, r.headers["Location"])
                u = urllib.parse.urlsplit(url)
                require(u.scheme == "https" and not u.fragment and (
                    u.netloc in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
                    or REDIRECT.fullmatch(url)), "unsafe redirect")
        raise Refused("redirect limit")

    def transfer(self, url, write, size=None, offset=0, kind="metadata"):
        headers = {"Accept-Encoding": "identity", "User-Agent": "WA-Regions-Client/1"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        self.allow(size-offset if size else 1)
        with self.open(url, headers) as r:
            require(r.status == (206 if offset else 200), "refused HTTP status or ignored Range")
            require(r.headers.get("Content-Encoding", "identity") == "identity"
                    and not r.headers.get("Transfer-Encoding"), "bad transport encoding")
            if offset:
                require(r.headers.get("Content-Range") == f"bytes {offset}-{size-1}/{size}",
                        "bad Content-Range")
            n = int(r.headers["Content-Length"])
            if size is None:
                require(0 < n <= 65536 and url == CHANNEL, "oversized channel")
            else:
                require(n == size-offset, "length mismatch")
            self.allow(n)
            while n:
                piece = r.read(min(n, 65536))
                if not piece:
                    raise EOFError("interrupted transfer")
                self.received[kind] += len(piece)
                write(piece)
                n -= len(piece)

    def fetch(self, url, size=None):
        data = io.BytesIO()
        self.transfer(url, data.write, size)
        return data.getvalue()
