from hashlib import sha256
import gzip
import json
from pathlib import Path
import tempfile
import unittest

import migration
from regions import emit


class MigrationTests(unittest.TestCase):
    def test_metadata_changes_for_new_sources_do_not_use_osm_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root/'a', root/'b'
            a.mkdir()
            b.mkdir()
            names = {"MRWA": "1", "GA_EXTRA": "1", "PAVE": "1", "NR": "rdsbnm-vNLr-p49",
                     "OV": "054cc588-7e9d-473b-a69f-b1687620d153"}
            old = [["a", src, uid, "old", 0, "x"] for src, uid in names.items()]
            new = [[*row[:3], "changed", 2, "x"] for row in old]
            (a/"35-117.json").write_bytes(emit(old))
            (b/"35-117.json").write_bytes(emit(new))
            # Shared ID with a geometry change in another cell is excluded.
            for folder, shape in ((a, "old"), (b, "new")):
                (folder/"35-118.json").write_bytes(emit([[*old[0][:5], shape]]))
            roads = root/"roads"
            roads.write_text("")
            for source in (None, roads):
                result = migration.atlas_changes(a, b, source)
                self.assertEqual(result["metadata_only_ids"],
                                 {src: 1 for src in names if src != "MRWA"})
                self.assertEqual(result.get("osm_metadata_ids", {}), {})
            for field, bad in ((2, 1), (4, True), (4, 4)):
                row = old[0].copy()
                row[field] = bad
                (b/"35-117.json").write_bytes(emit([row]))
                with self.assertRaises(ValueError):
                    migration.atlas_changes(a, b)

    def test_distinguish_reordering_regrouping_metadata_and_geometry(self):
        row = ['a','OSM','12','highway track',0,'shape']
        other = ['b','GA','7','surface',0,'xyz']
        classify = migration.cell_cause
        self.assertEqual(classify([row,other],[other,row]),'order_or_encoding')
        for edit, expected in [({0:'b'},'group_only'), ({4:2},'flags_only'),
                               ({3:'new'},'description_or_flags'), ({0:'b',4:2},'group_and_metadata'),
                               ({1:'GA'},'source_or_geometry'), ({2:'2'},'source_or_geometry'),
                               ({5:'new'},'source_or_geometry')]:
            new = [edit.get(i,value) for i,value in enumerate(row)]
            self.assertEqual(classify([row,other],[other,new]),expected)
        self.assertEqual(classify([row,other,row],[row,other]),'source_or_geometry')

    def test_legacy_projection_distinguishes_current_tags_from_new_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            before, after = root/'before', root/'after'
            before.mkdir()
            after.mkdir()
            old = [['a','OSM',str(i),'highway track · access permissive',0,'shape'] for i in range(4)]
            new = [r.copy() for r in old]
            for row in new:
                row[4] = 2
            new[1][3] += ' · permit required'
            new[2][3] = 'highway track · access private'
            new[3][5] = 'new'
            for folder, rows in [(before,old),(after,new)]:
                for i, row in enumerate(rows):
                    (folder/f'35-11{i}.json').write_bytes(emit([row]))
                (folder/'index.json').write_bytes(b'{}')
                (folder/'overview.json').write_bytes(b'{}')
            roads = root/'roads'
            with roads.open('w') as fp:
                for i in range(4):
                    tags = {'highway':'track','access':'private' if i==2 else 'permissive'}
                    if i==1:
                        tags['permit'] = 'required'
                    print(json.dumps(['Test',{},tags,[],i,[]]),file=fp)
            result = migration.atlas_changes(before,after,roads)
            self.assertEqual(result['cells'],dict(flags_only=1,description_or_flags=2,source_or_geometry=1))
            self.assertEqual(result['osm_metadata_ids'],dict(starter_projection_matches=2,
                                                            starter_projection_differs=1))
            self.assertEqual(migration.atlas_changes(before,before)['cells'],{'unchanged':4})

    def test_feature_projection_requires_whole_object_including_multiplicity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = [11,'track','A','highway track · access:conditional no','[]',1,2,3,4]
            raw = emit(row)+b'\n'
            name = 'features/35-117.jsonl'
            previous = {name:dict(raw_sha256=sha256(raw).hexdigest(),raw_size=len(raw))}
            row[3] += ' · vehicle private · seasonal yes · motorcar:conditional no'
            for rows, result in [([row],'matches'), ([row,row],'differs'), ([row[:2]+['B']+row[3:]],'differs')]:
                data = b''.join(emit(r)+b'\n' for r in rows)
                obj = gzip.compress(data,compresslevel=5,mtime=0)
                code = sha256(obj).hexdigest()
                path = root/(code+'.gz')
                path.write_bytes(obj)
                new = {name:dict(sha256=code,size=len(obj),raw_sha256=sha256(data).hexdigest(),raw_size=len(data))}
                self.assertEqual(migration.feature_projection(root,previous,new,[name]),{result:1})
                self.assertEqual(path.read_bytes(),obj)
