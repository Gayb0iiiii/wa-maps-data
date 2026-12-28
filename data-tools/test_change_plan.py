import base64
import unittest
from change_plan import compare

def entry(raw, compressed, size=100, raw_size=1000, **kwargs):
    return dict(raw_sha256=raw, sha256=compressed, size=size, raw_size=raw_size, **kwargs)

class TransferTests(unittest.TestCase):
    def test_starter_requires_exact_compressed_object(self):
        old = {'files': {'atlas/index.json': entry('raw', 'old')}}
        new = {'files': {'atlas/index.json': entry('raw', 'new', 101)}}
        result = compare(old, new)
        self.assertEqual(result['payload_bytes'], 101)
        self.assertEqual(result['skipped_files'], 0)
        self.assertEqual(result['payload_by_layer'], {'atlas': 101})
        self.assertEqual(result['changed'], [])
        old['files']['atlas/index.json']['url'] = 'immutable'
        self.assertEqual(compare(old, new)['payload_bytes'], 0)

    def test_wrong_size_body_cannot_avoid_gate(self):
        name = 'tiles/0/001/333.gph'
        hint = dict(prefix_b64=base64.b64encode(bytes(272)).decode(), body_sha256='body')
        old = {'files': {name: entry('old', 'a', semantic_sha256='body')}}
        new = {'files': {name: entry('new','b',26*1024**2, raw_size=1001, reuse_body=hint, semantic_sha256='body')}}
        result = compare(old,new)
        self.assertIn('over 25 MiB', result['reasons'])
        self.assertEqual(result['local_tiles'], 0)
        new['files'][name]['raw_size'] = 1000
        result = compare(old,new)
        self.assertEqual(result['local_tiles'], 1)
        self.assertEqual(result['payload_bytes'], 0)
        self.assertEqual(result['fallback_payload_bytes'], 26*1024**2)

    def test_dedup_and_layer_churn_still_hold(self):
        old = {'files': {f'atlas/{i}.json': entry(str(i),str(i)) for i in range(20)}}
        new = {'files': dict(old['files'])}
        for i in range(6):
            new['files'][f'atlas/{i}.json'] = entry('changed','shared',123)
        result = compare(old,new)
        self.assertEqual(result['objects'],1)
        self.assertEqual(result['payload_bytes'],123)
        self.assertEqual(result['skipped_files'],14)
        self.assertIn('atlas churn',result['reasons'])
        self.assertIn('statewide component churn',result['reasons'])
        self.assertEqual(len(result['component_diagnostics']),6)
