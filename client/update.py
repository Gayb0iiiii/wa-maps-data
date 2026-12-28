#!/usr/bin/env python3
"""Separate WA map updater. No scheduler, service installer or device access."""
import argparse
import base64
import gzip
import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile

from cryptography.exceptions import InvalidSignature

from object_patch import restore_object
from activation import Supervisor, activate, current
from protocol import (CHANNEL, HTTP, MIB, Refused, atomic, canonical, channel, check_common,
                      check_files, fsync_dir, manifest, parse, require, sha, verify, verify_object)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data-tools"))
from regions import build
from restore import restore


class LowDisk(Refused):
    """The transfer may be resumed after freeing space."""


def disk(root, n):
    if shutil.disk_usage(root).free < n + 64*MIB:
        raise LowDisk("low disk space")


def limited(path, maximum):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= maximum,
            "bad local file")
    return path.read_bytes()


@contextlib.contextmanager
def locked(root, key):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not root.is_symlink() and root.stat().st_uid == os.getuid()
            and not root.stat().st_mode & 0o077, "use a private 0700 directory")
    require(len(key) == 32, "expected a raw 32-byte key")
    pin = root / "pinned"
    if not pin.exists():
        require(not any(root.iterdir()), "refusing to use unmanaged directory")
        # Exclusive creation prevents racing a different pin on first use.
        with pin.open("xb") as f:
            f.write(key)
            f.flush()
            os.fsync(f.fileno())
        fsync_dir(root)
    require(limited(pin, 32) == key, "signing key changed")
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for sub in ("objects", "generations", "manifests"):
            path = root / sub
            require(not path.is_symlink(), "unexpected cache symlink")
            path.mkdir(exist_ok=True, mode=0o700)
        yield


def prefix(path, entry, *, strict=False):
    part = path.with_suffix(".part")
    note = path.with_suffix(".prefix")
    interrupted = os.path.lexists(part) or os.path.lexists(note)
    if (part.is_file() and note.is_file() and not (part.is_symlink() or note.is_symlink())
            and part.stat().st_nlink == 1):
        if 0 < part.stat().st_size <= entry["size"] and note.stat().st_size <= 256:
            try:
                receipt = parse(note.read_bytes())
                n = receipt["size"]
                if type(n) is int and 0 < n <= part.stat().st_size and n < entry["size"]:
                    with part.open("r+b") as fp:
                        # Only the fsynced prefix is eligible after a crash.
                        fp.truncate(n)
                        if hashlib.file_digest(fp, "sha256").hexdigest() == receipt["sha256"]:
                            return n
            except (ValueError, KeyError, TypeError):
                pass
    part.unlink(missing_ok=True)
    note.unlink(missing_ok=True)
    require(not strict or not interrupted, "invalid initial prefix, recheck transfer size")
    return 0


def acquire(path, o, offset, http, *, verifier=verify_object):
    part, note = path.with_suffix(".part"), path.with_suffix(".prefix")
    digest = hashlib.sha256()
    if offset:
        with part.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256")
    saved = offset
    try:
        with part.open("ab" if offset else "xb") as output:
            def checkpoint():
                nonlocal saved
                output.flush()
                os.fsync(output.fileno())
                saved = output.tell()
                atomic(note, canonical({"size": saved, "sha256": digest.hexdigest()}))

            def write(chunk):
                output.write(chunk)
                digest.update(chunk)
                if output.tell()-saved >= 256*1024 and output.tell() < o["size"]:
                    checkpoint()

            try:
                http.transfer(o["url"], write, o["size"], offset, "payload")
            except BaseException:
                if saved < output.tell() < o["size"]:
                    checkpoint()
                raise
            output.flush()
            os.fsync(output.fileno())
        verifier(part, o)
        part.replace(path)
        fsync_dir(path.parent)
    except BaseException:
        if part.exists() and not 0 < part.stat().st_size < o["size"]:
            part.unlink(missing_ok=True)
            note.unlink(missing_ok=True)
        raise
    note.unlink(missing_ok=True)


