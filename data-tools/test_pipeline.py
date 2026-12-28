"""Offline regression tests for change gates, body reuse and signing."""
import json
from pathlib import Path
import tempfile
import unittest
import gzip
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from unittest.mock import patch

import pipeline, runner, manifest, protocol


class NativeConfigTests(unittest.TestCase):
    def test_real_valhalla_config_uses_fresh_scratch_for_both_builds(self):
        # Exercise the installed pyvalhalla config resolver, including strict path
        # lookup. Only the costly tile-building executable is replaced here.
        from contextlib import chdir
        with tempfile.TemporaryDirectory() as root, chdir(root):
            work = Path(root).resolve()/'work'
            (work/'pack').mkdir(parents=True)
            configs = []
            zone = work/'zones.sqlite'
            with self.assertRaisesRegex(ValueError, 'missing routing timezones'):
                pipeline.graph_config(work/'pack', timezone=zone)
            zone.write_bytes(b'fixture')
            def configure(tiles):
                return pipeline.graph_config(tiles, timezone=zone)

            def execute(args, cwd):
                config = (cwd/'build.json').read_bytes()
                mjolnir = json.loads(config)['mjolnir']
                self.assertEqual(mjolnir['tile_extract'], '')
                self.assertEqual(mjolnir['timezone'], str(zone))
                tiles = Path(mjolnir['tile_dir'])
                self.assertEqual(tiles, work/'graph-build/pack/tiles')
                self.assertEqual(list(tiles.iterdir()), [])
                self.assertEqual(cwd, work/'graph-build')
                configs.append(config)
                (tiles/'fixture.gph').write_bytes(b'test output')

            first = pipeline.build_graph(work, work/'source.pbf', configure,
                                         work/'pack/tiles', execute)
            self.assertFalse(Path('pack').exists())
            decoy = Path('pack/tiles')
            decoy.mkdir(parents=True)
            (decoy/'keep').write_bytes(b'unrelated')
            pipeline.build_graph(work, work/'source.pbf', configure,
                                 work/'repeat', execute, expected_config=first)
            self.assertEqual(configs, [first, first])
            self.assertEqual(list(decoy.iterdir()), [decoy/'keep'])
            self.assertEqual((decoy/'keep').read_bytes(), b'unrelated')
            self.assertFalse((work/'graph-build').exists())
            for folder in [work/'pack/tiles', work/'repeat']:
                self.assertEqual((folder/'fixture.gph').read_bytes(), b'test output')


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.seed=Ed25519PrivateKey.generate()
        self.pin=self.seed.public_key().public_bytes_raw()
        self.feed=self.root/'feed'
        (self.feed/'objects').mkdir(parents=True)
        self.inv=dict(osm='2026-12-12',files={},graph={'dataset_id':'1','build_id':2})
        for name in ['atlas/index.json','atlas/overview.json','land/35-117.jsonl','search/35-117.jsonl',
                     'features/35-117.jsonl','overview/35-117.jsonl','tiles/0/001/423.gph',
                     'tiles/1/021/177.gph','tiles/2/000/316/546.gph']:
            self.add(name,name.encode())

    def add(self,name,raw):
        obj=gzip.compress(raw,compresslevel=5,mtime=0)
        key=protocol.sha(obj)
        (self.feed/'objects'/(key+'.gz')).write_bytes(obj)
        self.inv['files'][name]=dict(sha256=key,size=len(obj),raw_sha256=protocol.sha(raw),
                                    raw_size=len(raw),bounds=[117,-36,118,-35])

    def make(self,previous):
        dest=self.root/str(previous.get('sequence',0)+1)
        stats=manifest.assemble(self.inv,previous,dict(test=True),'f'*40,self.feed,dest,self.seed.sign,self.pin)
        c=protocol.channel((dest/'channel.json').read_bytes(),self.pin)
        return stats,protocol.manifest((dest/'manifest.json').read_bytes(),c,self.pin)

    def test_reuse_deletion_and_rollback_binding(self):
        stats,first=self.make({'files':{}})
        self.assertEqual(stats['new_objects'],9)
        self.assertFalse(runner.changes_allowed(pipeline.compare(first,self.inv)))
        self.add('features/35-117.jsonl',b'changed')
        del self.inv['files']['search/35-117.jsonl']
        self.add('search/35-118.jsonl',b'new')
        stats,second=self.make(first)
        self.assertEqual(stats['new_objects'],2)
        self.assertEqual(second['sequence'],2)
        self.assertNotIn('search/35-117.jsonl',second['files'])
        for key,row in first['files'].items():
            if key in second['files'] and key!='features/35-117.jsonl':
                self.assertEqual(row,second['files'][key])

    def test_metadata_auth_is_not_inherited_or_redirected(self):
        import os
        from unittest.mock import Mock
        responses=[Mock(status_code=200),Mock(status_code=200)]
        responses[0].json.return_value=dict(id=1495134299,full_name='Gayb0iiiii/wa-maps-data',
                                           visibility='public',archived=False)
        responses[1].json.return_value=[]
        with patch.dict(os.environ,{'WA_REPO_METADATA_TOKEN':'fixture'}), patch(
                'requests.Session.get',side_effect=responses) as get:
            base,prior=pipeline.previous()
            self.assertIsNone(prior)
            self.assertNotIn('WA_REPO_METADATA_TOKEN',os.environ)
            self.assertEqual(len(base['files']),4213)
            self.assertEqual(get.call_count,2)
            for call in get.call_args_list:
                self.assertTrue(call.args[0].startswith('https://api.github.com/repos/Gayb0iiiii/wa-maps-data'))
                self.assertFalse(call.kwargs['allow_redirects'])
                self.assertEqual(call.kwargs['headers']['Authorization'],'Bearer fixture')

    def test_gates(self):
        _,first=self.make({'files':{}})
        for k in self.inv['files']:
            self.add(k,b'new'+k.encode())
        with self.assertRaisesRegex(ValueError,'churn'):
            runner.changes_allowed(pipeline.compare(first,self.inv))
        with self.assertRaisesRegex(ValueError,'graph'):
            runner.changes_allowed({'reasons':['non-reproducible routing graph']})

    def test_exclusive_build_and_cleanup(self):
        cache=self.root/'cache'
        with pipeline.locked(cache) as temp:
            with self.assertRaises(BlockingIOError):
                with pipeline.locked(cache):self.fail('concurrent build')
        self.assertFalse(temp.exists())

    def test_seam_bounds_and_invalid_geometry(self):
        self.assertEqual(manifest.spatial(b'["A",-35.1,117.9,0]\n["B",-35.2,118.1,0]','search'),
                         [117.9,-35.2,118.1,-35.1])
        with self.assertRaises(ValueError):
            manifest.spatial(b'["A",-95,117.9,0]','search')
