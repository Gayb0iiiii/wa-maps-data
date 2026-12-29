"""Offline checks of the supplemental publication boundary."""
import gzip
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import download_national
import fetch434
import refresh


class TestRefresh(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "cache"
        self.bounds = patch.dict(refresh.BOUNDS, {k: (1, 1) for k in refresh.LIVE})
        self.bounds.start()
        self.addCleanup(self.bounds.stop)
        floor = patch.dict(refresh.BASELINE, {k: 1000 for k in refresh.LIVE})
        floor.start()
        self.addCleanup(floor.stop)
        self.revision = 2000
        self.calls = []

    def fetch(self, code, target):
        self.calls.append(code)
        attrs = {"OBJECTID": 100, "objectid": 100, "name": "Example", "class": "Minor Road",
                 "formation": "Unsealed", "UNSEALED": "Yes", "ROAD_NAME": "Example",
                 "COMMON_USAGE_NAME": None, "NETWORK_TYPE": "Local Road", "state": "WA",
                 "road_id": "rdsabcdef012345", "surface": "UNSEALED", "trafficability": "4WD",
                 "hierarchy": "VEHICLE TRACK", "status": "OPERATIONAL", "feature_type": None,
                 "full_street_name": "Example"}
        feature = {"type":"Feature", "properties":attrs,
                   "geometry":{"type":"LineString", "coordinates":[[117,-34],[117,-34.2]]}}
        with (gzip.open if target.suffix == ".gz" else open)(target, "wt") as stream:
            stream.write(json.dumps(feature) + "\n")
        return "Test release", self.revision

    def update(self, fetch=None, force=True):
        return refresh.refresh(self.cache, force=force, fetcher=fetch or self.fetch)

    def test_fresh_cache_no_network_and_stable_generation(self):
        root, first = self.update()
        self.assertEqual(self.calls, list(refresh.LIVE))
        self.assertEqual(self.update(force=False), (root, first))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.update()[0], root)
        self.assertEqual(len(self.calls), 8)
        self.assertTrue(first["sources"]["OV"]["pinned"])
        self.assertEqual(first["sources"]["WD"]["objects"], 2)
        self.assertFalse(first["stale"])

    def test_no_unverified_cold_fallback(self):
        def fail(code, path):
            path.write_bytes(b"partial")
            raise OSError("offline")
        with self.assertRaises(OSError):
            self.update(fail)
        self.assertFalse((self.cache / "state.json").exists())
        self.assertEqual(list(self.cache.iterdir()), [self.cache / ".lock"])

    def test_one_stale_source_can_recover(self):
        root, first = self.update()
        self.revision += 1
        def fail_one(code, target):
            if code == "PAVE":
                target.write_bytes(b"partial")
                target.with_suffix(".part").write_bytes(b"failed response")
                raise TimeoutError()
            return self.fetch(code, target)
        next_root, info = self.update(fail_one)
        self.assertNotEqual(root, next_root)
        self.assertTrue(info["stale"])
        self.assertFalse(info["sources"]["MRWA"]["stale"])
        self.assertEqual(info["sources"]["PAVE"], dict(first["sources"]["PAVE"], stale=True))
        self.assertEqual(list(next_root.rglob("*.part")), [])
        self.assertFalse(self.update(force=False)[1]["stale"])

    def test_corrupt_cached_file_is_never_a_fallback(self):
        root, _ = self.update()
        (root / refresh._files()["MRWA"]).write_bytes(b"not original")
        with self.assertRaisesRegex(ValueError, "Invalid cached MRWA"):
            self.update(force=False)

    def test_no_rollback_or_silent_same_revision_change(self):
        self.revision = 999
        with self.assertRaises(ValueError):
            self.update()
        self.revision = 2000
        root, _ = self.update()
        self.revision = 1500
        old, stale = self.update()
        self.assertEqual(old, root)
        self.assertTrue(stale["stale"])
        self.revision = 2000
        def altered(code, target):
            result = self.fetch(code, target)
            if code == "MRWA":
                target.write_bytes(target.read_bytes().replace(b"Example", b"Changed"))
            return result
        old, stale = self.update(altered)
        self.assertEqual(old, root)
        self.assertTrue(stale["sources"]["MRWA"]["stale"])

    def test_shape_ids_and_size_limits(self):
        def malformed(code, target):
            result = self.fetch(code, target)
            if code == "PAVE":
                target.write_bytes(target.read_bytes().replace(b"117", b"-34"))
            return result
        with self.assertRaisesRegex(ValueError, "coordinates"):
            self.update(malformed)
        def duplicated(code, target):
            result = self.fetch(code, target)
            target.write_bytes(target.read_bytes()*2)
            return result
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.update(duplicated)
        path = self.cache / "huge.gz"
        with gzip.open(path, "wb") as f:
            f.write(b"x" * (refresh.MIB + 1))
        with self.assertRaisesRegex(ValueError, "Oversize"):
            refresh._digest("NR", path)

    def test_publisher_and_terms(self):
        record = {"url":"https://provider.example", "owner":"publisher", "access":"public",
                  "id":"test", "licenseInfo":"<a href='https://creativecommons.org/licenses/by/4.0/'>"}
        with patch.object(refresh, "public_json", return_value=record):
            refresh.check_item("test", "publisher", record["url"])
            record["licenseInfo"] = "CC BY-NC"
            with self.assertRaises(ValueError):
                refresh.check_item("test", "publisher", record["url"])

    def test_no_unbounded_responses_or_redirects(self):
        with self.assertRaises(ValueError):
            refresh._NoRedirect().redirect_request(None, None, 301, "", {}, "https://example.org")
        with patch.object(refresh, "build_opener") as opener:
            response = BytesIO(b'{"data":"too large"}')
            response.status, response.headers = 200, {}
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(ValueError, "limit"):
                refresh.public_json("https://example.org", limit=8)

    def test_incomplete_source_pages(self):
        with patch.object(fetch434, "query", return_value={"features":[], "spatialReference":{"wkid":4326}}):
            with self.assertRaisesRegex(ValueError, "IDs"):
                fetch434.job([1])
        with patch.object(download_national, "request", return_value={"features":[],"exceededTransferLimit":True}):
            with self.assertRaisesRegex(ValueError, "Empty"):
                download_national.download((self.cache.parent, 0, 100))


if __name__ == "__main__":
    unittest.main()