def seed(root, source, inventory=None):
    """Read a compatible feed cache or an explicitly selected pack and inventory."""
    old = parse(limited(inventory or source / "inventory.json", 8*MIB))
    check_common(old)
    check_files(old["files"])
    objects = {x["sha256"]: x for x in old["files"].values()}
    disk(root, sum(x["size"] for x in objects.values()) * 2)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        if inventory:
            # Expose only map inputs to the regional builder, never scan the app directory.
            view = Path(tmp) / "input"
            names = ["pack/date", "pack/map.db"] + [
                ("pack/" if k.startswith("tiles/") else "web/") + k
                for k in old["files"] if k.startswith(("tiles/", "atlas/"))]
            for k in names:
                src = (source / k).resolve(strict=True)
                require(src.is_relative_to(source.resolve()) and src.is_file(),
                        "invalid seed input")
                file = view / k
                file.parent.mkdir(exist_ok=True, parents=True)
                file.symlink_to(src)
            require((view / "pack/date").read_text().strip() == old["osm"], "wrong seed date")
            source = Path(tmp) / "output"
            with contextlib.redirect_stdout(io.StringIO()):
                build(view, source)
            made = parse((source / "inventory.json").read_bytes())
            require(set(old["files"]) == set(made["files"]), "different seed coverage")
            for name, row in made["files"].items():
                require(all(row[k] == old["files"][name][k] for k in row),
                        "seed hash mismatch, check inventory and gzip version")
        require(not (source / "objects").is_symlink(), "invalid seed cache")
        for digest, o in objects.items():
            f = source / "objects" / (digest + ".gz")
            verify_object(f, o)
            target = root / "objects" / f.name
            if target.exists():
                try:
                    verify_object(target, o)
                    continue
                except (Refused, OSError, EOFError):
                    pass
            atomic(target, f.read_bytes())
            verify_object(target, o)
    # Store only the public object lookup after a complete verified seed.
    lookup = {field: old[field] for field in ("schema", "valhalla", "osm")}
    lookup["files"] = {
        name: {k: item[k] for k in ("size", "sha256", "raw_size", "raw_sha256")}
        for name, item in old["files"].items()
    }
    atomic(root / "seed.json", canonical(lookup))
    return len(objects)


def resolve(root, key, http, offline=False):
    mark = root / "channel.json"
    previous = channel(limited(mark, 65536), key) if mark.exists() else None
    if offline:
        require(previous, "missing cached channel")
        c = previous
    else:
        data = http.fetch(CHANNEL)
        c = channel(data, key)
        if previous:
            require(c["sequence"] > previous["sequence"] or canonical(c) == canonical(previous),
                    "rollback or same-sequence change")
            require(c["osm"] >= previous["osm"], "OSM watermark rollback")
        atomic(mark, data)
    local = root / "manifests" / (c["manifest_sha256"] + ".json")
    if local.exists() and local.stat().st_size == c["manifest_size"]:
        data = limited(local, 8*MIB)
        if sha(data) == c["manifest_sha256"]:
            return c, manifest(data, c, key)
    require(not offline, "manifest not cached or corrupt")
    data = http.fetch(c["manifest_url"], c["manifest_size"])
    result = manifest(data, c, key)
    atomic(local, data)
    return c, result


def seal(folder, flush=False):
    result = hashlib.sha256()
    for f in sorted(folder.rglob("*")):
        require(not f.is_symlink(), "unexpected stage link")
        if f.is_dir():
            if flush:
                fsync_dir(f)
            continue
        with f.open("rb") as stream:
            result.update(canonical([str(f.relative_to(folder)), hashlib.file_digest(
                stream, "sha256").hexdigest()]))
            if flush:
                os.fsync(stream.fileno())
    if flush:
        fsync_dir(folder)
    return result.hexdigest().encode()


