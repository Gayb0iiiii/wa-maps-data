"""Synthetic protocol/integration tests. No devices, web or persistent signing keys."""
import base64
from contextlib import nullcontext
import gzip
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from activation import Supervisor, activate, current, switch
from protocol import ASSET, CHANNEL, HTTP, Refused, atomic, canonical, channel, manifest, parse, sha
from update import locked, run, seed


class Response(io.BytesIO):
    pass


class Origin:
    def __init__(self):
        self.urls = {}
        self.requests = []
        self.cut = None
        self.ignore_range = False
        self.last = None

    def open(self, req, timeout):
        url = req.full_url
        offset = int(req.headers.get("Range", "bytes=0-")[6:-1])
        self.requests.append((url, offset))
        body = self.urls[url]
        start = 0 if self.ignore_range else offset
        out = body[start:]
        if url == self.cut:
            out = out[:len(out)//2]
        r = self.last = Response(out)
        r.status = 206 if start else 200
        r.headers = {"Content-Length": str(len(body)-start)}
        if start:
            r.headers["Content-Range"] = f"bytes {start}-{len(body)-1}/{len(body)}"
        return r


class Reader:
    def __init__(self, busy=None, bad=None):
        self.busy, self.bad = busy, bad
        self.calls = []

    def __call__(self, op, generation):
        self.calls.append((op, generation))
        if op == "hold":
            return {"held": True, "idle": True, "navigation": self.busy == "nav",
                    "recording": self.busy == "rec"}
        return {"ok": op != "health" or self.bad != generation, "generation": generation}


def fixture():
    return {
        "features/35-117.jsonl": canonical([12,"road","Test","", "[[-35,117]]",
                                          117.0,117.0,-35.0,-35.0])+b"\n",
        "search/35-117.jsonl": canonical(["Albany",-35.0,117.0,1])+b"\n",
        "overview/35-117.jsonl": canonical([8,"road","Test","", "[[-35,117]]",
                                           117.0,117.0,-35.0,-35.0])+b"\n",
        "land/35-117.jsonl": canonical([117.0,117.0,-35.0,-35.0,"Zg=="])+b"\n",
        "tiles/0/001/243.gph": b"test0",
        "tiles/1/019/736.gph": b"test1",
        "tiles/2/000/316/545.gph": bytes(range(256))*500,
        "tiles/2/000/316/546.gph": b"test3",
        "atlas/index.json": canonical({"tiles":{"35-117":[-35,117,-35,117]},"groups":[]}),
        "atlas/overview.json": b"{}",
        "atlas/35-117.json": b"[]",
    }


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "client"
        self.private = Ed25519PrivateKey.generate()
        self.key = self.private.public_key().public_bytes_raw()
        self.enterContext(locked(self.root, self.key))
        self.origin = Origin()
        self.components = fixture()
        self.edit = "features/35-117.jsonl"
        self.repo = {}
        self.publish(1)

    def sign(self, body):
        sig = base64.b64encode(self.private.sign(canonical(body))).decode()
        return canonical({"signed": body, "signature":sig})

    def publish(self, seq, mutate=None):
        common = {"sequence": seq, "schema":"wa-regions-v1", "osm":"2026-12-12",
                  "sources":{"osm":"2026-12-12"}, "valhalla":"3.9.3"}
        self.files = {}
        for name, raw in self.components.items():
            gz = gzip.compress(raw, compresslevel=5, mtime=0)
            digest = sha(gz)
            url = self.repo.setdefault(digest, f"{ASSET}{seq}-2/{digest}.gz")
            self.origin.urls[url] = gz
            self.files[name] = {"sha256":digest, "raw_sha256":sha(raw),
                                "size":len(gz), "raw_size":len(raw), "url":url,
                                "bounds":[117,-35,118,-34]}
        if mutate:
            mutate(self.files)
        self.mdata = self.sign(dict(common, files=self.files))
        self.digest = sha(self.mdata)
        self.murl = f"{ASSET}{seq}/manifest.json"
        self.origin.urls[self.murl] = self.mdata
        self.origin.urls[CHANNEL] = self.sign(dict(common, manifest_url=self.murl,
            manifest_size=len(self.mdata), manifest_sha256=self.digest))

    def check(self, approved=False, reader=None, budget=None, offline=False):
        self.report = {}
        self.http = HTTP(budget)
        self.http.opener = self.origin
        approval = f"{self.digest}:" + str(sum(o["size"] for o in self.files.values()))
        run(self.root, self.key, self.http, self.report,
            approval if approved else None, nullcontext(reader) if reader else None, offline)

    def test_seeding_and_two_way_inventory(self):
        target = self.root / "generations" / self.digest
        self.check(approved=True)
        self.assertEqual(self.report["status"], "staged")
        for n in ("local-feed", "pack"):
            dest = self.root.parent / n
            with locked(dest, self.key):
                if n == "pack":
                    count = seed(dest, target, self.root / "inventory.json")
                else:
                    count = seed(dest, self.root)
                self.assertEqual(count, len(self.files))
                self.http = HTTP()
                self.http.opener = self.origin
                run(dest, self.key, self.http, {})
                self.assertEqual(self.http.received["payload"], 0)

    def test_first_download_metered_and_zero_change(self):
        with self.assertRaisesRegex(Refused, "approval"):
            self.check()
        self.assertEqual(self.http.received["payload"], 0)
        self.assertEqual(self.http.received["metadata"], len(self.mdata)+len(self.origin.urls[CHANNEL]))
        with self.assertRaisesRegex(Refused, "metered"):
            self.check(True, budget=len(self.origin.urls[CHANNEL])+1)
        self.assertEqual(self.http.received["payload"], 0)
        self.check(True, Reader())
        self.assertEqual(self.http.received["payload"],sum(o["size"] for o in self.files.values()))
        self.assertEqual(current(self.root), self.digest)
        self.check()
        self.assertEqual(self.http.received, {"payload":0,"metadata":len(self.origin.urls[CHANNEL])})
        self.assertEqual(self.report["skipped_files"], len(self.files))

    def test_albany_skipped_deletion_and_border(self):
        self.check(True, Reader())
        old = self.digest
        self.components[self.edit] = self.components[self.edit].replace(b"Test",b"Albany")
        self.publish(2)
        self.check()
        self.assertEqual(self.report["missing_objects"], 1)
        self.assertEqual(self.http.received["payload"], self.files[self.edit]["size"])
        self.components[self.edit] = fixture()[self.edit]
        self.publish(3)
        del self.components["tiles/2/000/316/546.gph"]
        self.publish(4)
        self.check(reader=Reader())
        self.assertEqual(self.http.received["payload"],0)
        self.assertFalse((self.root/"current/pack/tiles/2/000/316/546.gph").exists())
        self.assertTrue((self.root/"generations"/old/"pack/tiles/2/000/316/546.gph").is_file())
        self.components["features/35-118.jsonl"] = self.components[self.edit].replace(b"117",b"118")
        self.components[self.edit] = self.components[self.edit].replace(b"Test",b"Border")
        self.publish(5)
        self.check()
        self.assertEqual(self.report["missing_objects"], 2)

    def test_resume_refuses_full_range_and_detects_local_corruption(self):
        self.check(True, Reader())
        self.components[self.edit] = self.components[self.edit].replace(b"Test",b"Delta")
        self.publish(2)
        o = self.files[self.edit]
        self.origin.cut = o["url"]
        with self.assertRaises(EOFError):
            self.check()
        cap = self.http.received["payload"]
        self.assertEqual(cap, o["size"]//2)
        self.origin.cut = None
        self.origin.ignore_range = True
        with self.assertRaisesRegex(Refused, "Range"):
            self.check()
        self.assertEqual(self.http.received["payload"],0)
        self.origin.ignore_range = False
        self.check()
        self.assertEqual(self.origin.requests[-1],(o["url"],cap))
        self.assertEqual(cap+self.http.received["payload"],o["size"])
        self.components[self.edit] = self.components[self.edit].replace(b"Delta",b"Delta2")
        self.publish(3)
        o = self.files[self.edit]
        self.origin.cut = o["url"]
        with self.assertRaises(EOFError):
            self.check()
        self.origin.cut = None
        (self.root/"objects"/(o["sha256"]+".part")).write_bytes(b"bad")
        self.check()
        self.assertEqual(self.origin.requests[-1],(o["url"],0))

    def test_network_outage_busy_health_rollback_and_offline(self):
        self.check(True, Reader())
        old = self.digest
        self.components[self.edit] = self.components[self.edit].replace(b"Test",b"Delta")
        self.publish(2)
        for busy in ("nav","rec"):
            with self.assertRaisesRegex(Refused, "busy"):
                self.check(reader=Reader(busy=busy))
            self.assertEqual(current(self.root), old)
        peer = Reader(bad=self.digest)
        with self.assertRaisesRegex(Refused, "health"):
            self.check(reader=peer)
        self.assertEqual(current(self.root), old)
        self.assertEqual(peer.calls[-3:], [("reload", old), ("health", old), ("finish", old)])
        with patch.object(self.origin, "open", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.check()
            self.assertEqual(current(self.root), old)
            self.check(reader=Reader(), offline=True)
        self.assertEqual(current(self.root), self.digest)

    def test_power_loss_recovery(self):
        self.check(True, Reader())
        old = self.digest
        del self.components["tiles/2/000/316/546.gph"]
        self.publish(2)
        self.check()
        atomic(self.root/"transaction.json", canonical({"previous":old,"candidate":self.digest}))
        switch(self.root, self.digest)
        with self.assertRaisesRegex(Refused,"recovery"):
            self.check()
        self.assertEqual(activate(self.root,None,nullcontext(Reader()),True),"recovered")
        self.assertEqual(current(self.root), old)

    def delta_fixture(self, fault=None):
        import random
        import struct
        name = "tiles/2/000/316/545.gph"
        self.components[name] = random.Random(2).randbytes(90000)
        self.publish(1)
        self.check(True, Reader())
        old = self.digest
        previous = {"files": self.files, "sequence":1}
        self.components[name] = b"new-prefix" + self.components[name][16:]
        self.publish(2)
        # Independent wire fixture. The client needs no publisher modules.
        entry = self.files[name]
        stream = (b"WAD1"+struct.pack(">II", 0xffffffff, 10)+b"new-prefix"
                  +struct.pack(">II", 16, 90000-16))
        obj = gzip.compress(stream, compresslevel=5, mtime=0)
        offer = dict(sha256=sha(obj), size=len(obj), raw_sha256=sha(stream),
                     raw_size=len(stream), url=f"{ASSET}2-2/{sha(obj)}.gz")
        base = {k:previous["files"][name][k] for k in ("sha256","size","raw_sha256","raw_size")}
        recipe = dict(format="wa-copy-v1", base=base, patch=offer)
        recipes = {entry["sha256"]:recipe}
        self.origin.urls[offer["url"]] = obj
        if fault == "url":
            offer["url"] = "https://example.org/evil"
        if fault == "raw":
            entry["raw_sha256"] = "f"*64
        if fault == "base":
            recipe["base"]["sha256"] = "f"*64
        if fault == "gzip":
            self.origin.urls[offer["url"]] = bytes(offer["size"])
        if fault == "damaged":
            (self.root/"objects"/(recipe["base"]["sha256"]+".gz")).write_bytes(b"corrupted")
        doc = parse(self.mdata)["signed"]
        doc.update(deltas=recipes, files=self.files)
        self.mdata = self.sign(doc)
        self.digest = sha(self.mdata)
        self.origin.urls[self.murl] = self.mdata
        ptr = parse(self.origin.urls[CHANNEL])["signed"]
        ptr.update(manifest_sha256=self.digest,manifest_size=len(self.mdata))
        self.origin.urls[CHANNEL] = self.sign(ptr)
        self.origin.requests.clear()
        return name, old, entry, offer

    def test_delta_interruption_meter_resume_and_health_rollback(self):
        name, old, entry, offer = self.delta_fixture()
        initial = (self.root/"current/pack"/name).read_bytes()
        metadata = len(self.mdata)+len(self.origin.urls[CHANNEL])
        with self.assertRaisesRegex(Refused, "metered"):
            self.check(budget=metadata+offer["size"]-1)
        self.assertEqual(self.http.received, {"metadata":metadata, "payload":0})
        self.origin.cut = offer["url"]
        with self.assertRaises(EOFError):
            self.check()
        cut = offer["size"]//2
        self.assertEqual(self.http.received["payload"], cut)
        self.assertEqual(current(self.root), old)
        self.assertFalse((self.root/"objects"/(entry["sha256"]+".gz")).exists())
        self.origin.cut = None
        with self.assertRaisesRegex(Refused, "health"):
            self.check(reader=Reader(bad=self.digest))
        self.assertEqual(self.report["delta_objects"], 1)
        self.assertEqual(self.report["payload_required"], offer["size"]-cut)
        self.assertEqual(self.http.received["payload"], offer["size"]-cut)
        self.assertEqual(self.origin.requests[-1], (offer["url"],cut))
        self.assertEqual(current(self.root), old)
        self.assertEqual((self.root/"current/pack"/name).read_bytes(),initial)
        self.assertEqual((self.root/"objects"/(entry["sha256"]+".gz")).read_bytes(),
                         self.origin.urls[entry["url"]])
        self.check(offline=True, reader=Reader())
        self.assertEqual((self.root/"current/pack"/name).read_bytes(), self.components[name])
        self.assertEqual(self.http.received, {"metadata":0,"payload":0})

    def test_corrupt_patch_prefix_restarts_and_counts_both_attempts(self):
        name, old, entry, offer = self.delta_fixture()
        self.origin.cut = offer["url"]
        with self.assertRaises(EOFError):
            self.check()
        first = self.http.received["payload"]
        part = self.root/"objects"/(offer["sha256"]+".delta.part")
        self.assertEqual(part.stat().st_size,first)
        part.write_bytes(bytes(first))
        self.origin.cut = None
        self.check()
        self.assertEqual(self.origin.requests[-1],(offer["url"],0))
        self.assertEqual(first+self.http.received["payload"],offer["size"]//2+offer["size"])
        self.assertEqual(self.report["payload_required"],offer["size"])
        self.assertEqual(current(self.root),old)
        self.assertEqual((self.root/"generations"/self.digest/"pack"/name).read_bytes(),self.components[name])

    def test_cached_verified_patch_after_restart_needs_no_body(self):
        _, old, entry, offer = self.delta_fixture()
        cached = self.root/"objects"/(offer["sha256"]+".delta.gz")
        cached.write_bytes(self.origin.urls[offer["url"]])
        self.check()
        self.assertEqual(self.http.received["payload"],0)
        self.assertEqual(self.report["payload_required"],0)
        self.assertEqual(self.report["skipped_files"],len(self.files))
        self.assertFalse(cached.exists())
        self.assertEqual(current(self.root),old)
        self.assertEqual((self.root/"objects"/(entry["sha256"]+".gz")).read_bytes(),
                         self.origin.urls[entry["url"]])

    def test_delta_wrong_donor_requires_original_full_consent(self):
        _, old, entry, _ = self.delta_fixture("base")
        with self.assertRaisesRegex(Refused, "approval"):
            self.check()
        self.assertEqual(self.report["payload_required"],entry["size"])
        self.assertEqual(self.http.received["payload"],0)
        self.assertEqual(current(self.root),old)

    def test_delta_damaged_cache_is_not_a_donor(self):
        _, old, entry, _ = self.delta_fixture("damaged")
        with self.assertRaisesRegex(Refused, "approval"):
            self.check()
        self.assertEqual(self.report["payload_required"],entry["size"])
        self.assertEqual(self.http.received["payload"],0)
        self.assertEqual(current(self.root),old)

    def test_delta_bad_url_refused_before_payload(self):
        _, old, _, _ = self.delta_fixture("url")
        with self.assertRaisesRegex(Refused, "binding"):
            self.check()
        self.assertEqual(self.http.received["payload"],0)
        self.assertEqual(current(self.root),old)

    def test_signed_deltas_reject_chains_and_conflicting_donors(self):
        _, _, entry, _ = self.delta_fixture()
        doc = parse(self.mdata)["signed"]
        first = doc["deltas"][entry["sha256"]]
        other = doc["files"]["atlas/index.json"]
        data = gzip.compress(b"WAD1" + bytes.fromhex("0000000000000001"), mtime=0)
        obj = dict(size=len(data), sha256=sha(data), raw_size=12,
                   raw_sha256=sha(gzip.decompress(data)), url=f"{ASSET}2-2/{sha(data)}.gz")
        second = dict(format="wa-copy-v1", base=first["base"].copy(), patch=obj)
        doc["deltas"][other["sha256"]] = second

        def checked():
            body = self.sign(doc)
            pointer = parse(self.origin.urls[CHANNEL])["signed"]
            pointer.update(manifest_sha256=sha(body), manifest_size=len(body))
            return manifest(body, channel(self.sign(pointer), self.key), self.key)

        # Two logical paths can legitimately use the same exact predecessor.
        self.assertEqual(checked()["deltas"], doc["deltas"])
        for source, target in [(first, other), (second, entry)]:
            peer = second if source is first else first
            for binding in (peer["patch"], target):
                with self.subTest(digest=binding["sha256"]):
                    with patch.dict(source["base"], {k:binding[k] for k in source["base"]}):
                        with self.assertRaises(Refused):
                            checked()
        with patch.dict(second["base"],raw_size=first["base"]["raw_size"]+1):
            with self.assertRaises(Refused):
                checked()

    def test_delta_donor_can_be_a_consistent_unchanged_alias(self):
        name, old, entry, _ = self.delta_fixture()
        doc = parse(self.mdata)["signed"]
        previous = parse((self.root/"generations"/old/"manifest.json").read_bytes())["signed"]
        alias = doc["files"]["tiles/2/000/316/547.gph"] = previous["files"][name]
        from protocol import check_deltas
        check_deltas(doc["deltas"], doc["files"], 2)
        self.assertEqual(alias["sha256"],doc["deltas"][entry["sha256"]]["base"]["sha256"])
        alias["size"] += 1
        with self.assertRaises(Refused):
            check_deltas(doc["deltas"], doc["files"], 2)

    def test_delta_uses_explicit_verified_seed_without_active_generation(self):
        name, _, _, offer = self.delta_fixture()
        clone = self.root.parent / "clone"
        with locked(clone, self.key):
            seed(clone, self.root)
            http = HTTP()
            http.opener = self.origin
            report = {}
            run(clone, self.key, http, report)
            self.assertEqual((report["delta_objects"], http.received["payload"]), (1, offer["size"]))
            self.assertEqual((clone/"generations"/self.digest/"pack"/name).read_bytes(),
                             self.components[name])
            self.assertIsNone(current(clone))

    def test_delta_rechecks_donor_after_transfer_before_installation(self):
        name, old, entry, offer = self.delta_fixture()
        recipe = parse(self.mdata)["signed"]["deltas"][entry["sha256"]]
        donor = self.root/"objects"/(recipe["base"]["sha256"]+".gz")
        active = (self.root/"current/pack"/name).read_bytes()
        original = self.origin.open

        def changed(req, timeout):
            response = original(req, timeout)
            if req.full_url == offer["url"]:
                donor.write_bytes(bytes(recipe["base"]["size"]))
            return response

        with patch.object(self.origin, "open", side_effect=changed):
            with self.assertRaisesRegex(Refused, "SHA-256"):
                self.check(reader=Reader())
        self.assertEqual(self.http.received["payload"], offer["size"])
        self.assertEqual(current(self.root), old)
        self.assertEqual((self.root/"current/pack"/name).read_bytes(), active)
        self.assertFalse((self.root/"objects"/(entry["sha256"]+".gz")).exists())
        self.assertFalse((self.root/"generations"/self.digest).exists())

    def test_delta_bad_transport_never_falls_through_to_full(self):
        _, old, entry, offer = self.delta_fixture("gzip")
        with self.assertRaisesRegex(Refused, "SHA-256"):
            self.check()
        self.assertEqual(self.http.received["payload"],offer["size"])
        self.assertEqual(current(self.root),old)
        with self.assertRaisesRegex(Refused, "approval"):
            run(self.root,self.key,self.http,{},full_objects=True)
        run(self.root,self.key,self.http,{},approval=f"{self.digest}:{entry['size']}",full_objects=True)
        self.assertEqual(self.http.received["payload"],offer["size"]+entry["size"])

    def test_delta_wrong_target_never_staged(self):
        _, old, entry, offer = self.delta_fixture("raw")
        with self.assertRaisesRegex(Refused, "target raw"):
            self.check()
        self.assertEqual(self.http.received["payload"],offer["size"])
        self.assertFalse((self.root/"objects"/(entry["sha256"]+".gz")).exists())
        self.assertFalse((self.root/"generations"/self.digest).exists())
        self.assertEqual(current(self.root),old)

    def test_aliases_count_one_body_and_two_logical_downloads(self):
        self.check(True,Reader())
        self.components["tiles/0/001/243.gph"] = self.components["tiles/0/001/244.gph"] = b"new"
        self.publish(2)
        self.check()
        self.assertEqual(self.report["missing_objects"],1)
        self.assertEqual(self.report["skipped_files"],len(self.files)-2)
        self.assertEqual(self.http.received["payload"],self.files["tiles/0/001/243.gph"]["size"])

    def test_nearly_complete_full_transfer_beats_delta(self):
        _, _, entry, _ = self.delta_fixture()
        path = self.root/"objects"/(entry["sha256"]+".part")
        data = self.origin.urls[entry["url"]][:-1]
        path.write_bytes(data)
        atomic(path.with_suffix(".prefix"),canonical({"size":len(data),"sha256":sha(data)}))
        self.check()
        self.assertEqual(self.report["delta_objects"],0)
        self.assertEqual(self.http.received["payload"],1)
        self.assertEqual(self.origin.requests[-1],(entry["url"],len(data)))

    def test_shared_graph_body_from_active_and_seed(self):
        name = "tiles/2/000/316/545.gph"
        prior = self.components[name]
        self.check(True, Reader())
        baseline = self.digest
        target = b"Q"*272 + prior[272:]
        hint = {"prefix_b64":base64.b64encode(target[:272]).decode(),
                "body_sha256":sha(target[272:])}
        self.components[name] = target
        self.publish(2, lambda files: files[name].update(reuse_body=hint))
        cloned = self.root.parent / "seeded"
        with locked(cloned, self.key):
            seed(cloned, self.root)
            h = HTTP()
            h.opener = self.origin
            report = {}
            run(cloned,self.key,h,report)
            self.assertEqual((cloned/"generations"/self.digest/"pack"/name).read_bytes(),target)
            self.assertEqual((h.received["payload"],report["reconstructed_tiles"]),(0,1))
        self.check(reader=Reader())
        self.assertEqual((self.http.received["payload"],self.report["reconstructed_tiles"]),(0,1))
        self.assertEqual((self.root/"current/pack"/name).read_bytes(),target)
        self.assertEqual((self.root/"generations"/baseline/"pack"/name).read_bytes(),prior)

    def test_graph_reuse_failures_fetch_only_signed_target(self):
        name = "tiles/0/001/243.gph"
        self.components[name] = b"x"*272 + b"body"
        self.check(True, Reader())
        for seq, fault in enumerate(["length","body","raw","gzip","seal"],2):
            header = bytes([seq])*272
            hint = {"prefix_b64":base64.b64encode(header).decode(),"body_sha256":sha(b"body")}
            self.components[name] = header + b"body"
            if fault == "length":
                hint["prefix_b64"] = base64.b64encode(header[:-1]).decode()
            if fault == "body":
                hint["body_sha256"] = "0"*64
            if fault == "raw":
                hint["prefix_b64"] = base64.b64encode(b"x"*272).decode()
            if fault == "seal":
                (self.root/"generations"/(current(self.root)+".seal")).write_bytes(b"bad")
            self.publish(seq,lambda f:f[name].update(reuse_body=hint))
            with (patch("update.gzip.compress",return_value=b"wrong") if fault == "gzip"
                  else nullcontext()):
                self.check()
            self.assertEqual(self.http.received["payload"],self.files[name]["size"])
            self.assertEqual(self.report["reconstructed_tiles"],0)
            result = self.root/"generations"/self.digest/"pack"/name
            self.assertEqual(result.read_bytes(),self.components[name])

    def test_graph_body_requires_same_key_and_large_transfer_approval(self):
        name = "tiles/2/000/316/545.gph"
        self.check(True, Reader())
        old = self.components.pop(name)
        other = "tiles/2/000/316/547.gph"
        self.components[other] = b"y"*272+old[272:]
        hint = {"prefix_b64":base64.b64encode(b"y"*272).decode(),"body_sha256":sha(old[272:])}
        self.publish(2,lambda f:f[other].update(reuse_body=hint))
        with self.assertRaisesRegex(Refused,"approval"):
            self.check()
        self.assertEqual(self.report["payload_required"],self.files[other]["size"])
        self.assertEqual(self.http.received["payload"],0)

    def test_mock_supervisor_wire(self):
        self.check(True)
        link = self.root.parent / "mock.sock"
        peer = Reader()
        class FakeSocket:
            def settimeout(self, seconds):
                pass
            def connect(self, path):
                pass
            def makefile(self, mode):
                return self
            def sendall(self, line):
                req = parse(line)
                self.reply = canonical(peer(req["op"], req["generation"])) + b"\n"
            def readline(self, maxlen):
                return self.reply[:maxlen]
            def close(self):
                pass
        prior = os.stat
        def file_info(path, **kwargs):
            if path == link:
                return os.stat_result([stat.S_IFSOCK|0o600,0,0,0,os.getuid(),0,0,0,0,0])
            return prior(path, **kwargs)
        with patch("activation.socket.socket",return_value=FakeSocket()), patch(
                "activation.os.stat",side_effect=file_info):
            run(self.root,self.key,self.http,{},supervisor=Supervisor(link),offline=True)
        self.assertEqual([op for op,_ in peer.calls],["hold","reload","health","finish"])
        self.assertEqual((self.root/"current/manifest.json").read_bytes(),self.mdata)
        self.assertEqual(current(self.root),self.digest)

    def test_redirect_and_zero_meter(self):
        with self.assertRaisesRegex(Refused,"metered"):
            self.check(budget=0)
        self.assertFalse(self.origin.requests)
        for url in ["http://github.com/", "https://other.invalid/", "https://github.com/foreign"]:
            r = Response(b"unread")
            r.status = 302
            r.headers = {"Location":url}
            with patch.object(self.origin,"open",return_value=r):
                with self.assertRaisesRegex(Refused,"unsafe redirect"):
                    self.check()
            self.assertEqual(self.http.received["metadata"],0)
        r = Response(b"unread")
        r.status = 302
        r.headers = {"Location":"https://release-assets.githubusercontent.com/path"}
        ok = Response(b"abc")
        ok.status = 206
        ok.headers = {"Content-Length":"3","Content-Range":"bytes 2-4/5"}
        h = HTTP()
        destination = io.BytesIO()
        with patch.object(h.opener,"open",side_effect=[r,ok]) as fake:
            h.transfer(self.files[self.edit]["url"],destination.write,5,2,"payload")
        self.assertEqual(destination.getvalue(),b"abc")
        self.assertEqual(fake.call_args[0][0].headers["Range"],"bytes=2-")

    def test_bad_metadata(self):
        bogus = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        with self.assertRaises(InvalidSignature):
            channel(self.origin.urls[CHANNEL],bogus)
        c = channel(self.origin.urls[CHANNEL],self.key)
        with self.assertRaisesRegex(Refused, "manifest"):
            manifest(self.mdata+b" ", c, self.key)
        wrapped = parse(self.mdata)
        wrapped["signed"]["files"][self.edit]["raw_size"] += 1
        changed = canonical(wrapped)
        c.update(manifest_size=len(changed), manifest_sha256=sha(changed))
        with self.assertRaises(InvalidSignature):
            manifest(changed,c,self.key)
        for field,value in [("valhalla","3.9.4"), ("schema","wa-regions-v2"), ("sequence",True)]:
            with self.assertRaises(Refused):
                channel(self.sign(dict(c,**{field:value})),self.key)
        for i, mutate in enumerate([
                lambda f:f.update({"../bad": f[self.edit]}),
                lambda f:f[self.edit].update(url="https://example.com/obj"),
                lambda f:f[self.edit].update(size=-1),
                lambda f:f.pop("atlas/index.json"),
                lambda f:f[self.edit].update(bounds=[118,-35,117,-34])],1):
            self.publish(i,mutate)
            with self.assertRaises(Refused):
                self.check(True)
            self.assertEqual(self.http.received["payload"],0)

    def test_low_disk_corruption_and_downgrade(self):
        with patch("update.disk", side_effect=Refused("low disk")):
            with self.assertRaisesRegex(Refused,"low disk"):
                self.check(True)
            self.assertEqual(self.http.received["payload"],0)
        self.check(True, Reader())
        old = self.digest
        self.components[self.edit] = self.components[self.edit].replace(b"Test",b"Delta")
        self.publish(3)
        url = self.files[self.edit]["url"]
        self.origin.urls[url] = b"!"*self.files[self.edit]["size"]
        with self.assertRaisesRegex(Refused, "SHA-256"):
            self.check()
        self.assertEqual(current(self.root),old)
        self.publish(3, lambda f:f[self.edit].update(raw_sha256="a"*64))
        with self.assertRaisesRegex(Refused, "same-sequence"):
            self.check()
        self.publish(2)
        with self.assertRaisesRegex(Refused, "rollback"):
            self.check()
        self.publish(4,lambda f:f[self.edit].update(raw_sha256="a"*64))
        with self.assertRaisesRegex(Refused,"decompressed"):
            self.check()
        self.assertEqual(current(self.root),old)

    def test_pin_lock_and_changed_stage(self):
        with self.assertRaises(BlockingIOError):
            with locked(self.root,self.key):
                pass
        with self.assertRaisesRegex(Refused,"key changed"):
            with locked(self.root,os.urandom(32)):
                pass
        self.check(True)
        (self.root/"generations"/self.digest/"pack/date").write_text("bad date")
        with self.assertRaisesRegex(Refused,"staged generation"):
            self.check(reader=Reader(),offline=True)
        self.assertIsNone(current(self.root))


    def test_mismatched_restored_generation_with_consistent_seal(self):
        from update import seal
        self.check(True)
        folder=self.root/'generations'/self.digest
        actual=folder/'manifest.json'
        d=parse(actual.read_bytes())['signed']
        d['sequence']+=1
        actual.write_bytes(self.sign(d))
        folder.with_suffix('.seal').write_bytes(seal(folder))
        with self.assertRaisesRegex(Refused,'staged manifest'):
            self.check(reader=Reader(),offline=True)
        self.assertIsNone(current(self.root))

    def initial_fixture(self, damage=None):
        import time,zipfile
        d = parse(self.mdata)['signed']
        d['previous_channel_sha256']=None
        signed = self.sign(d)
        c = parse(self.origin.urls[CHANNEL])['signed']
        self.digest = c['manifest_sha256'] = sha(signed)
        c['manifest_size'] = len(signed)
        pointer = self.sign(c)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream,'w') as z:
            z.writestr('manifest.json',signed if damage!='manifest' else b'X'*len(signed))
            z.writestr('inventory.json',canonical(d))
            for name in ('NOTICE','LICENSE','DATABASE.md'):
                z.writestr(name,b'fixture')
            for row in self.files.values():
                data = self.origin.urls[row['url']]
                z.writestr('objects/'+row['sha256']+'.gz',data if damage!='member' else b'X'*len(data))
            if damage=='extra':
                z.writestr('../oops',b'unexpected')
        blob=stream.getvalue()
        self.initial_url=ASSET+'1-database/database.zip'
        self.origin.urls[self.initial_url]=blob if damage!='body' else blob[:-1]+b'!'
        self.ticket=self.sign({**{k:c[k] for k in ('schema','sequence','valhalla','sources','osm')},
             'channel':base64.b64encode(pointer).decode(),'archive_size':len(blob),'archive_sha256':sha(blob),
             'purpose':'wa-initial-v1','expires':int(time.time())+(-1 if damage=='expired' else 3600)})
        self.amount=len(blob)
        self.consent=f'{self.digest}:{len(blob)}'

    def bootstrap(self,approval=None,budget=None):
        from update import initial_install
        self.http=HTTP(budget)
        self.http.opener=self.origin
        self.report={}
        initial_install(self.root,self.key,self.http,self.report,self.ticket,approval)

    def test_first_install_meter_activation_and_transition(self):
        self.initial_fixture()
        with self.assertRaisesRegex(Refused,'approval'):
            self.bootstrap()
        self.assertEqual(self.report['approval_required'],self.consent)
        with self.assertRaisesRegex(Refused,'metered'):
            self.bootstrap(self.consent,self.amount-1)
        self.assertEqual(self.origin.requests,[])
        self.bootstrap(self.consent,self.amount)
        self.assertEqual(self.http.received['payload'],self.amount)
        self.assertEqual(self.report['status'],'staged')
        self.assertIsNone(current(self.root))
        self.check(reader=Reader(),offline=True)
        self.assertEqual(current(self.root),self.digest)
        with self.assertRaisesRegex(Refused,'fresh'):
            self.bootstrap(self.consent)
        with self.assertRaisesRegex(Refused,'rollback'):
            self.check()
        self.publish(2)
        self.check(reader=Reader())
        self.assertEqual(current(self.root),self.digest)
        self.assertEqual(self.http.received['payload'],0)

    def test_initial_expired_invalid_interrupted_and_tampered(self):
        self.initial_fixture('expired')
        with self.assertRaisesRegex(Refused,'expired'):
            self.bootstrap(self.consent)
        self.initial_fixture()
        changed=parse(self.ticket)
        changed['signed']['archive_size']+=1
        self.ticket=canonical(changed)
        with self.assertRaises(InvalidSignature):
            self.bootstrap(self.consent)
        self.assertFalse(self.origin.requests)
        for damage in ('body','manifest','member','extra'):
            self.initial_fixture(damage)
            with self.assertRaises(Refused):
                self.bootstrap(self.consent)
        self.initial_fixture()
        self.origin.cut=self.initial_url
        with self.assertRaises(EOFError):
            self.bootstrap(self.consent)
        self.assertEqual(self.http.received['payload'],self.amount//2)
        self.assertFalse((self.root/'channel.json').exists())
        self.assertIsNone(current(self.root))
        self.origin.cut=None
        cut = self.amount//2
        remaining = self.amount-cut
        with self.assertRaisesRegex(Refused,'approval'):
            self.bootstrap(self.consent)
        resume = f'{self.digest}:{remaining}'
        self.assertEqual(self.report['approval_required'],resume)
        self.assertEqual(self.report['payload_required'],remaining)
        with self.assertRaisesRegex(Refused,'metered'):
            self.bootstrap(resume,remaining-1)
        self.assertEqual(self.http.received['payload'],0)
        self.origin.ignore_range=True
        with self.assertRaisesRegex(Refused,'Range'):
            self.bootstrap(resume,remaining)
        self.assertEqual(self.http.received['payload'],0)
        self.assertFalse((self.root/'channel.json').exists())
        self.origin.ignore_range=False
        self.bootstrap(resume,remaining)
        self.assertEqual(self.origin.requests[-2:],[(self.initial_url,cut)]*2)
        self.assertEqual(self.http.received['payload'],remaining)
        self.assertEqual(self.report['status'],'staged')
        self.assertFalse(list(self.root.glob('initial-*')))

    def test_initial_resume_rejects_local_changes_and_bad_tail(self):
        self.initial_fixture()
        self.origin.cut=self.initial_url
        with self.assertRaises(EOFError):
            self.bootstrap(self.consent)
        part, = self.root.glob('initial-*.part')
        cut = part.stat().st_size
        with part.open('r+b') as fp:
            fp.write(b'!')
        self.origin.requests.clear()
        with self.assertRaisesRegex(Refused,'prefix'):
            self.bootstrap(self.consent)
        self.assertFalse(self.origin.requests)
        self.assertFalse(part.exists())
        with self.assertRaises(EOFError):
            self.bootstrap(self.consent)
        self.origin.cut=None
        self.origin.urls[self.initial_url]=self.origin.urls[self.initial_url][:-1]+b'!'
        with self.assertRaisesRegex(Refused,'hash'):
            self.bootstrap(f'{self.digest}:{self.amount-cut}')
        self.assertFalse((self.root/'channel.json').exists())
        self.assertFalse(list((self.root/'generations').iterdir()))
        self.assertFalse(part.exists())

    def test_initial_disk_reserve_and_verified_local_retry(self):
        from types import SimpleNamespace
        self.initial_fixture()
        available = SimpleNamespace(free=(64 << 20)+2*self.amount)
        low = SimpleNamespace(free=available.free-1)
        with patch('update.shutil.disk_usage',return_value=low):
            with self.assertRaisesRegex(Refused,'disk'):
                self.bootstrap(self.consent)
        self.assertFalse(self.origin.requests)
        with patch('update.shutil.disk_usage',side_effect=[available, low]):
            with self.assertRaisesRegex(Refused,'disk'):
                self.bootstrap(self.consent)
        self.assertFalse((self.root/'channel.json').exists())
        self.assertEqual(self.http.received['payload'],self.amount)
        self.bootstrap(f'{self.digest}:0',budget=0)
        self.assertEqual(self.http.received['payload'],0)
        self.assertEqual(self.report['status'],'staged')
        self.assertEqual(self.origin.requests,[(self.initial_url,0)])

    def test_initial_expiry_during_transfer_blocks_install(self):
        self.initial_fixture()
        expiry=parse(self.ticket)['signed']['expires']
        def clock():
            return expiry if self.origin.requests else expiry-60
        with patch('update.time.time',side_effect=clock):
            with self.assertRaisesRegex(Refused,'expired'):
                self.bootstrap(self.consent)
        self.assertFalse((self.root/'channel.json').exists())
        self.assertFalse(list((self.root/'generations').iterdir()))
        self.assertFalse(list((self.root/'objects').iterdir()))
        self.assertIsNone(current(self.root))


if __name__ == "__main__":
    unittest.main()
