"""Compare the no-key projection to the bytes emitted by the real assembler."""
import copy
import random
import unittest

import manifest
import object_delta
import pipeline
import protocol
import test_pipeline


class TransferBudget(unittest.TestCase):
    setUp = test_pipeline.PipelineTests.setUp
    add = test_pipeline.PipelineTests.add

    def budget(self, old):
        report = pipeline.compare(old, self.inv)
        recipes, stats = object_delta.prepare(old, self.inv, report, self.feed, self.feed)
        report.update(delta_projection=stats, sources={
            'osm': dict(timestamp='2026-12-12T00:00:00Z', sequence=264, sha256='f'*64),
            'ga': dict(sha256='a'*64, survey_date=None, retrieved='2026-12-14T12:01:02Z')})
        manifest.account_transfer(self.inv, old, report, recipes)
        return report

    def test_real_envelopes_patch_and_reused_immutable_urls(self):
        key = 'features/35-117.jsonl'
        value = random.Random(9).randbytes(48000)
        self.add(key, value)
        initial = self.root/'first'
        manifest.assemble(self.inv, {'files':{}}, {'test':True}, '0'*40, self.feed,
                          initial, self.seed.sign, self.pin)
        old = protocol.parse((initial/'manifest.json').read_bytes())['signed']
        self.add(key, b'edited'+value[6:])
        report = self.budget(old)
        self.assertEqual(report['reasons'], [])
        self.assertEqual(report['delta_projection']['patches'], 1)
        out = self.root/'next'
        body = manifest.plan(self.inv, old, manifest.watermarks(report), 'f'*40, self.feed,
                             out, donors=self.feed, expected_deltas=report['delta_projection'])
        body.update(previous_channel_sha256=protocol.sha((initial/'channel.json').read_bytes()),
                    audit_sha256=protocol.sha(protocol.canonical(report)))
        manifest.seal(body, out, self.seed.sign, self.pin)
        plan = report['transfer']
        m = (out/'manifest.json').stat().st_size
        c = (out/'channel.json').stat().st_size
        self.assertEqual((plan['manifest_bytes'], plan['channel_bytes']), (m,c))
        self.assertEqual(plan['delta_bytes'], m+c+report['delta_projection']['patch_bytes'])
        self.assertEqual(plan['ordinary_bytes'], m+c+self.inv['files'][key]['size'])
        self.assertEqual(plan['fallback_bytes'], plan['ordinary_bytes'])
        self.assertEqual(plan['empty_cache_bytes'], m+c+report['unique_target_bytes'])
        self.assertLess(plan['delta_bytes'], plan['ordinary_bytes'])

    def test_no_change_has_no_new_download(self):
        old = copy.deepcopy(self.inv)
        report = self.budget(old)
        self.assertIsNone(report['transfer'])
        self.assertFalse(report['reasons'])

    def test_exact_limit_one_over_and_metadata_caps(self):
        old = copy.deepcopy(self.inv)
        self.add('search/35-117.jsonl', b'new')
        report = self.budget(old)
        plan = report['transfer']
        overhead = plan['manifest_bytes']+plan['channel_bytes']
        for n, held in [(500_000_000,False),(500_000_001,True)]:
            report['payload_bytes'] = n-overhead
            report['fallback_payload_bytes'] = n-overhead
            report['reasons'] = ['other hold']
            manifest.account_transfer(self.inv, old, report, {})
            self.assertEqual(report['transfer']['ordinary_bytes'],n)
            self.assertIn('other hold', report['reasons'])
            self.assertEqual('over 500 MB including metadata' in report['reasons'],held)
        report['sources']['ga']['retrieved'] = 'x'*65536
        manifest.account_transfer(self.inv,old,report,{})
        self.assertIn('oversized channel', report['reasons'])
        self.inv['graph']['extra'] = 'x'*(8*protocol.MIB)
        manifest.account_transfer(self.inv,old,report,{})
        self.assertIn('oversized manifest', report['reasons'])