def local_sources(root, key):
    """Only a sealed, authenticated active generation or an explicit local seed."""
    active = current(root)
    if active:
        folder = root / "generations" / active
        try:
            envelope = limited(folder / "manifest.json", 8*MIB)
            require(sha(envelope) == active and limited(folder.with_suffix(".seal"), 64)
                    == seal(folder), "unsealed generation")
            old = verify(envelope, key)
            check_files(old["files"], old["sequence"])
        except (OSError, ValueError, KeyError, TypeError, InvalidSignature):
            pass
        else:
            yield folder / "pack", old["files"]
    if (root / "seed.json").exists():
        try:
            seeded = parse(limited(root / "seed.json", 8*MIB))
            check_common(seeded)
            check_files(seeded["files"])
        except (OSError, ValueError, KeyError, TypeError):
            return
        yield None, seeded["files"]


def local_tile(root, name, entry, sources):
    """Optional byte-exact reconstruction. No interpretation of graph fields."""
    if not (name.startswith("tiles/") and name.endswith(".gph")):
        return None
    hint = entry.get("reuse_body")
    if not isinstance(hint, dict) or set(hint) != {"prefix_b64", "body_sha256"}:
        return None
    if not isinstance(hint["prefix_b64"], str) or len(hint["prefix_b64"]) != 364:
        return None
    try:
        first = base64.b64decode(hint["prefix_b64"], validate=True)
    except (TypeError, ValueError):
        return None
    if len(first) != 272 or entry["raw_size"] <= len(first):
        return None
    for pack, files in sources:
        source = files.get(name)
        if not source or source["raw_size"] != entry["raw_size"]:
            continue
        try:
            if pack is None:
                previous = verify_object(root / "objects" / (source["sha256"] + ".gz"), source)
            else:
                previous = limited(pack / name, source["raw_size"])
                if len(previous) != source["raw_size"] or sha(previous) != source["raw_sha256"]:
                    continue
        except (OSError, ValueError, EOFError):
            continue
        body = previous[len(first):]
        if sha(body) != hint["body_sha256"]:
            continue
        target = first + body
        if len(target) != entry["raw_size"] or sha(target) != entry["raw_sha256"]:
            continue
        obj = gzip.compress(target, compresslevel=5, mtime=0)
        if len(obj) == entry["size"] and sha(obj) == entry["sha256"]:
            return obj
    return None


def stage(root, d, digest):
    dest = root / "generations" / digest
    receipt = dest.with_suffix(".seal")
    require(not dest.is_symlink(), "invalid generation")
    if dest.exists():
        require(limited(receipt, 64) == seal(dest), "staged generation has changed")
        # A valid seal may have been restored alongside the wrong generation.
        require(sha(limited(dest / "manifest.json", 8*MIB)) == digest,
                "staged manifest does not match signed channel")
        return
    atomic(root / "inventory.json", canonical(d))
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        folder = Path(tmp) / "candidate"
        restore(root, folder)
        signed = limited(root / "manifests" / (digest + ".json"), 8*MIB)
        require(sha(signed) == digest, "manifest changed during assembly")
        atomic(folder / "manifest.json", signed)
        dbpath = folder / "pack/map.db"
        with contextlib.closing(sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "bad SQLite")
            require(db.execute("select count(*) from features").fetchone()[0] ==
                    db.execute("select count(*) from boxes").fetchone()[0] > 0, "bad features")
            require(db.execute("select 1 from search where search match 'Albany' limit 1").fetchone(),
                    "missing Albany")
        atlas = folder / "web/atlas"
        data = parse((atlas / "index.json").read_bytes())
        require(data["tiles"] and {k + ".json" for k in data["tiles"]} ==
                {p.name for p in atlas.glob("*-*.json")}, "incomplete atlas")
        for name in atlas.glob("*.json"):
            parse(name.read_bytes())
        atomic(receipt, seal(folder, flush=True))
        folder.rename(dest)
        fsync_dir(dest.parent)


