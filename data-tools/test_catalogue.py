"""Synthetic fixtures only. Run python data-tools/test_catalogue.py."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent


def way(name, uid, x, nodes, aliases=None, extra=None):
    return [name, aliases or {}, {"highway": "track", **(extra or {})},
            [[-35., x], [-35., round(x + .01, 6)]], uid, nodes]


def ga(uid, name, x):
    return {"attributes": {"objectid": uid, "name": name, "formation": "Test surface"},
            "geometry": {"paths": [[[x, -35.0001], [x + .01, -35.0001]]] }}


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / "geo").mkdir()
        db = sqlite3.connect(self.home / "map.db")
        db.executescript("""CREATE TABLE features(name,geom,z,kind);
        INSERT INTO features VALUES ('Test town','[[-35,117.99]]',7,'place');
        CREATE TABLE overview(kind,geom,z);
        INSERT INTO overview VALUES ('trunk','[[-35,117.99],[-35,118.01]]',5);""")
        db.commit()
        db.close()

    def run_build(self, rows, topo=(), *, tag="out", expected=None, ok=True):
        (self.home / "roads").write_text("".join(json.dumps(row) + "\n" for row in rows))
        (self.home / "geo" / "1.json").write_text(json.dumps(topo))
        (self.home / "gaids").write_text(json.dumps(
            [rec["attributes"]["objectid"] for rec in topo] if expected is None else expected))
        result = subprocess.run([sys.executable, str(TOOLS / "catalogue.py"), "map.db", tag],
                                cwd=self.home, capture_output=True, text=True)
        if not ok:
            self.assertNotEqual(result.returncode, 0)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.home / tag
        obj = json.loads((out / "index.json").read_text())
        lines = [row for cell in obj["tiles"] for row in json.loads((out / (cell + ".json")).read_text())]
        return obj, lines, {f.name: f.read_bytes() for f in out.glob("*.json")}

    def test_disconnected_same_name_boundary_dedup_and_order(self):
        rows = [way("Plain Track", 11, 117.98, [1, 2],
                    {"loc_name": "Local", "old_name": "Old;Old", "short_name": "PT"},
                    {"motorcar:conditional": "no @ (wet)", "seasonal": "yes", "access": "permit"}),
                way("Plain Track", 12, 117.99, [2, 3]),
                way("Plain Track", 13, 118.15, [8, 9])]
        rows.append(rows[0])
        topo = [ga(42, "PLAIN TRACK", 117.98), ga(43, "PLAIN TRACK", 118.45)]
        index, lines, files = self.run_build(rows, topo)
        self.assertEqual(files, self.run_build(rows[::-1], topo[::-1], tag="rev")[2])
        groups = [g for g in index["groups"] if g["n"] == "Plain Track"]
        self.assertEqual(len(groups), 3)
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(g["ambiguous"] for g in groups))
        group = next(g for g in groups if "Old" in g["a"])
        self.assertEqual(group["count"], 3)
        self.assertEqual(set(group["sources"]), {"OSM", "GA"})
        self.assertEqual(set(group["a"]), {"Local", "Old", "PT"})
        self.assertEqual(len(group["evidence"]), 3)
        self.assertTrue(all(e["source"] == "OSM" and e["id"] == "11" and e["at"] and
                            e["confidence"] == "source-tag" for e in group["evidence"]))
        restricted = next(row for row in lines if row[2] == "11")
        self.assertTrue(restricted[4] & 2)
        self.assertIn("motorcar:conditional no @ (wet)", restricted[3])
        self.assertIn("access permit", restricted[3])
        self.assertEqual(set(index["tiles"]), {"35-117", "35-118"})

    def test_aliases_never_link_geometry(self):
        rows = [way("Kidson Track", 101, 125., [1, 2]),
                way("WAPET Road", 102, 125.01, [2, 3]),
                way("", 103, 117.66, [7, 8], {"old_name": "Former Track"}),
                way("Hill Track", 104, 117.6, [11, 12], {"alt_name": "WAPET Road"})]
        idx, lines, _ = self.run_build(rows, [ga(300, "TEST TRACK", 112.)])
        named = {g["n"]: g for g in idx["groups"]}
        self.assertIn("WAPET Road", named["Kidson Track"]["a"])
        self.assertNotEqual(named["Kidson Track"]["id"], named["WAPET Road"]["id"])
        self.assertTrue(named["Kidson Track"]["ambiguous"])
        self.assertTrue(named["WAPET Road"]["ambiguous"])
        self.assertTrue(any(g["u"] and "Former Track" in g["a"] for g in named.values()))
        self.assertEqual(len(lines), 5)
        self.assertEqual(named["Holland Track"]["files"], [])

    def test_reject_incomplete_geometry_or_conflicting_ids(self):
        self.assertIn("coverage", self.run_build([], [ga(9, "One", 114.)], expected=[9, 8], ok=False))
        self.assertIn("conflict", self.run_build([way("One", 1, 114., [1, 2]),
                                                 way("Two", 1, 115., [3, 4])], ok=False))
        self.assertIn("geometry", self.run_build([way("One", 1, float("nan"), [1, 2])], ok=False))

    def test_quarantine_requires_exact_historical_record(self):
        record = ga(861, "", 118.95)
        record["geometry"]["paths"] = [[[118.95179, -23.22416]] * 2]
        idx, lines, _ = self.run_build([], [record])
        self.assertEqual(idx["quarantine"][0]["id"], "861")
        self.assertFalse(lines)
        record["attributes"]["objectid"] = 862
        self.assertIn("collapsed", self.run_build([], [record], tag="invalid", ok=False))

    def test_isolated_edit_does_not_change_remote_rows(self):
        first = way("Sample Track", 1, 117.8, [43, 44])
        other = way("Sample Track", 2, 123.4, [57, 58])
        item = ga(137, "Far Track", 123.5)
        _, lines, old = self.run_build([first, other], [item, item], expected=[137])
        self.assertEqual(len(lines), 3)
        first[2]["access"] = "private"
        _, _, new = self.run_build([first, other], [item], tag="edited")
        self.assertEqual({k for k in old if old[k] != new[k]}, {"index.json", "35-117.json"})

    def test_extract_preserves_variants_and_restrictions(self):
        src = self.home / "sample.osm"
        src.write_text("""<osm version="0.6">
          <node id="1" lat="-35" lon="117.9"/><node id="2" lat="-35" lon="118.01"/>
          <way id="99"><nd ref="1"/><nd ref="2"/><tag k="name" v="Test Track"/>
           <tag k="highway" v="track"/><tag k="old_name:en" v="First"/>
           <tag k="short_name" v="TT"/><tag k="motorcar:conditional" v="no @ (wet)"/>
           <tag k="seasonal" v="yes"/><tag k="permit" v="required"/></way></osm>""")
        subprocess.run([sys.executable, str(TOOLS / "extract.py"), str(src)], cwd=self.home, check=True)
        row = json.loads((self.home / "roads").read_text())
        self.assertEqual(row[5], [1, 2])
        self.assertEqual(row[1]["old_name:en"], "First")
        self.assertIn("motorcar:conditional", row[2])
        self.assertIn("permit", row[2])


if __name__ == "__main__":
    unittest.main()
