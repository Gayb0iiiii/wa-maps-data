import sqlite3
import unittest

import numpy as np
import polyline
import shapely as sh

from build import encode_batch, insert
from readers import Line, clean, labels, osm_kind, norm
from spatial import analyse, prepare


def line(src, uid, name=None, pts=None):
    geom = sh.LineString(pts or [(116., -34.), (116.01, -34.)])
    return Line(src, str(uid), 0, geom, name, "track", None, None, False,
                {"way": {}} if src == "OSM" else {}, src == "OSM")


def assess(*rs):
    q = []
    rows, lines, duplicates = prepare(rs, q)
    result = analyse(rows, lines, duplicates)
    return rows, [(10, "Test area", 116., -34.)], q, duplicates, *result


class TestLibrary(unittest.TestCase):
    def test_polyline_resets_and_signs(self):
        paths = [[(129., -15.), (114.2,-34.129), (115.,-31.342111)], [(115.,-30.), (115.,-30.000001)]]
        encoded = encode_batch(np.array([sh.LineString(g) for g in paths]))
        self.assertEqual([polyline.encode([(y, x) for x, y in g], 6) for g in paths], encoded)

    def test_selection(self):
        self.assertEqual(osm_kind({"highway":"unclassified", "surface":"gravel"}), "unsealed")
        self.assertEqual(osm_kind({"highway":"track"}), "track")
        for kind in ("path", "footway", "cycleway", "steps", "bridleway", "proposed"):
            self.assertIsNone(osm_kind({"highway":kind, "surface":"unpaved"}))
        self.assertIsNone(osm_kind({"highway":"service","service":"driveway","surface":"sand"}))

    def test_placeholders(self):
        for text in ("   ", "Unknown Rd (F)", "Uunknown Rd", "Un Named", "(4WD)", "overgrown track"):
            self.assertIsNone(clean(text))
        self.assertEqual(norm("Western Trk"), norm("Western Track"))

    def test_reverse_exact_and_search(self):
        a = line("OSM", 12)
        b = line("NR", "road", "Kelly Road", list(a.shape.coords)[::-1])
        data = assess(a, b)
        self.assertEqual(data[3], {1: 0})
        with sqlite3.connect(":memory:") as db:
            insert(db, *data, {})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM shapes").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT name,suggestion,public_access FROM overlay").fetchone(),
                             (None, "Kelly Road", "unknown"))
            self.assertEqual(db.execute("SELECT count(*) FROM search WHERE search MATCH 'kelly'").fetchone(), (2,))
            self.assertEqual(db.execute("SELECT layer FROM tracks WHERE source='NR'").fetchone(), ("alternate",))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_offset_parallel(self):
        d = assess(line("OSM",1),line("NR",2,"Rocky Road",[(116.,-34.00005),(116.01,-34.00005)]))
        self.assertIn(0, d[-1])
        self.assertIn(1, d[-2])

    def test_conflict_and_crossing(self):
        a = line("OSM",1)
        b = line("NR",2,"Rocky Road",[(116.,-34.00004),(116.01,-34.00004)])
        c = line("MRWA",3,"Other Rd",[(116.,-33.99996),(116.01,-33.99996)])
        self.assertNotIn(0, assess(a, b, c)[-1])
        c = line("MRWA",4,"Third Rd",[(116.005,-33.99),(116.005,-34.01)])
        d = assess(a, c)
        self.assertFalse(d[-1] or d[-2])
        self.assertFalse(d[4].any())
        a.attrs["way"]["noname"] = "yes"
        self.assertNotIn(0, assess(a, b)[-1])

    def test_route_is_not_a_way_name(self):
        a = line("OSM",1)
        a.attrs["routes"] = [{"id":9426242,"tags":{"wikidata":"Q2548591","name":"Kidson Track"}}]
        self.assertEqual(set(labels(a)), {("Kidson Road","route_alias","WD","Q2548591"),
                                         ("Kidson Track","route_name","OSM_REL","9426242")})
        self.assertIsNone(a.name)

    def test_outside_boundary_and_new_geometry(self):
        d = assess(line("OSM",1),line("NR",2,None,[(116.1,-34.),(116.2,-34.)]),
                   line("NR",3,None,[(96.,-12.),(96.1,-12.)]))
        self.assertEqual(d[4].tolist(), [False, True])