def delta_source(root, name, recipe, sources):
    """Only use verified cached bytes of the same authenticated component."""
    base = recipe["base"]
    for _, files in sources:
        row = files.get(name, {})
        if all(row.get(k) == value for k, value in base.items()):
            path = root / "objects" / (base["sha256"] + ".gz")
            try:
                verify_object(path, base)
                return path
            except (Refused, OSError, EOFError):
                return None
    return None


def delta_transfer(root, name, recipe, sources, remaining):
    donor = delta_source(root, name, recipe, sources)
    if donor is None:
        return None
    patch = recipe["patch"]
    path = root / "objects" / (patch["sha256"] + ".delta.gz")
    if path.exists():
        try:
            verify_object(path, patch)
            return path, patch, patch["size"], donor
        except (Refused, OSError, EOFError):
            path.unlink()
    offset = prefix(path, patch)
    if patch["size"]-offset < remaining:
        return path, patch, offset, donor
    return None


def acquire_delta(target, entry, recipe, transfer, http):
    path, patch, offset, donor = transfer
    if offset != patch["size"]:
        acquire(path, patch, offset, http)
    # Recheck the donor after the request. Never patch an installed file in place.
    data = restore_object(verify_object(donor, recipe["base"]), verify_object(path, patch), entry)
    atomic(target, data)
    verify_object(target, entry)
    path.unlink()
    for suffix in (".part", ".prefix"):
        target.with_suffix(suffix).unlink(missing_ok=True)


def run(root, key, http, report, approval=None, supervisor=None, offline=False, *, full_objects=False):
    require(not (root / "transaction.json").exists(), "recovery required")
    c, d = resolve(root, key, http, offline)
    digest = c["manifest_sha256"]
    report.update(sequence=c["sequence"], manifest=digest)
    dest = root / "generations" / digest
    if current(root) == digest:
        if offline:
            stage(root, d, digest)
        report.update(status="already active", payload_required=0, skipped_files=len(d["files"]))
        return
    if not dest.exists():
        require(not offline, "no complete staged generation")
        unique = {o["sha256"]: (name, o) for name, o in d["files"].items()}
        missing = []
        sources = None
        reconstructed = 0
        patches = []
        offers = {} if full_objects else d.get("deltas", {})
        for code, (name, entry) in unique.items():
            path = root / "objects" / (code + ".gz")
            if path.exists():
                try:
                    verify_object(path, entry)
                    continue
                except (Refused, OSError, EOFError):
                    path.unlink()
            if name.startswith("tiles/") and name.endswith(".gph") and "reuse_body" in entry:
                if sources is None:
                    sources = list(local_sources(root, key))
                obj = local_tile(root, name, entry, sources)
                if obj is not None:
                    disk(root, len(obj))
                    atomic(path, obj)
                    verify_object(path, entry)
                    reconstructed += 1
                    continue
            offset = prefix(path, entry)
            if code in offers:
                if sources is None:
                    sources = list(local_sources(root, key))
                choice = delta_transfer(root, name, offers[code], sources, entry["size"]-offset)
                if choice is not None:
                    patches.append((path, entry, offers[code], choice))
                    continue
            missing.append((path, entry, offset))
        patch_bytes = sum(p["size"]-n for _, _, _, (_, p, n, _) in patches)
        size = patch_bytes + sum(o["size"] - offset for _, o, offset in missing)
        count = len(missing) + len(patches)
        downloads = {o["sha256"] for _, o, _ in missing}
        downloads.update(o["sha256"] for _, o, _, (_, p, n, _) in patches if n < p["size"])
        skipped = sum(o["sha256"] not in downloads for o in d["files"].values())
        whole = sum(o["size"] for _, o in unique.values())
        report.update(payload_required=size, skipped_files=skipped,
                      missing_objects=len(downloads), total_compressed=whole,
                      delta_objects=len(patches), delta_bytes=patch_bytes,
                      reconstructed_tiles=reconstructed)
        # Only explicit consent bound to this manifest and remaining body bytes can override.
        if size and (size*4 > whole or size > 64*MIB or count == len(unique)):
            report["approval_required"] = f"{digest}:{size}"
            report["reason"] = ("no compatible cache" if count == len(unique)
                                else "more than 25 percent or 64 MiB missing")
            require(approval == report["approval_required"], "large transfer needs explicit approval")
        http.allow(size)
        extra = sum(entry["size"] for _, entry, _, _ in patches)
        disk(root, size + extra + 3*sum(o["raw_size"] for o in d["files"].values()))
        for path, entry, recipe, transfer in patches:
            acquire_delta(path, entry, recipe, transfer, http)
        for path, entry, offset in missing:
            acquire(path, entry, offset, http)
    else:
        report.update(payload_required=0, skipped_files=len(d["files"]))
    stage(root, d, digest)
    report["status"] = activate(root, digest, supervisor) if supervisor else "staged"


