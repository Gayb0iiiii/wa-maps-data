"""Offline checks for the browser atlas companion archive."""
import gzip
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import atlas_archive


class AtlasArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.objects = root / "objects"
        self.objects.mkdir()
        self.dest = root / "atlas.zip"
        self.raw = {
            "atlas/index.json": b'{"tiles":{"35-117":[]}}',
            "atlas/overview.json": b'{"places":[]}',
            "atlas/35-117.json": b'[]',
        }
        self.files = self.inventory(0)

    def inventory(self, timestamp):
        files = {}
        for name, raw in self.raw.items():
            data = gzip.compress(raw, mtime=timestamp)
            digest = sha256(data).hexdigest()
            (self.objects / (digest + ".gz")).write_bytes(data)
            files[name] = dict(size=len(data), sha256=digest, raw_size=len(raw),
                               raw_sha256=sha256(raw).hexdigest())
        return files

    def test_deterministic_raw_members_independent_of_transport_and_order(self):
        files = dict(self.files)
        files["features/35-117.jsonl"] = dict()
        (self.objects / "unlisted").write_bytes(b"outside inventory")
        digest = atlas_archive.build(self.objects, files, self.dest)
        payload = self.dest.read_bytes()
        self.assertEqual(digest, dict(size=len(payload), sha256=sha256(payload).hexdigest()))
        with zipfile.ZipFile(self.dest) as archive:
            self.assertEqual(archive.namelist(), sorted(Path(k).name for k in self.raw))
            for item in archive.infolist():
                self.assertEqual(item.compress_type, zipfile.ZIP_DEFLATED)
                self.assertEqual(item.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(archive.read(item), self.raw["atlas/" + item.filename])
        other = self.dest.with_name("again.zip")
        reused = dict(reversed(self.inventory(1234).items()))
        self.assertNotEqual(reused, self.files)
        self.assertEqual(atlas_archive.build(self.objects, reused, other), digest)
        self.assertEqual(payload, other.read_bytes())
        with self.assertRaises(FileExistsError):
            atlas_archive.build(self.objects, files, self.dest)
        self.assertEqual(self.dest.read_bytes(), payload)

    def test_bad_digest_unsafe_or_missing_members_fail_closed(self):
        index = self.files["atlas/index.json"]
        for name in ("atlas/../index.json", "atlas/dir/index.json", "atlas/README",
                     "atlas/35-117.json\x00hidden", "atlas/35-117.json/"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                atlas_archive.build(self.objects, {**self.files, name: index}, self.dest)
            self.assertFalse(self.dest.exists())
        for field in ("raw_sha256", "sha256"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                altered = {**index, field: "0" * 64}
                atlas_archive.build(self.objects, {**self.files, "atlas/index.json": altered}, self.dest)
            self.assertFalse(self.dest.exists())
        for name in ("atlas/index.json", "atlas/overview.json"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                atlas_archive.build(self.objects, {k:v for k,v in self.files.items() if k != name}, self.dest)
            self.assertFalse(self.dest.exists())

    def test_size_caps_include_repeated_members_and_zip_directory(self):
        self.files["atlas/34-117.json"] = self.files["atlas/35-117.json"]
        with patch.object(atlas_archive, "MAX_RAW", sum(map(len, self.raw.values()))), \
                self.assertRaisesRegex(ValueError, "raw"):
            atlas_archive.build(self.objects, self.files, self.dest)
        self.assertFalse(self.dest.exists())
        other = self.dest.with_name("limit.zip")
        size = atlas_archive.build(self.objects, self.files, other)["size"]
        with patch.object(atlas_archive, "MAX_ZIP", size-1), self.assertRaisesRegex(ValueError, "ZIP"):
            atlas_archive.build(self.objects, self.files, self.dest)
        self.assertFalse(self.dest.exists())
