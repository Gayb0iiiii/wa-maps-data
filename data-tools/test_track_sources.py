"""Offline checks of track source watermarks, independent of downloaded files."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

import atlas_archive
import manifest
from protocol import Refused, parse, sha
from transfer_fixture import TransferFixture


def rehash(extra):
    values = {code: [row[field] for field in ('sha256', 'edition', 'revision', 'objects')]
              for code, row in extra['sources'].items()}
    extra['sha256'] = sha(json.dumps(values, sort_keys=True).encode())
    return extra


def supplement():
    pins = json.loads((Path(__file__).resolve().parents[1]/'track-library/snapshot.json').read_bytes())
    stamp = '2026-12-29T00:00:00+00:00'
    records = {}
    for code, revision, count in (
            ('NR', 1797481136546, 203014), ('OV', 0, 32), ('WD', 0, 2),
            ('GA_EXTRA', 0, 10031), ('PAVE', 1798045369000, 241), ('MRWA', 1798492660808, 190163)):
        row = dict(sha256=pins[code], edition='Reviewed', revision=revision,
                   retrieved=stamp, stale=False, objects=count)
        if code in ('WD', 'OV'):
            row['pinned'] = True
        records[code] = row
    return rehash(dict(retrieved=stamp, stale=False, sources=records))


class TrackSourceTests(unittest.TestCase):
    def test_public_refresh_and_legacy(self):
        current = supplement()
        manifest.check_track_sources({}, current)
        manifest.check_track_sources({}, None)
        with self.assertRaisesRegex(Refused, 'missing track'):
            manifest.check_track_sources({'sources': {'tracks': current}}, None)
        current['archive'] = {'sha256': '3'*64, 'size': 123}
        report = dict(sources=dict(osm=dict(timestamp='', sequence=1, sha256='a'*64),
                                   ga={}, tracks=current))
        signed = manifest.watermarks(report)['tracks']
        self.assertEqual(signed, {k:v for k,v in current.items() if k != 'retrieved'})
        manifest.check_track_sources({}, signed, signed=True)
        for field, bad in [('size', True), ('size', 48_000_001), ('sha256', 'Z'*64), ('foo', 1)]:
            with self.subTest(field=field), self.assertRaises(Refused):
                candidate = copy.deepcopy(signed)
                candidate['archive'][field] = bad
                manifest.check_track_sources({}, candidate, signed=True)
        with self.assertRaises(Refused):
            manifest.check_track_sources({}, supplement(), signed=True)

    def test_strict_shape_clock_hash_and_stale_markers(self):
        for field, bad in [('revision', True), ('revision', 10**16), ('objects', 0),
                           ('edition', ''), ('stale', 0), ('pinned', True),
                           ('retrieved', '2026-12-29'), ('retrieved', '2099-01-01T00:00:00Z'),
                           ('sha256', '1'*64), ('sha256', 'z'*64)]:
            with self.subTest(field=field), self.assertRaises(Refused):
                current = supplement()
                current['sources']['MRWA'][field] = bad
                manifest.check_track_sources({}, rehash(current))
        for change in (lambda v: v.update(stale=True), lambda v: v.update(sha256='0'*64),
                       lambda v: v['sources'].pop('MRWA'),
                       lambda v: v['sources']['OV'].pop('pinned'),
                       lambda v: v['sources']['WD'].update(sha256='b'*64),
                       lambda v: v['sources']['WD'].update(stale=True),
                       lambda v: v['sources']['GA_EXTRA'].update(revision=1)):
            value = supplement()
            change(value)
            with self.assertRaises(Refused):
                manifest.check_track_sources({}, value)

    def test_revision_retrieval_and_content_rollback(self):
        first = supplement()
        row = first['sources']['NR']
        row.update(revision=row['revision'] + 50, sha256='e'*64)
        old = dict(sources=dict(tracks=rehash(first)))
        for field, invalid in [('revision',row['revision']-1), ('sha256','f'*64),
                               ('objects',row['objects']+1), ('retrieved','2026-12-28T23:59:59Z')]:
            updated = copy.deepcopy(first)
            updated['sources']['NR'][field] = invalid
            if field == 'retrieved':
                updated['stale'] = updated['sources']['NR']['stale'] = True
            with self.subTest(field=field), self.assertRaisesRegex(Refused, 'rollback|conflict'):
                manifest.check_track_sources(old, rehash(updated))
        next_record = copy.deepcopy(first)
        next_record['sources']['NR'].update(revision=row['revision']+1, sha256='1'*64)
        manifest.check_track_sources(old, rehash(next_record))
        next_record['stale'] = next_record['sources']['PAVE']['stale'] = True
        manifest.check_track_sources(old, next_record)


class LocalAssemblyTests(TransferFixture, unittest.TestCase):
    def test_reuses_prior_objects_but_checks_archive_before_signing(self):
        first = self.root/'first'
        manifest.assemble(self.inv, {'files': {}}, {'test': True}, '0'*40, self.feed, first,
                          self.seed.sign, self.pin)
        old = parse((first/'manifest.json').read_bytes())['signed']
        self.add('atlas/35-117.json', b'[]')
        extra = supplement()
        extra.pop('retrieved')
        expected = atlas_archive.build(self.feed/'objects', self.inv['files'], self.root/'atlas.zip')
        extra['archive'] = dict(expected, size=1)
        sign = Mock(side_effect=self.seed.sign)
        args = (self.inv, old, {'tracks':extra}, 'a'*40, self.feed)
        with self.assertRaisesRegex(Refused, 'atlas archive'):
            manifest.assemble(*args, self.root/'reject', sign, self.pin)
        sign.assert_not_called()
        extra['archive'] = expected
        result = manifest.assemble(*args, self.root/'successor', sign, self.pin)
        self.assertEqual(result['new_objects'], 1)
        self.assertEqual(sign.call_count, 2)