def verify_archive(path, entry):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size == entry["size"],
            "bad initial archive length or type")
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"],
                "initial archive hash mismatch")


def unpack_initial(root, archive, c, key):
    size = archive.stat().st_size
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        with zipfile.ZipFile(archive) as z:
            def member(name, length):
                info=z.getinfo(name)
                require(info.orig_filename==name and info.compress_type==zipfile.ZIP_STORED
                        and info.file_size==info.compress_size==length,'bad initial member')
                return z.read(info)
            signed = member('manifest.json',c['manifest_size'])
            d = manifest(signed,c,key)
            require(d['previous_channel_sha256'] is None,'unexpected initial predecessor')
            unique = {o['sha256']:o for o in d['files'].values()}
            names = {'objects/'+code+'.gz' for code in unique}
            names.update(('manifest.json','inventory.json','NOTICE','LICENSE','DATABASE.md'))
            require(len(z.namelist())==len(names) and set(z.namelist())==names,'bad initial archive set')
            inventory=canonical(d)
            require(member('inventory.json',len(inventory))==inventory,'bad initial inventory')
            disk(root,size+3*sum(o['raw_size'] for o in d['files'].values()))
            for code,o in unique.items():
                name='objects/'+code+'.gz'
                obj=Path(tmp)/(code+'.gz')
                obj.write_bytes(member(name,o['size']))
                verify_object(obj,o)
                obj.replace(root/name)
            fsync_dir(root/'objects')
    return signed, d


