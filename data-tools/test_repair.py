from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import change_plan as plan
from graph_build import native_executor


class AtlasMigrationTests(unittest.TestCase):
    def setUp(self):
        self.old = json.loads((Path(__file__).resolve().parents[1]/'baseline-inventory.json').read_bytes())
        self.files = self.old['files']
        self.assertEqual(plan.atlas_digest(self.files), plan.STARTER_ATLAS)
        self.paths = sorted(k for k in self.files if k.startswith('atlas/'))
        self.target = dict(self.files)
        for k in self.paths[:201]:
            self.target[k] = dict(self.files[k], raw_sha256='raw'+k, sha256='gzip'+k)
        # Substitute only the target fingerprint for this synthetic migration.
        pin = patch.object(plan, 'MIGRATED_ATLAS', plan.atlas_digest(self.target))
        pin.start()
        self.addCleanup(pin.stop)

    def test_migration_still_counts_every_object_and_requires_consent(self):
        self.target[self.paths[0]]['size'] = 70_000_000
        report = plan.compare(self.old, dict(files=self.target))
        self.assertTrue(report['atlas_migration'])
        self.assertEqual(report['by_layer'], {'atlas': 201})
        self.assertEqual(report['reasons'], [])
        self.assertEqual(report['payload_bytes'], sum(self.target[k]['size'] for k in self.paths[:201]))
        self.assertTrue(report['client_approval_required'])
        self.target[self.paths[0]]['size'] = 500_000_000
        self.assertIn('over 500 MB', plan.compare(self.old, dict(files=self.target))['reasons'])
        subset = lambda files: dict(files={k: files[k] for k in self.paths})
        self.assertIn('statewide component churn', plan.compare(subset(self.files), subset(self.target))['reasons'])

    def test_mutations_deletion_rename_and_signed_successor_hold(self):
        k = self.paths[0]
        changed = dict(self.target)
        changed[k] = dict(changed[k], raw_sha256='unexpected', sha256='different')
        previous = dict(self.files)
        previous[k] = dict(previous[k], raw_sha256='unknown', sha256='untrusted')
        deleted = dict(self.target)
        entry = deleted.pop(k)
        for old, new in [(self.old, changed), (dict(files=previous), self.target),
                         (self.old, deleted), (self.old, {**deleted, 'atlas/extra.json': entry}),
                         (dict(self.old, sequence=1), self.target)]:
            report = plan.compare(old, dict(files=new))
            self.assertFalse(report['atlas_migration'])
            self.assertIn('atlas churn', report['reasons'])

    def test_normal_limit_is_still_68(self):
        for count in (68, 69):
            new = dict(self.files)
            new.update({k: self.target[k] for k in self.paths[:count]})
            self.assertEqual('atlas churn' in plan.compare(self.old, dict(files=new))['reasons'], count == 69)


class NativeWriterTests(unittest.TestCase):
    def test_no_path_fallback_or_binary_change_between_runs(self):
        execute = Mock()
        args = ['valhalla_build_tiles', '-j', '1']
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            exe = Path(tmp).resolve()/'writer'
            exe.write_bytes(b'tested')
            exe.chmod(0o700)
            link = exe.with_name('link')
            link.symlink_to(exe)
            digest = sha256(b'tested').hexdigest()
            for path, expected in [('', ''), ('writer', digest), (str(link), digest), (str(exe), '')]:
                os.environ.update(WA_TILE_BUILDER=path, WA_TILE_BUILDER_SHA256=expected)
                with self.assertRaisesRegex(ValueError, 'tile builder'):
                    native_executor(execute)(args, tmp)
            execute.assert_not_called()
            os.environ.update(WA_TILE_BUILDER=str(exe), WA_TILE_BUILDER_SHA256=digest)
            run = native_executor(execute)
            run(args, tmp)
            exe.write_bytes(b'changed')
            os.environ['WA_TILE_BUILDER_SHA256'] = sha256(b'changed').hexdigest()
            with self.assertRaisesRegex(ValueError, 'tile builder'):
                run(args, tmp)
            execute.assert_called_once_with([exe, '-j', '1'], tmp)
