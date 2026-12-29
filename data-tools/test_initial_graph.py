from pathlib import Path
from unittest.mock import patch
import json
import unittest
import initial_graph as gate
from change_plan import compare


def starter():
    root = Path(__file__).resolve().parents[1]
    old = json.loads((root/'baseline-inventory.json').read_bytes())
    for name, digest in json.loads((root/'history/baseline-tile-bodies.json').read_bytes()).items():
        old['files']['tiles/'+name]['semantic_sha256'] = digest
    return old


class InitialGraphTest(unittest.TestCase):
    def test_rebuild_inventory_from_reordered_rows(self):
        old = starter()
        old['files'] = dict(reversed(list(old['files'].items())))
        self.assertEqual(gate.inventory_digest(old), 'f633e73b2691b4db1817053f57cf28cc4c77c95c2fc4bdab98b8b488a2752715')

    def test_pair(self):
        old = starter()
        new = starter()
        keys = [k for k in new['files'] if k.startswith('tiles/')]
        for k in keys:
            new['files'][k].update(sha256='gz'+k, raw_sha256='raw'+k)
        self.assertFalse(gate.matches(old,new))
        with patch.object(gate,'TARGET',gate.inventory_digest(new)):
            self.assertTrue(gate.matches(old,new))
            self.assertFalse(gate.matches(dict(old,sequence=1),new))
            self.assertFalse(gate.matches(old,dict(new,sequence=2)))
            self.assertFalse(gate.matches(dict(old,osm='other'),new))
            self.assertFalse(gate.matches(old,dict(new,osm='other')))
            for field in ('sha256','raw_sha256','size','raw_size'):
                with patch.dict(new['files'][keys[1]], {field:'other'}):
                    self.assertFalse(gate.matches(old,new))
            del new['files'][keys[-1]]
            self.assertFalse(gate.matches(old,new))

    def test_full_accounting_and_no_general_exception(self):
        import change_plan as plan
        old = starter()
        new = starter()
        atlas = [k for k in new['files'] if k.startswith('atlas/')][:201]
        tiles = [k for k in new['files'] if k.startswith('tiles/')]
        for k in atlas+tiles:
            new['files'][k].update(sha256='gz'+k, raw_sha256='raw'+k)
        expected = {'atlas':201, 'tiles':len(tiles)}
        with patch.object(plan,'MIGRATED_ATLAS',plan.atlas_digest(new['files'])), \
             patch.object(gate,'COUNTS',expected), patch.object(gate,'TARGET',gate.inventory_digest(new)):
            report = compare(old,new)
            self.assertTrue(report['routing_migration'])
            self.assertEqual(report['reasons'],[])
            self.assertEqual(report['by_layer'],expected)
            self.assertEqual(report['payload_bytes'],sum(new['files'][k]['size'] for k in tiles+atlas))
            self.assertTrue(report['client_approval_required'])
            with patch.object(gate,'CONTROL_TILES',1000):
                self.assertEqual(compare(old,new)['reasons'],['statewide component churn','tiles churn'])
            new['files'][tiles[0]]['size'] += 500000000
            held = compare(old,new)
            self.assertFalse(held['routing_migration'])
            self.assertEqual(held['reasons'],['over 500 MB','statewide component churn','tiles churn'])
