import base64
import unittest
from change_plan import compare

def entry(raw, compressed, size=100, raw_size=1000, **kwargs):
    return dict(raw_sha256=raw, sha256=compressed, size=size, raw_size=raw_size, **kwargs)

class TransferTests(unittest.TestCase):
    def test_decimal_payload_ceiling_counts_unique_objects(self):
        old = {'files': {f'features/{i}.jsonl': entry(f'old{i}', f'a{i}') for i in range(30)}}
        new = {'files': dict(old['files'])}
        for i in range(4):
            new['files'][f'features/{i}.jsonl'] = entry(f'new{i}', f'b{i}', 125_000_000, 130_000_000)
        new['files']['features/4.jsonl'] = new['files']['features/0.jsonl']
        result = compare(old,new)
        self.assertEqual(result['payload_bytes'],500_000_000)
        self.assertEqual(result['reasons'],[])
        self.assertTrue(result['client_approval_required'])
        new['files']['features/1.jsonl']['size'] += 1
        self.assertEqual(compare(old,new)['reasons'],['over 500 MB'])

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
        hint = dict(prefix_b64=base64.b64encode(bytes(272)).decode(), body_sha256='f'*64)
        old = {'files': {name: entry('old', 'a', semantic_sha256='f'*64)}}
        new = {'files': {name: entry('new','b',26*1024**2, raw_size=1001, reuse_body=hint, semantic_sha256='f'*64)}}
        result = compare(old,new)
        self.assertEqual(result['payload_bytes'],26*1024**2)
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

    def test_malformed_reuse_never_reduces_payload(self):
        for path, body in [('tiles/0/001/333.gph', value)
                           for value in (None, '', False, 'body', 'G'*64, 'a'*63)] + [
                               ('tiles/x.json', 'a'*64), ('tiles/../333.gph', 'a'*64)]:
            with self.subTest(path=path, body=body):
                hint = dict(prefix_b64=base64.b64encode(bytes(272)).decode(), body_sha256=body)
                fields = {} if body is None else dict(semantic_sha256=body)
                old = {'files': {path: entry('old','a', **fields)}}
                new = {'files': {path: entry('new','b',26*1024**2, reuse_body=hint, **fields)}}
                result = compare(old,new)
                self.assertEqual(result['payload_bytes'],26*1024**2)
                self.assertNotIn('over 500 MB',result['reasons'])
                self.assertEqual(result['local_tiles'],0)

    def test_conflicting_compressed_metadata_cannot_be_deduplicated(self):
        for conflict in [entry('other','code'), entry('same','code',101)]:
            a = {'files': {'atlas/index.json': entry('same','code')}}
            b = {'files': {'atlas/overview.json': conflict}}
            with self.assertRaisesRegex(ValueError,'conflicting object'):
                compare(a,b)

    def test_reconstruction_matches_client_and_falls_back_on_byte_mismatch(self):
        import gzip
        import hashlib
        from pathlib import Path
        import sys
        import tempfile
        self.addCleanup(setattr, sys, 'path', sys.path.copy())
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'client'))
        from update import local_tile

        def sha(data):
            return hashlib.sha256(data).hexdigest()

        def record(data):
            obj = gzip.compress(data, compresslevel=5, mtime=0)
            return entry(sha(data),sha(obj),len(obj),len(data),semantic_sha256=sha(data[272:]),
                         reuse_body=dict(prefix_b64=base64.b64encode(data[:272]).decode(),
                                         body_sha256=sha(data[272:])))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = 'tiles/2/000/335/263.gph'
            before, after = b'a'*272+b'body', b'b'*272+b'body'
            for name, data in [('old',before), ('new',after)]:
                f = root/name/path
                f.parent.mkdir(parents=True)
                f.write_bytes(data)
            old = {'files': {path:record(before)}}
            for change in ['valid','prefix','compressed','raw','body']:
                with self.subTest(change=change):
                    candidate = record(after)
                    if change == 'prefix':
                        candidate['reuse_body']['prefix_b64'] = base64.b64encode(b'x'*272).decode()
                    elif change == 'compressed':
                        candidate['sha256'] = 'c'*64
                    elif change == 'raw':
                        candidate['raw_sha256'] = 'd'*64
                    elif change == 'body':
                        candidate['reuse_body']['body_sha256'] = 'e'*64
                    result = compare(old, {'files': {path:candidate}}, pack=root/'new')
                    obj = local_tile(root,path,candidate,[(root/'old',old['files'])])
                    self.assertEqual(obj is not None,change=='valid')
                    self.assertEqual(result['payload_bytes'],0 if obj else candidate['size'])
                    self.assertEqual(result['fallback_payload_by_layer'],{'tiles':candidate['size']})
                    self.assertEqual(result['fallback_payload_bytes'],candidate['size'])
                    self.assertEqual(result['unique_target_bytes'],candidate['size'])
                    self.assertEqual(result['client_approval_required'],not bool(obj))


class AtlasMigrationTests(unittest.TestCase):
    def test_exact_starter_pair_only_and_other_gates_still_apply(self):
        from unittest.mock import patch
        import change_plan as plan
        a = {f'atlas/{i}.json': entry(f'old{i}', f'a{i}') for i in range(274)}
        b = a | {f'atlas/{i}.json': entry(f'new{i}', f'b{i}') for i in range(201)}
        with patch.object(plan, 'STARTER_ATLAS', plan.atlas_digest(a)), \
             patch.object(plan, 'MIGRATED_ATLAS', plan.atlas_digest(b)):
            result = compare(dict(files=a),dict(files=b))
            self.assertTrue(result['atlas_migration'])
            self.assertEqual(result['reasons'], ['statewide component churn'])
            self.assertEqual(result['payload_bytes'], 20100)
            for old, new in [
                (dict(files=a, sequence=1), b),
                (dict(files=a), b | {'atlas/0.json': entry('other','z')}),
                (dict(files=a | {'atlas/0.json': entry('other','z')}), b)
            ]:
                blocked = compare(old,dict(files=new))
                self.assertFalse(blocked['atlas_migration'])
                self.assertIn('atlas churn', blocked['reasons'])
