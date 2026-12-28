"""Exercise the pinned fetch and ZIP reader without GitHub or a map download."""
import gzip
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import starter_archive as starter


def archive(items):
    body = BytesIO()
    with ZipFile(body, 'w') as z:
        for name, data in items:
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            entry.compress_type = ZIP_DEFLATED
            if name == 'link':
                entry.filename = 'index.json'
                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(entry, data)
    return body.getvalue()


class StarterArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.target = self.parent / 'atlas'
        self.items = [('index.json', b'{}'), ('overview.json', b'[]')]
        self.files = {}
        for name, raw in self.items:
            gz = gzip.compress(raw, compresslevel=5, mtime=0)
            self.files['atlas/' + name] = dict(
                raw_size=len(raw), raw_sha256=sha256(raw).hexdigest(),
                size=len(gz), sha256=sha256(gz).hexdigest())

    def test_installs_only_checked_files(self):
        starter.unpack(archive(self.items), self.files, self.target)
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()},
                         dict(self.items))

    def test_rejects_unexpected_missing_duplicate_and_unsafe_names(self):
        for name in ['../escape', '/absolute', 'nested/index.json', 'folder\\index.json',
                     'INDEX.json', 'link', 'overview.json', 'other.json']:
            with self.subTest(name=name), warnings.catch_warnings():
                warnings.filterwarnings('ignore', message='Duplicate name:')
                data = archive([(name, b'{}'), self.items[1]])
                with self.assertRaises(ValueError):
                    starter.unpack(data, self.files, self.target)
                self.assertEqual(list(self.parent.iterdir()), [])
        for items in [self.items[:1], self.items + [('extra.json', b'')]]:
            with self.assertRaises(ValueError):
                starter.unpack(archive(items), self.files, self.target)
            self.assertFalse(self.target.exists())

    def test_wrong_member_size_or_hash_leaves_no_partial_atlas(self):
        for data in [b'longer', b'{}']:
            with self.assertRaises(ValueError):
                starter.unpack(archive([self.items[0], ('overview.json', data)]),
                               self.files, self.target)
            self.assertEqual(list(self.parent.iterdir()), [])

    def test_both_raw_and_regional_gzip_metadata_must_match(self):
        for field in ['raw_size', 'size', 'sha256', 'raw_sha256']:
            with self.subTest(field=field), patch.dict(self.files['atlas/index.json'], {field: 0}):
                with self.assertRaises(ValueError):
                    starter.unpack(archive(self.items), self.files, self.target)
                self.assertFalse(self.target.exists())

    def test_preexisting_cache_or_symlink_is_never_used(self):
        cache = self.parent / 'wa-cache'
        cache.symlink_to(self.parent, target_is_directory=True)
        with patch.object(starter, 'download', side_effect=AssertionError('unexpected network')):
            with self.assertRaises(FileExistsError):
                starter.stage(cache)
            cache.unlink()
            cache.mkdir()
            with self.assertRaises(FileExistsError):
                starter.stage(cache)

    def test_inventory_must_be_pinned_and_complete(self):
        files = starter.inventory(starter.INVENTORY.read_bytes())
        self.assertEqual(sum(k.startswith('atlas/') for k in files), 274)
        with self.assertRaises(ValueError):
            starter.inventory(starter.INVENTORY.read_bytes() + b' ')

    def test_rejects_non_commit_refs_before_network(self):
        for ref in ['main', 'a' * 39, 'a' * 41, 'Z' * 40, 'a' * 40 + '/other']:
            with patch.object(starter, 'COMMIT', ref), self.assertRaises(ValueError):
                starter.request_path()

    def test_response_is_bounded_and_authenticated(self):
        valid = b'abcdef'
        with patch.object(starter, 'ZIP_SIZE', 6), patch.object(
                starter, 'ZIP_SHA256', sha256(valid).hexdigest()):
            self.assertEqual(starter.checked_body(BytesIO(valid)), valid)
            for data in [valid[:-1], b'abcdeg', valid + b'X' * 250]:
                stream = BytesIO(data)
                with self.assertRaises(ValueError):
                    starter.checked_body(stream)
                self.assertLessEqual(stream.tell(), 7)

    def test_no_redirect_error_page_or_misleading_length(self):
        for status, headers in [(302, {}), (404, {}), (206, {}),
                                (200, {'Content-Length': '7'}),
                                (200, {'Content-Encoding': 'gzip'})]:
            with self.subTest(status=status, headers=headers), patch(
                    'starter_archive.HTTPSConnection') as connection:
                response = connection.return_value.getresponse.return_value
                response.status, response.headers = status, headers
                with self.assertRaises(ValueError):
                    starter.download()
                response.read.assert_not_called()
