import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from atlas_identity import stabilize, verified_atlas

class AtlasIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prior=Path(tmp.name)
        self.old_group={'id':'anchor','n':'Sample Track','u':False}
        self.old_row=['anchor','OSM','20','access private',2,'geometry']
        (self.prior/'index.json').write_text(json.dumps({'groups':[self.old_group],'tiles':{'35-117':[]}}))
        (self.prior/'35-117.json').write_text(json.dumps([self.old_row]))
        (self.prior/'overview.json').write_text('{}')
        self.files={'atlas/'+p.name:dict(raw_size=p.stat().st_size,raw_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                    for p in self.prior.iterdir()}

    def test_disconnected_lower_id_keeps_remote_row(self):
        groups={'new':dict(self.old_group), 'remote':dict(self.old_group,id='suffix')}
        chunks={'35-117':[list(self.old_row)],'35-118':[['anchor','OSM','10','',0,'new geometry']]}
        chunks['35-117'][0][0]='suffix'
        stabilize(groups,chunks,verified_atlas(self.prior,self.files))
        self.assertEqual(chunks['35-117'][0],self.old_row)
        self.assertNotEqual(groups['new']['id'],groups['remote']['id'])
        self.assertEqual(chunks['35-118'][0][0],groups['new']['id'])

    def test_ambiguous_membership_does_not_inherit(self):
        groups={'a':dict(self.old_group,id='a'), 'b':dict(self.old_group,id='b')}
        chunks={'35-117':[['a','OSM','20','',0,'one'],['b','OSM','20','',0,'two']]}
        stabilize(groups,chunks,self.prior)
        self.assertEqual([v['id'] for v in groups.values()],['a','b'])

    def test_baseline_wrong_hash_or_extra_file_rejected(self):
        p=self.prior/'35-117.json'
        p.write_bytes(p.read_bytes().replace(b'private',b'public!'))
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            verified_atlas(self.prior,self.files)
        (self.prior/'extra.json').touch()
        with self.assertRaisesRegex(ValueError,'file set mismatch'):
            verified_atlas(self.prior,self.files)
