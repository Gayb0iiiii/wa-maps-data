from hashlib import sha256
from pathlib import Path
from struct import pack_into
import tempfile
import unittest

from graph_build import compare_snapshots


def tile(timed=False):
    data = bytearray(352)
    data[16:21] = b'3.9.3'
    pack_into('<III', data, 96, 272, 304, 344)
    pack_into('<I', data, 224, len(data))
    for start, vias in ((272, 1), (304, 2)):
        pack_into('<QQQ', data, start, 42 | (int(timed) << 46), 123, vias << 16)
    return data


class NativeDifferenceTests(unittest.TestCase):
    def compare(self, pairs):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp)/'a', Path(tmp)/'b'
            a, b = {}, {}
            for folder, hashes, side in ((first, a, 0), (second, b, 1)):
                folder.mkdir()
                for path, pair in pairs.items():
                    raw = bytes(pair[side])
                    (folder/path).write_bytes(raw)
                    hashes[path] = sha256(raw[272:]).hexdigest()
            report = compare_snapshots(first, second, a, b)
            for path, (left, right) in pairs.items():
                self.assertEqual((first/path).read_bytes(), left)
                self.assertEqual((second/path).read_bytes(), right)
            return report

    def inspect(self, left, right):
        report = self.compare({'test.gph': (left, right)})
        self.assertEqual(report['exact'], 0)
        self.assertEqual(report['body_differences'], ['test.gph'])
        return report['body_diagnostics']['test.gph']['restriction_analysis']

    def test_counts_entire_header_population_even_beyond_samples(self):
        raw = tile()
        pairs = {}
        for i, offsets in enumerate([(), (94,), (95,), (94,95), (40,94), (88,95), (88,), (350,)]):
            other = raw.copy()
            for j in offsets:
                other[j] ^= 1
            pairs[str(i)] = raw, other
        result = self.compare(pairs)
        self.assertEqual(result['header_classes'], dict(equal=2, build_id_only=3, other=1,
                                                       checksum_and_build_id=1, checksum_only=1))
        self.assertEqual(result['exact'], 1)
        self.assertEqual(len(result['header_only_samples']), 3)

    def test_only_inactive_date_bits_still_fail_equality(self):
        a, b = tile(), tile()
        b[94] ^= 1
        b[88] ^= 1
        b[322] ^= 0xe0  # preserve the low five via-count bits
        b[323:325] = bytes([0xff, 0xff])
        analysis = self.inspect(a, b)
        self.assertEqual(analysis['classification'], 'inactive_datetime_only')
        self.assertEqual(analysis['records'], [dict(section='reverse', offset=304, timed=False,
                                                   fields=['dow','begin_mins','end_mins'])])
        self.assertEqual(analysis['changed_records'], 1)

    def test_active_conditionals_and_other_bits_are_not_inactive(self):
        for offset, bit, timed in ((322,5,True), (309,6,False), (309,5,False), (325,0,False),
                                   (321,0,False), (328,1,False), (351,0,False)):
            with self.subTest(offset=offset, timed=timed):
                a, b = tile(timed), tile(timed)
                b[290] ^= 0x20  # also an actual time bit in the forward section
                b[offset] ^= 1 << bit
                self.assertEqual(self.inspect(a,b)['classification'], 'other_or_active')

    def test_invalid_or_incompatible_layout_is_unclassified(self):
        for pos in (16, 96, 100, 104, 224, 322, None):
            with self.subTest(pos=pos):
                a, b = tile(), tile()
                b[291] ^= 2
                if pos is None:
                    b.pop()
                else:
                    b[pos] ^= 1  # includes via_count, sharing a byte with dow
                self.assertEqual(self.inspect(a,b)['classification'], 'unclassified')

    def test_four_byte_aligned_section_with_whole_records(self):
        # 1,402 verified starter tiles have section offsets at 4 mod 8.
        a = tile()
        a[272:272] = b'prev'
        pack_into('<III', a, 96, 276, 308, 348)
        pack_into('<I', a, 224, len(a))
        b = a.copy()
        b[326] ^= 0x20
        self.assertEqual(self.inspect(a,b)['classification'],'inactive_datetime_only')
        for data in (a,b):
            pack_into('<III', data, 96, 276, 312, 348)
        self.assertEqual(self.inspect(a,b)['classification'],'unclassified')
