import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import atlas_identity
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

    def test_new_native_ids_survive_metadata_only_changes(self):
        ids = [('NR', 'rdsbnm-vNLr-p49'), ('OV', '054cc588-7e9d-473b-a69f-b1687620d153'),
               ('PAVE', '20'), ('GA_EXTRA', '20'), ('MRWA', '20')]
        self.prior_groups([self.old_group],
                          [['anchor', src, uid, '', 0, 'shape'] for src, uid in ids])
        group = dict(self.old_group, id='current')
        rows = [['current', src, uid, 'caution', 3, 'new'] for src, uid in ids]
        stabilize({'group': group}, {'35-117': rows}, self.prior)
        self.assertEqual(rows, [['anchor', src, uid, 'caution', 3, 'new'] for src, uid in ids])
        for source, uid in [('NR', '20'), ('OV', 'not-a-uuid'), ('GA_EXTRA', 20), ('X', '20')]:
            with self.assertRaises(ValueError):
                stabilize({'group': dict(self.old_group)},
                          {'35-117': [['anchor', source, uid, '', 0, 'shape']]}, self.prior)

    def test_baseline_wrong_hash_or_extra_file_rejected(self):
        p=self.prior/'35-117.json'
        p.write_bytes(p.read_bytes().replace(b'private',b'public!'))
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            verified_atlas(self.prior,self.files)
        (self.prior/'extra.json').touch()
        with self.assertRaisesRegex(ValueError,'file set mismatch'):
            verified_atlas(self.prior,self.files)

    def prior_groups(self, groups, rows):
        idx = {'groups': groups, 'tiles': {'35-117': []}}
        (self.prior/'index.json').write_text(json.dumps(idx))
        (self.prior/'35-117.json').write_text(json.dumps(rows))

    def test_bare_name_collision_cannot_recycle_a_split_or_merged_id(self):
        second = ['anchor', 'OSM', '21', '', 0, 'second']
        self.prior_groups([self.old_group], [self.old_row, second])
        for candidate in (['20'], ['20', '21', '22'], ['99']):
            with self.subTest(candidate=candidate):
                group = dict(self.old_group)
                rows = [['anchor', 'OSM', uid, '', 0, 'current'] for uid in candidate]
                stabilize({'track': group}, {'35-117': rows}, self.prior)
                self.assertNotEqual(group['id'], 'anchor')
                self.assertEqual({row[0] for row in rows}, {group['id']})

    def test_same_id_with_changed_title_or_source_cannot_inherit(self):
        for title, source in [('Other Track', 'OSM'), ('Sample Track', 'GA')]:
            group = dict(self.old_group, n=title)
            row = ['anchor', source, '20', '', 0, 'geometry']
            stabilize({'track': group}, {'35-117': [row]}, self.prior)
            self.assertNotEqual(row[0], 'anchor')

    def test_new_geometry_restrictions_and_aliases_survive_identity_match(self):
        group = dict(self.old_group, id='suffix', evidence=[{'id': '20', 'tag': 'old_name'}])
        row = ['suffix', 'OSM', '20', 'access no', 2, 'changed']
        stabilize({'track': group}, {'35-117': [row]}, self.prior)
        self.assertEqual(row, ['anchor', 'OSM', '20', 'access no', 2, 'changed'])
        self.assertEqual(group['evidence'], [{'id': '20', 'tag': 'old_name'}])

    def test_exact_disconnected_ga_parts_match_even_if_default_ids_are_swapped(self):
        groups = [dict(self.old_group, id=k) for k in ('left', 'right')]
        old = [[k, 'GA', '99', 'unknown', 0, k+'-shape'] for k in ('left', 'right')]
        self.prior_groups(groups, old)
        new = [['left', 'GA', '99', 'edited', 2, 'right-shape'],
               ['right', 'GA', '99', '', 0, 'left-shape']]
        stabilize({'a': groups[0], 'b': groups[1]}, {'35-117': new}, self.prior)
        self.assertEqual([row[0] for row in new], ['right', 'left'])
        self.assertEqual(new[0][3:5], ['edited', 2])

    def test_single_ga_id_split_across_two_groups_does_not_inherit(self):
        old = [['anchor', 'GA', '20', '', 0, s] for s in ('first', 'second')]
        self.prior_groups([self.old_group], old)
        groups = [dict(self.old_group, id=k) for k in ('anchor', 'other')]
        old[1][0] = 'other'
        stabilize({'a': groups[0], 'b': groups[1]}, {'35-117': old}, self.prior)
        self.assertNotIn('anchor', [row[0] for row in old])

    def test_guide_only_identity_never_moves_to_geometry(self):
        guide = dict(self.old_group, guide='test-slug')
        self.prior_groups([guide], [])
        groups = {'road': dict(self.old_group), 'ref': dict(guide, id='guide')}
        row = list(self.old_row)
        stabilize(groups, {'35-117': [row]}, self.prior)
        self.assertNotEqual(row[0], 'anchor')
        self.assertEqual(groups['ref']['id'], 'anchor')

    def test_unnamed_bucket_does_not_rekey_distant_cells_on_population_edit(self):
        gid = hashlib.sha256(b'@Town').hexdigest()[:12]
        group = dict(id=gid, n='Unnamed near Town', area=['Town'], u=True)
        keeper = [gid, 'OSM', '21', 'restricted', 2, 'remote']
        local = [gid, 'OSM', '22', '', 0, 'local']
        for before, after in (([keeper], [local]), ([keeper, local], [])):
            self.prior_groups([group], before)
            cells = {'35-117': [keeper.copy()], '35-118': [r.copy() for r in after]}
            stabilize({'@Town': group.copy()}, cells, self.prior)
            self.assertEqual(cells['35-117'], [keeper])
            self.assertEqual(cells['35-118'], after)
        # A completely unrelated population cannot take over even a valid town key.
        self.prior_groups([group], [keeper])
        rows = [local.copy()]
        stabilize({'@Town': group.copy()}, {'35-118': rows}, self.prior)
        self.assertNotEqual(rows[0][0], gid)

    def test_gruyere_25_cell_key_survives_single_local_addition(self):
        area = 'Gruyere Mine Village'
        gid = '812752d672c8'
        self.assertEqual(hashlib.sha256(('@'+area).encode()).hexdigest()[:12],gid)
        group = dict(id=gid, n='Unnamed near '+area, area=[area], u=True)
        # Synthetic five-by-five footprint using the real starter town key.
        cells = {f'{s}-{e}':[[gid, 'OSM', f'{s}{e}', 'access private', 2, 'line']]
                 for s in range(25,30) for e in range(123,128)}
        (self.prior/'35-117.json').unlink()  # Replace the one-cell setUp fixture.
        idx = {'groups':[group], 'tiles':{k:[] for k in cells}}
        (self.prior/'index.json').write_text(json.dumps(idx))
        for k, rows in cells.items():
            (self.prior/(k+'.json')).write_text(json.dumps(rows))
        cells['25-123'].append([gid,'OSM','99999','access no',2,'addition'])
        stabilize({'@'+area:group}, cells, self.prior)
        changed = [k for k,v in cells.items()
                   if json.dumps(v) != (self.prior/(k+'.json')).read_text()]
        self.assertEqual(changed, ['25-123'])
        self.assertEqual(group['id'],gid)

    def test_unnamed_to_named_split_cannot_keep_the_old_group_id(self):
        gid = hashlib.sha256(b'@Town').hexdigest()[:12]
        group = dict(id=gid, n='Unnamed near Town', area=['Town'], u=True)
        rows = [[gid, 'OSM', uid, '', 0, 'shape-'+uid] for uid in ('21', '22')]
        self.prior_groups([group], rows)
        rows[1][0] = 'named'
        groups = {'@Town': group, 'named': dict(self.old_group, id='named')}
        stabilize(groups, {'35-117': rows}, self.prior)
        self.assertNotIn(gid, [row[0] for row in rows])

    def test_town_mixed_deletion_and_addition_is_not_a_pure_edit(self):
        gid = hashlib.sha256(b'@Town').hexdigest()[:12]
        group = dict(id=gid, n='Unnamed near Town', area=['Town'], u=True)
        keeper = [gid, 'OSM', '21', 'access private', 2, 'kept']
        self.prior_groups([group], [keeper, [gid, 'OSM', '22', '', 0, 'removed']])
        rows = [keeper.copy(), [gid, 'OSM', '23', 'access no', 2, 'added']]
        stabilize({'@Town': group}, {'35-117': rows}, self.prior)
        self.assertNotEqual(group['id'], gid)
        self.assertEqual({r[0] for r in rows}, {group['id']})
        self.assertEqual(rows[0][1:], keeper[1:])

    def test_town_population_edit_does_not_hide_multipart_movement(self):
        gid = hashlib.sha256(b'@Town').hexdigest()[:12]
        other = hashlib.sha256(b'@Other').hexdigest()[:12]
        town = dict(id=gid, n='Unnamed near Town', area=['Town'], u=True)
        neighbour = dict(id=other, n='Unnamed near Other', area=['Other'], u=True)
        keeper = [gid, 'OSM', '21', 'access private', 2, 'remote']
        local = [gid, 'OSM', '22', '', 0, 'local']
        first = [gid, 'GA', '99', 'reference', 0, 'first']
        second = [gid, 'GA', '99', 'reference', 0, 'second']
        whole = [first, second]
        split = [first, [other, *second[1:]]]
        swapped = [second, [other, *first[1:]]]
        for label, before, after, keep_id in (
                ('split', whole, split, False), ('merge', split, whole, False),
                ('swap', split, swapped, False), ('unchanged', split, split, True)):
            with self.subTest(label=label):
                self.prior_groups([town, neighbour] if before == split else [town],
                                  [keeper, *before])
                groups = {'@Town': town.copy()}
                if after != whole:
                    groups['@Other'] = neighbour.copy()
                rows = [r.copy() for r in [keeper, local, *after]]
                stabilize(groups, {'35-117': rows}, self.prior)
                self.assertEqual(groups['@Town']['id'] == gid, keep_id)
                self.assertEqual(rows[0][0], groups['@Town']['id'])
                self.assertEqual([r[1:] for r in rows], [r[1:] for r in [keeper, local, *after]])

    def test_changed_guide_slug_does_not_recycle_prior_or_reserved_ids(self):
        first_salt = hashlib.sha256(b'atlas:anchor:0').hexdigest()[:12]
        second_salt = hashlib.sha256(b'atlas:anchor:1').hexdigest()[:12]
        self.prior_groups([dict(self.old_group, guide='old'),
                           dict(self.old_group, id=first_salt, guide='retired')], [])
        for reverse in (False, True):
            a = dict(self.old_group, guide='replacement')
            b = dict(self.old_group, id=second_salt, guide='new')
            groups = {'a': a, 'b': b} if not reverse else {'b': b, 'a': a}
            stabilize(groups, {'35-117': []}, self.prior)
            self.assertEqual(a['id'], hashlib.sha256(b'atlas:anchor:2').hexdigest()[:12])
            self.assertEqual(b['id'], second_salt)

    def test_duplicate_group_or_dangling_row_rejected_before_assignment(self):
        for groups in ({'one': dict(self.old_group), 'two': dict(self.old_group)},
                       {'one': dict(self.old_group, id='other')}):
            row = list(self.old_row)
            with self.assertRaises(ValueError):
                stabilize(groups, {'35-117': [row]}, self.prior)
            self.assertEqual(row, self.old_row)

    def test_overview_keeps_verified_draw_order_only_for_identical_typed_rows(self):
        old = {'roads': [['track', 'b'], ['track', 'a'], ['track', 'b']],
               'places': [['Z', -35, 117, 7], ['A', -34, 116, 6]]}
        (self.prior/'overview.json').write_text(json.dumps(old))
        candidate = {k: sorted(v) for k, v in old.items()}
        self.assertEqual(atlas_identity.overview_order(candidate, self.prior), old)
        self.assertEqual(atlas_identity.overview_order(candidate, None), candidate)
        for changed in (dict(candidate, roads=candidate['roads'][:-1]),
                        dict(candidate, roads=[['track', 'c'], *candidate['roads'][1:]]),
                        dict(candidate, places=[['A', -34.0, 116, 6], candidate['places'][1]])):
            self.assertIs(atlas_identity.overview_order(changed, self.prior), changed)