def initial_install(root, key, http, report, ticket, approval=None, supervisor=None):
    """Explicit sequence-one bootstrap only. Never replace a trusted channel or active install."""
    from protocol import ASSET, COMMON, HASH, integer
    require(not current(root) and not any(os.path.lexists(root/n) for n in
            ('channel.json','transaction.json','previous')), "initial install requires a fresh client")
    require(0 < len(ticket) <= 128*1024, 'bad initial ticket size')
    auth = verify(ticket,key)
    now = time.time()
    require(auth['purpose']=='wa-initial-v1' and auth['sequence']==1 and
            type(auth['expires']) is int and now<auth['expires']<=now+7*86400,
            'invalid or expired initial authorisation')
    pointer = base64.b64decode(auth['channel'],validate=True)
    require(len(pointer)<=65536,'oversize initial pointer')
    c = channel(pointer,key)
    require(all(canonical(c[k])==canonical(auth[k]) for k in COMMON),'initial pointer mismatch')
    digest = c['manifest_sha256']
    require(all(p.name in (digest,digest+'.seal') for p in (root/'generations').iterdir())
            and all(p.name==digest+'.json' for p in (root/'manifests').iterdir()),
            'existing generation history')
    size = auth['archive_size']
    require(integer(size,500_000_000) and HASH.fullmatch(auth['archive_sha256']), 'bad archive binding')
    archive = root/('initial-'+auth['archive_sha256']+'.zip')
    entry = dict(url=ASSET+'1-database/database.zip', size=size, sha256=auth['archive_sha256'])
    if os.path.lexists(archive):
        # Retain a completed, signed ZIP if assembly ran out of space.
        try:
            verify_archive(archive, entry)
        except Refused:
            archive.unlink()
            raise
        offset = size
    else:
        offset = prefix(archive, entry, strict=True)
    remaining = size-offset
    report.update(sequence=1,manifest=digest,payload_required=remaining,archive_size=size,
                  approval_required=f'{digest}:{remaining}',reason='complete initial database')
    require(approval==report['approval_required'],'initial download needs explicit approval')
    http.allow(remaining)
    disk(root,remaining+size)
    require(time.time()<auth['expires'],'initial authorisation expired')
    if remaining:
        acquire(archive, entry, offset, http, verifier=verify_archive)
    require(time.time()<auth['expires'],'initial authorisation expired')
    try:
        signed, d = unpack_initial(root, archive, c, key)
    except LowDisk:
        raise
    except (ValueError, InvalidSignature, zipfile.BadZipFile, KeyError, TypeError, EOFError):
        archive.unlink()
        raise
    require(time.time()<auth['expires'],'initial authorisation expired')
    atomic(root/'manifests'/(digest+'.json'),signed)
    stage(root,d,digest)
    require(time.time()<auth['expires'],'initial authorisation expired')
    atomic(root/'channel.json',pointer)
    archive.unlink()
    fsync_dir(root)
    report['status']=activate(root,digest,supervisor) if supervisor else 'staged'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--public-key", required=True, type=Path)
    parser.add_argument("--supervisor", type=Path)
    parser.add_argument("--metered-bytes", type=int)
    parser.add_argument("--full-objects", action="store_true", help="replan without optional delta downloads")
    parser.add_argument("--approve", help="explicit MANIFEST_SHA256:BYTES consent")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--initial",type=Path,help="fresh install with a signed initial.json file")
    modes.add_argument("--seed", type=Path)
    modes.add_argument("--seed-install", type=Path)
    modes.add_argument("--offline", action="store_true", help="verify or activate staged data")
    modes.add_argument("--recover", action="store_true")
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--force-check", action="store_true", help="bypass time delay only")
    args = parser.parse_args()
    os.umask(0o077)
    root = args.root.absolute()
    http = HTTP(args.metered_bytes)
    report = {"body_bytes": http.received}
    try:
        key = limited(args.public_key, 32)
        supervisor = Supervisor(args.supervisor) if args.supervisor else None
        with locked(root, key):
            if args.recover:
                require(supervisor, "recovery requires reader supervision")
                report["status"] = activate(root, None, supervisor, recover=True)
            elif args.seed or args.seed_install:
                require(bool(args.seed_install) == bool(args.inventory),
                        "specify --inventory only with --seed-install")
                report["seeded_objects"] = seed(root, args.seed or args.seed_install, args.inventory)
            elif args.offline:
                run(root, key, http, report, supervisor=supervisor, offline=True)
            else:
                delay = root / "backoff.json"
                last = parse(limited(delay, 1024)) if delay.exists() else {"after": 0, "fails": 0}
                if time.time() < last["after"] and not args.force_check:
                    report.update(status="deferred", retry_epoch=last["after"])
                else:
                    try:
                        if args.initial:
                            initial_install(root,key,http,report,limited(args.initial,128*1024),
                                            args.approve,supervisor)
                        else:
                            run(root, key, http, report, args.approve, supervisor, full_objects=args.full_objects)
                    except Exception:
                        fails = min(last["fails"]+1, 8)
                        atomic(delay, canonical({"after": int(time.time()) +
                                                 min(21600, 60*2**fails), "fails": fails}))
                        raise
                    atomic(delay, canonical({"after": int(time.time())+3600, "fails": 0}))
    except Exception as exc:
        # Do not print redirected URLs, request headers, local paths or downloaded text.
        report["error"] = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        print(json.dumps(report, sort_keys=True))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
