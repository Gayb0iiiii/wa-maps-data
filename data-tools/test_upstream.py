"""Small offline integration tests with real PBF/OSC serialization and fake HTTPS responses."""
import gzip
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import osmium
import upstream as u


def stamp(n):
    return f'2025-12-{n:02}T21:00:00Z'


def fixture(path, seq=1, stream=u.STREAM, timestamp=None):
    header = osmium.io.Header()
    header.set('sorting', 'Type_then_ID')
    header.set('osmosis_replication_sequence_number', str(seq))
    header.set('osmosis_replication_timestamp', timestamp or stamp(seq))
    header.set('osmosis_replication_base_url', stream)
    with osmium.SimpleWriter(str(path), header=header) as writer:
        for i in [1, 2]:
            writer.add_node(osmium.osm.mutable.Node(id=i, location=(117.8, -35), version=1,
                                                   timestamp=stamp(1)))


class TestCache(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / 'cache'
        self.latest = 1
        self.pbf_gets = 0
        self.ops = []
        self.broken = ''
        for n in (1, 2, 3):
            fixture(self.root / f'{n}.osm.pbf', n)
        fake = patch.object(u, 'get', self.get)
        fake.start()
        self.addCleanup(fake.stop)
        self.seed = u.run(self.cache)
        self.base = self.cache / 'wa.osm.pbf'

    def get(self, url, cap=4096, path=None):
        if url == u.BASE + '/index.html':
            if self.broken == 'licence':
                return b'Licence changed', {}
            return (b'OpenStreetMap Contributors '
                    b'<a href="https://opendatacommons.org/licenses/odbl/">License: ODbL 1.0</a>'), {}
        if url.endswith('.md5') or url == u.LATEST:
            data = (self.root / f'{self.latest}.osm.pbf').read_bytes()
            if url.endswith('.md5'):
                digest = hashlib.md5(data).hexdigest()
                return (digest + '  western-australia-latest.osm.pbf').encode(), {}
            self.pbf_gets += 1
            path.write_bytes(data if self.broken != 'md5' else data + b'x')
            return None, dict(url=url, bytes=path.stat().st_size, validators={})
        if url.endswith('state.txt'):
            n = self.latest if url == u.STREAM + '/state.txt' else int(url[-13:-10])
            if self.broken == 'missing' and n == 2:
                raise OSError('test state unavailable')
            if self.broken == 'skip' and n == 2:
                n = 3
            return f'sequenceNumber={n}\ntimestamp={stamp(n)}\n'.encode(), {}
        m = re.search(r'/(\d{3})\.osc\.gz$', url)
        self.assertIsNotNone(m)
        n = int(m[1])
        self.ops.append(n)
        action = 'modify' if n == 2 else 'delete'
        item = 1 if n == 2 else 2
        when = stamp(n + int(self.broken == 'future'))
        xml = (f'<osmChange version="0.6"><{action}><node id="{item}" version="2" '
               f'timestamp="{when}" lon="118" lat="-35"/></{action}></osmChange>')
        data = gzip.compress(xml.encode())
        if self.broken == 'gzip':
            data = data[:-3]
        return data, dict(url=url, bytes=len(data), validators={})

    def test_changed_licence(self):
        self.broken = 'licence'
        with self.assertRaisesRegex(ValueError, 'licence'):
            u.run(self.cache)
        self.assertEqual(self.pbf_gets, 1)

    def test_unchanged(self):
        self.assertEqual(u.run(self.cache)['poll'], 'unchanged')
        self.assertEqual(self.pbf_gets, 1)
        self.assertFalse(self.ops)

    def test_two_consecutive_changes(self):
        self.latest = 3
        r = u.run(self.cache)
        self.assertEqual(r['method'], 'diffs', r)
        self.assertEqual(self.ops, [2, 3])
        self.assertEqual(u.header(self.base), (3, stamp(3)))
        self.assertEqual([(n.id, n.location.lon) for n in osmium.FileProcessor(str(self.base))],
                         [(1, 118.0)])
        self.assertEqual(u.run(self.cache)['poll'], 'unchanged')
        self.assertEqual(self.pbf_gets, 1)

    def test_missing_state(self):
        self.broken, self.latest = 'missing', 3
        self.assertIn('fallback', u.run(self.cache))
        self.assertEqual(self.ops, [])

    def test_wrong_sequence(self):
        self.broken, self.latest = 'skip', 3
        self.assertIn('fallback', u.run(self.cache))
        self.assertEqual(self.ops, [])

    def test_damaged_diff(self):
        self.broken, self.latest = 'gzip', 3
        self.assertEqual(u.run(self.cache)['method'], 'snapshot')
        self.assertEqual(self.ops, [2])

    def test_future_feature(self):
        self.broken, self.latest = 'future', 3
        self.assertIn('fallback', u.run(self.cache))
        self.assertEqual(self.ops, [2])

    def test_bad_cache_hash(self):
        self.base.write_bytes(b'damaged')
        self.assertIn('fallback', u.run(self.cache))
        self.assertEqual(self.seed['sha256'], u.sha_file(self.base))

    def test_bad_checksum_and_old_state_survives(self):
        self.broken = 'md5'
        with patch.object(u, 'state', side_effect=OSError('offline')):
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                u.run(self.cache)
        self.assertEqual(self.seed['sha256'], u.sha_file(self.base))
        self.assertEqual(json.loads((self.cache / 'state.json').read_bytes())['sequence'], 1)

    def test_rollback_rejected(self):
        self.latest = 2
        self.assertEqual(u.run(self.cache)['sequence'], 2)
        self.latest = 1
        with self.assertRaisesRegex(ValueError, 'regressed'):
            u.run(self.cache)
        self.assertEqual(u.header(self.base), (2, stamp(2)))

    def test_lost_pbf_cannot_reset_watermark_and_can_recover(self):
        self.latest = 2
        u.run(self.cache)
        state = self.cache / 'state.json'
        saved = state.read_bytes()
        self.base.unlink()
        self.latest = 1
        with self.assertRaisesRegex(ValueError, 'regressed'):
            u.run(self.cache)
        self.assertFalse(self.base.exists())
        self.assertEqual(state.read_bytes(), saved)
        self.latest = 3
        self.assertEqual(u.run(self.cache)['method'], 'snapshot')
        self.assertEqual(u.header(self.base), (3, stamp(3)))

    def test_newer_clock_cannot_hide_lower_sequence_when_state_offline(self):
        self.latest = 2
        u.run(self.cache)
        state = self.cache / 'state.json'
        saved = state.read_bytes()
        fingerprint = u.sha_file(self.base)
        self.latest = 1
        source = self.root / '1.osm.pbf'
        source.unlink()
        fixture(source, seq=1, timestamp=stamp(3))
        with patch.object(u, 'state', side_effect=OSError('offline')):
            with self.assertRaisesRegex(ValueError, 'regressed'):
                u.run(self.cache)
        self.assertEqual(u.sha_file(self.base), fingerprint)
        self.assertEqual(state.read_bytes(), saved)

    def test_same_sequence_conflicting_timestamp_refused(self):
        source = self.root / '1.osm.pbf'
        source.unlink()
        fixture(source, seq=1, timestamp=stamp(2))
        with patch.object(u, 'state', return_value=(1, stamp(2))):
            with self.assertRaisesRegex(ValueError, 'conflict'):
                u.run(self.cache)
        self.assertEqual(u.header(self.base), (1, stamp(1)))

    def test_valid_snapshot_repairs_truncated_metadata(self):
        (self.cache / 'state.json').write_bytes(b'{"sequence":')
        self.latest = 2
        result = u.run(self.cache)
        self.assertEqual(result['method'], 'snapshot')
        self.assertEqual(u.header(self.base), (2, stamp(2)))
        self.assertEqual(u.run(self.cache)['poll'], 'unchanged')

    def test_verified_predecessor_protects_fresh_and_unchanged_cache(self):
        prior = dict(sequence=2, timestamp=stamp(2))
        for folder in [self.root / 'fresh', self.cache]:
            with self.subTest(cache=folder), self.assertRaisesRegex(ValueError, 'regressed'):
                u.run(folder, predecessor=prior)
        self.assertFalse((self.root / 'fresh' / 'wa.osm.pbf').exists())
        self.latest = 2
        self.assertEqual(u.run(self.cache, predecessor=prior)['sequence'], 2)

    def test_incompatible_origin(self):
        wrong = self.root / 'wrong.osm.pbf'
        fixture(wrong, stream='https://example.invalid/updates')
        with self.assertRaisesRegex(ValueError, 'origin'):
            u.header(wrong)


if __name__ == '__main__':
    unittest.main()
