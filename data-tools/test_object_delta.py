"""Offline exact-byte transfer tests. No upstream services or native builder."""
import gzip
from pathlib import Path
import random
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'client'))
from protocol import Refused, sha, verify_object, check_deltas, canonical
from object_patch import restore_object, decode
from change_plan import compare
from object_delta import encode, prepare


def store(root, data, **kwargs):
    obj = gzip.compress(data, compresslevel=5, mtime=0)
    (root/'objects').mkdir(exist_ok=True, parents=True)
    (root/'objects'/(sha(obj)+'.gz')).write_bytes(obj)
    return dict(sha256=sha(obj), size=len(obj), raw_size=len(data), raw_sha256=sha(data), **kwargs)


class DeltaTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prior = Path(tmp.name)/'prior'
        self.feed = Path(tmp.name)/'feed'
        self.name = 'tiles/0/001/333.gph'
        self.a = random.Random(15).randbytes(150000)
        self.b = b'new-header' + self.a[28:70000] + b'inserted' + self.a[70000:]
        self.old = {'files': {self.name: store(self.prior, self.a)}}
        self.target = store(self.feed, self.b)
        self.new = {'files': {self.name: self.target}}
        self.report = compare(self.old, self.new)

    def plan(self):
        return prepare(self.old, self.new, self.report, self.prior, self.feed)

    def test_shifted_binary_and_reordered_text_reproduce_every_byte(self):
        for base, target in [(self.a, self.b), (b'aaa\nbbb\n'*1000, b'bbb\naaa\n'*500),
                             (b'abc', b'def'), (bytes(25000), bytes(25010))]:
            delta = encode(base, target)
            self.assertEqual(delta, encode(base, target))
            self.assertEqual(decode(base, delta, len(target)), target)
        self.assertLess(len(encode(self.a, self.b)), 20000)

    def test_contiguous_copy_run_has_constant_cost(self):
        self.assertEqual(encode(self.a, self.a), b'WAD1'+struct.pack('>II',0,len(self.a)))

    def test_reject_bad_instructions_lengths_base_and_residue(self):
        delta = encode(self.a, self.b)
        for bad in (b'', b'x'+delta[1:], delta[:-1], delta+b'x', delta+b'\0'*8,
                    delta[:4]+struct.pack('>II', 0, 0), delta[:4]+struct.pack('>II', len(self.a), 1),
                    delta[:4]+struct.pack('>II', 0xffffffff, 25)+b'abc'):
            with self.assertRaises(Refused):
                decode(self.a, bad, len(self.b))
        for size in (0, len(self.b)-1, len(self.b)+1, 128*1024**2+1):
            with self.assertRaises(Refused):
                decode(self.a, delta, size)

    def test_exact_replay_one_recipe_per_unique_target_no_gate_changes(self):
        alias = 'tiles/0/001/243.gph'
        self.new['files'][alias] = dict(self.target)
        self.report = compare(self.old, self.new)
        saved = canonical(self.report)
        recipes, stats = self.plan()
        self.assertEqual(canonical(self.report), saved)
        self.assertEqual(stats['patches'], 1)
        self.assertEqual(self.report['payload_bytes'], self.target['size'])
        self.assertEqual(stats['whole_bytes'], 0)
        self.assertEqual(stats['payload_bytes'], stats['patch_bytes'])
        self.assertEqual(stats['extra_manifest_bytes'], len(canonical(dict(deltas=recipes)))-1)
        self.assertLess(stats['payload_bytes']+stats['extra_manifest_bytes'], 20000)
        recipe = recipes[self.target['sha256']]
        patch = recipe['patch']
        self.assertEqual(stats['payload_bytes'], patch['size'])
        raw = verify_object(self.feed/'objects'/(patch['sha256']+'.gz'), patch)
        expected = (self.feed/'objects'/(self.target['sha256']+'.gz')).read_bytes()
        self.assertEqual(restore_object(self.a, raw, self.target), expected)
        for key in ['sha256','raw_sha256','raw_size','size']:
            with self.assertRaises(Refused):
                restore_object(self.a, raw, dict(self.target, **{key:1}))
        with self.assertRaises(Refused):
            restore_object(b'x'*len(self.a), raw, self.target)

    def test_signed_recipe_constraints(self):
        recipes, _ = self.plan()
        check_deltas(recipes, self.new['files'], 1)
        for change in (dict(url='https://example.org/object'), dict(size=self.target['size']),
                       dict(raw_size=True), dict(sha256='bad')):
            item = recipes[self.target['sha256']]
            bad = dict(item, patch=dict(item['patch'], **change))
            with self.assertRaises(Refused):
                check_deltas({self.target['sha256']:bad}, self.new['files'], 1)
        for bad in ({'a'*64:item}, {self.target['sha256']:dict(item, format='unknown')},
                    {self.target['sha256']:dict(item, base=self.target)}):
            with self.assertRaises(Refused):
                check_deltas(bad, self.new['files'], 1)
        with self.assertRaises(Refused):
            check_deltas(recipes, self.new['files'], 2)

    def test_unavailable_donor_no_credit_bad_donor_fails(self):
        path = next((self.prior/'objects').iterdir())
        path.unlink()
        recipes, stats = self.plan()
        self.assertEqual(recipes, {})
        self.assertEqual(stats['missing_donors'], 1)
        self.assertEqual(stats['payload_bytes'], self.report['payload_bytes'])
        path.write_bytes(b'bad')
        with self.assertRaises(Refused):
            self.plan()

    def test_raw_atlas_donor_and_uneconomic_delta(self):
        self.name = 'atlas/35-117.json'
        (self.prior/'atlas').mkdir()
        (self.prior/self.name).write_bytes(self.a)
        next((self.prior/'objects').iterdir()).unlink()
        self.old['files'] = {self.name:next(iter(self.old['files'].values()))}
        for data, expected in [(self.b,1),(b'[]',0), (random.Random(9).randbytes(len(self.a)),0)]:
            self.new['files'] = {self.name:store(self.feed, data)}
            self.report = compare(self.old, self.new)
            self.assertEqual(self.plan()[1]['patches'], expected)
        (self.prior/self.name).write_bytes(self.b)
        with self.assertRaises(Refused):
            self.plan()

    def test_no_discount_for_cached_or_removed_data_or_above_limit(self):
        self.new['files'] = dict(self.old['files'])
        self.report = compare(self.old, self.new)
        self.assertEqual(self.plan()[1]['payload_bytes'], 0)
        del self.new['files'][self.name]
        self.report = compare(self.old, self.new)
        self.assertEqual(self.plan()[1]['patches'], 0)
        # Four distinct in-bounds objects exceed the aggregate ceiling by one byte.
        for i in range(4):
            name = self.name if i == 0 else f'tiles/0/001/{333+i}.gph'
            self.new['files'][name] = dict(self.target, sha256=sha(bytes([i])),
                                          raw_sha256=sha(bytes([i, i])), raw_size=130_000_000,
                                          size=125_000_000 + (i == 0))
        self.report = compare(self.old,self.new)
        next((self.prior/'objects').iterdir()).unlink()
        self.assertIn('over 500 MB', self.report['reasons'])
        self.assertEqual(self.plan()[1]['payload_bytes'],500_000_001)
