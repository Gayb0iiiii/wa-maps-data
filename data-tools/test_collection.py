"""Offline compatibility tests for the library-to-atlas adapter and catalogue."""
from contextlib import chdir, closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import polyline
import catalogue
import collection


LIBRARY = Path(__file__).resolve().parents[1] / "track-library"
NR = "rdsF_DMvGthTCCx"
GERS = "054cc588-7e9d-473b-a69f-b1687620d153"
POINTS = [(-34.9, 117.71), (-34.91, 117.72)]


def load_tests(loader, tests, pattern):
    """Run the track library suite in the existing data-tools discovery job."""
    with patch.object(sys, "path", [str(LIBRARY), *sys.path]):
        tests.addTests(unittest.TestLoader().discover(str(LIBRARY), pattern="test_*.py"))
    return tests


class CollectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / "collection.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript((LIBRARY / "schema.sql").read_text())
        codes = ("OSM", "OSM_REL", "GA", "GA_EXTRA", "OV", "NR", "MRWA", "PAVE", "WD")
        self.db.executemany("INSERT INTO sources(source) VALUES(?)", [(k,) for k in codes])
        self.serial = 0
        self.roads = []
        # Include the known quarantined object so the original coverage check runs
        # without adding a visible test road to every atlas.
        self.topo = [{"attributes":{"objectid":861, "name":"","formation":"Unsealed"},
                      "geometry":{"paths":[[[118.95179,-23.22416]]*2]}}]
        (self.home / "geo").mkdir()
        with closing(sqlite3.connect(self.home / "map.db")) as db:
            db.executescript("""
                CREATE TABLE features(name,geom,z,kind);
                INSERT INTO features VALUES('Test town','[[-34.91,117.72]]',7,'place');
                CREATE TABLE overview(kind,geom,z);
                INSERT INTO overview VALUES('secondary','[[-34.9,117.71],[-34.91,117.72]]',7);
            """)

    def add(self, source, uid, name=None, *, pts=POINTS, part=0, kind="track", layer="primary",
            baseline=False, four=None, caution=False, suggestion=None, attrs=None, labels=()):
        self.serial += 1
        rid = self.serial
        self.db.execute("INSERT INTO shapes VALUES(?,?,?,?,?)",
                        (rid, polyline.encode(pts, 6), 1500, *POINTS[0]))
        if attrs is None:
            attrs = {"way":{"highway":"track"}} if source == "OSM" else {}
        self.db.execute("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (rid, f"fixture-{rid}", source, str(uid), part, rid, name, "Test town", 1.0,
                         kind, "unsealed", four, caution, baseline, 0, layer, suggestion, json.dumps(attrs)))
        self.db.executemany("INSERT INTO names VALUES(?,?,?,?,?)", [(rid, *v) for v in labels])
        self.db.commit()

    def way(self, uid, name="", *, aliases=None, tags=None, points=POINTS):
        self.roads.append([name, aliases or {}, {"highway":"track", **(tags or {})},
                           points, uid, [uid*2, uid*2+1]])

    def atlas(self, tag="atlas", *, original=False, prior=None):
        (self.home / "roads").write_text("".join(json.dumps(row)+"\n" for row in self.roads))
        (self.home / "geo/rows.json").write_text(json.dumps(self.topo))
        (self.home / "gaids").write_text(json.dumps([r["attributes"]["objectid"] for r in self.topo]))
        dest = self.home / tag
        with chdir(self.home):
            catalogue.build(Path("map.db"), dest, prior=prior, library=None if original else self.path)
        index = json.loads((dest / "index.json").read_text())
        rows = [r for tile in index["tiles"] for r in json.loads((dest / (tile+".json")).read_text())]
        return index, rows

    def test_original_ids_geometry_aliases_and_unmatched_baseline_survive(self):
        self.way(7, "Example Track", aliases={"loc_name":"Example Spur"}, tags={"access":"private"})
        self.way(8, "Offshore Track", points=[(-32,115),(-32,115.02)])
        self.add("OSM", 7, "Example Track", baseline=True,
                 labels=[("Example Spur", "loc_name", "OSM", "7")])
        before, original = self.atlas("old", original=True)
        after, rows = self.atlas(prior=self.home / "old")
        self.assertEqual(rows, original)
        self.assertNotIn("collectionVersion", before)
        self.assertEqual(after["collectionVersion"], 1)
        self.assertEqual(after["osmGroups"], {r[2]: r[0] for r in rows})
        group = next(g for g in after["groups"] if g["n"] == "Example Track")
        self.assertTrue(group["r"])
        self.assertEqual(group["a"], ["Example Spur"])
        self.assertEqual(len(group["evidence"]), 1)
        self.assertEqual(group["mapped"]["kind"], "track")
        self.assertEqual((self.home/"old/overview.json").read_bytes(),
                         (self.home/"atlas/overview.json").read_bytes())
        self.assertTrue(after["overlayOnly"])
        self.assertEqual((after["defaultAccess"], after["closureStatus"]), ("unknown","unknown"))

    def test_route_evidence_and_restrictions_stay_on_correct_way(self):
        self.way(11)
        self.way(12)
        self.add("OSM", 12, baseline=True)
        self.add("OSM", 11, baseline=True, four="recommended", caution=True,
                 attrs={"way":{}, "nodes":[{"barrier":"gate"}],
                        "routes":[{"id":98, "tags":{"access":"permit", "motor_vehicle:conditional":"no @ (wet)"}}]},
                 labels=[("Example Route","route_name","OSM_REL","98"),
                         ("Example Mail Route","route_alias","WD","Q123")])
        index, rows = self.atlas()
        groups = {g["id"]:g for g in index["groups"]}
        route = next(r for r in rows if r[2] == "11")
        bucket = groups[next(r[0] for r in rows if r[2] == "12")]
        self.assertEqual(bucket["n"], "Unnamed near Test town")
        self.assertNotIn("mapped", bucket)
        self.assertFalse(bucket["evidence"])
        self.assertEqual(route[4], 3)
        for text in ("route access permit","route motor_vehicle:conditional no @ (wet)",
                     "barrier","unnamed route member"):
            self.assertIn(text, route[3])
        group = groups[route[0]]
        self.assertTrue(group["u"] and group["ambiguous"] and group["tag"] and group["r"])
        self.assertEqual(group["n"], "Route · Example Route")
        self.assertEqual(group["mapped"]["kind"], "route")
        self.assertEqual({(e["source"], e["id"], e["confidence"]) for e in group["evidence"]},
                         {("OSM_REL","98","route-membership"), ("WD","Q123","route-membership")})
        self.assertNotIn("11", index["osmGroups"])

    def test_conflicting_route_names_do_not_promote_either_label(self):
        self.way(8)
        self.add("OSM", 8, baseline=True, labels=[
            ("Northern Route","route_name","OSM_REL","70"),
            ("Western Route","route_name","OSM_REL","71")])
        index, _ = self.atlas()
        group = next(g for g in index["groups"] if g["count"])
        self.assertTrue(group["u"] and group["ambiguous"])
        self.assertNotIn("mapped", group)
        self.assertNotIn(group["n"], ("Route · Northern Route","Route · Western Route"))

    def test_spatial_suggestion_is_distinct_from_reported_name(self):
        self.way(1)
        self.add("OSM", 1, baseline=True, suggestion="Example Track",
                 labels=[("Example Track","possible","NR",NR)])
        self.add("NR", NR, "Example Track", four="4WD", layer="alternate",
                 attrs={"trafficability":"4WD"})
        self.add("PAVE", 91, "Example Track", kind="unsealed", layer="alternate")
        index, rows = self.atlas()
        self.assertEqual({(r[1], r[2]) for r in rows}, {("OSM","1"),("NR",NR)})
        self.assertEqual(len(rows), 2)
        groups = {g["n"]:g for g in index["groups"]}
        reported, possible = groups["Example Track"], groups["Possible · Example Track"]
        self.assertNotEqual(reported["id"], possible["id"])
        self.assertTrue(reported["ambiguous"] and possible["ambiguous"] and possible["u"])
        self.assertEqual(possible["evidence"][0]["confidence"], "spatial-suggestion")
        self.assertEqual(possible["mapped"]["kind"], "possible")
        self.assertEqual(reported["mapped"]["kind"], "4wd")
        self.assertFalse(possible["tag"])
        nr = next(row for row in rows if row[1] == "NR")
        self.assertIn("overlapping reference", nr[3])
        self.assertIn("access unknown", nr[3])
        self.assertEqual(nr[4], 1)
        self.assertEqual(polyline.decode(nr[5], 6), POINTS)

    def test_connected_same_provider_only_and_native_ids(self):
        self.add("NR", NR, "Test Track")
        self.add("NR", "rds9876543210AB", "Test Track", four="4WD",
                 pts=[POINTS[-1], (-34.95,117.79)])
        self.add("NR", "rds9876543210AC", "Test Track", pts=[(-33,116),(-33,116.01)])
        self.add("OV", GERS, "Test Track")
        self.add("MRWA", 9, "Other Track", layer="review", kind="track_candidate")
        self.add("GA_EXTRA", 9, "Historical Track", layer="historical", kind="historical")
        index, rows = self.atlas()
        groups = [g for g in index["groups"] if g["n"] == "Test Track"]
        self.assertEqual(sorted(g["count"] for g in groups), [1,1,2])
        self.assertTrue(all(g["ambiguous"] for g in groups))
        pair = next(g for g in groups if g["count"] == 2)
        self.assertEqual(pair["sources"], ["NR"])
        self.assertEqual(pair["mapped"]["id"], "rds9876543210AB")
        self.assertEqual(index["sources"], {"NR":3,"OV":1,"MRWA":1,"GA_EXTRA":1})
        self.assertIn(GERS, {r[2] for r in rows})
        self.assertTrue(all("access unknown" in r[3] for r in rows))

    def test_part_matching_and_missing_baseline(self):
        self.topo = [{"attributes":{"objectid":19, "name":"", "formation":"Unsealed"},
                      "geometry":{"paths":[[[117,-35],[117.01,-35]],[[118,-34],[118.01,-34]]]}}]
        self.add("GA", 19, baseline=True, part=1, layer="historical", kind="historical", caution=True)
        self.add("GA", 19, baseline=True, part=0, layer="historical", kind="historical")
        _, rows = self.atlas()
        self.assertEqual({polyline.decode(r[5],6)[0][1]:r[4] for r in rows}, {117:0,118:2})
        with self.assertRaisesRegex(ValueError, "baseline"):
            list(collection.extend([], self.path, catalogue.Record))

    def test_reject_invalid_native_ids_or_geometry(self):
        for source, uid, pts in [
            ("OV","12",POINTS), ("NR","rds123",POINTS), ("MRWA","0",POINTS),
            ("NR",NR,POINTS[:1]), ("NR",NR,[POINTS[0]]*2),
            ("NR",NR,[(-35,117),(-35,160)])]:
            with self.subTest(source=source, uid=uid, pts=pts):
                self.add(source, uid, "Example Track", pts=pts)
                with self.assertRaises(ValueError):
                    list(collection.extend([], self.path, catalogue.Record))
                self.db.execute("DELETE FROM segments")
                self.db.commit()

    def test_conflicting_source_parts_fail_closed(self):
        self.add("NR", NR, "One Track")
        self.add("NR", NR, "Another Track", pts=[(-33,116),(-33,116.01)])
        with self.assertRaises(ValueError):
            list(collection.extend([], self.path, catalogue.Record))


if __name__ == "__main__":
    unittest.main()
