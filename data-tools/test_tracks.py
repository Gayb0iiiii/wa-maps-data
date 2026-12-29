"""Synthetic v1 atlas comparisons. No network or installed packs."""
import json
from pathlib import Path
import tempfile
import unittest
import polyline

from tracks import compare


def line(uid, x, source="OSM", step=.001):
    shape = polyline.encode([(-35., x), (-35., x + step)], 6)
    return ["0123456789ab", source, str(uid), "track", 0, shape]


class TrackComparison(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def atlas(self, name, rows, aliases=(), quarantine=(), cell="35-117"):
        root = self.work / name
        root.mkdir()
        index = {"tiles": {cell: []}, "groups": [
            {"id": "0123456789ab", "n": "Test Road", "a": list(aliases),
             "sources": sorted({"GA", "OSM"} | {row[1] for row in rows}), "ambiguous": False}],
            "quarantine": list(quarantine)}
        (root / "index.json").write_text(json.dumps(index))
        (root / "35-117.json").write_text(json.dumps(rows))
        return root

    def test_native_ids_and_matched_aliases_keep_separate_provenance(self):
        rows = [line(44, 117.), line("rds87095b8e6199", 117., "NR"),
                line("rdsF_DMvGthTCCx", 117., "NR"),
                line("054cc588-7e9d-473b-a69f-b1687620d153", 117., "OV")]
        rows.extend(line(44, 117., src) for src in ("MRWA", "GA_EXTRA", "PAVE"))
        legacy = self.atlas("legacy", rows[:1])
        a = self.atlas("a", rows, ["Other Road"])
        b = self.atlas("b", rows, ["Other Road"], [dict(source="NR", id="rdsbnm-vNLr-p49")])
        for root, uid in ((a, "45"), (b, "46")):
            p = root / "index.json"
            idx = json.loads(p.read_text())
            idx["groups"][0]["evidence"] = [
                dict(name="Other Road", source="MRWA", id=uid, tag="possible",
                     confidence="possible", at=[-35, 117]),
                dict(name="Other Road", source="WD", id="Q123", tag="route_alias",
                     confidence="source-tag", at=None)]
            p.write_text(json.dumps(idx))
        new = compare(legacy, b)
        self.assertEqual(new["sources"]["NR"]["displayed_ids"]["added"], 2)
        self.assertEqual(new["sources"]["NR"]["recorded_ids"]["added"], 3)
        for source in ("OV", "MRWA", "GA_EXTRA", "PAVE"):
            self.assertEqual(new["sources"][source]["displayed_ids"]["added"], 1)
        self.assertEqual(new["distinct_shapes"]["added"], 0)
        self.assertIsNone(new["alias_evidence"]["comparison"])
        self.assertEqual(new["alias_evidence"]["by_source"]["MRWA"],
                         dict(before=None, after=1, added=None, removed=None))
        changes = compare(a, b)["alias_evidence"]
        self.assertEqual(changes["comparison"]["added"], 1)
        self.assertEqual(changes["by_source"]["MRWA"]["removed"], 1)
        self.assertEqual(changes["by_source"]["WD"]["added"], 0)

    def test_reject_bad_native_references_in_geometry_quarantine_and_evidence(self):
        for i, (source, uid) in enumerate([
            ("NR", "rds123"), ("NR", "rds1234567890./"), ("OV", "1"),
            ("OV", "054CC588-7E9D-473B-A69F-B1687620D153"),
            ("MRWA", "0"), ("PAVE", "01"), ("GA_EXTRA", "-1"), ("unknown", "1"),
        ]):
            with self.subTest(source=source, uid=uid):
                path = self.atlas(f"row{i}", [line(uid, 117., source)])
                with self.assertRaises(ValueError):
                    compare(path, path)
                entry = dict(source=source, id=uid)
                path = self.atlas(f"bad{i}", [], quarantine=[entry])
                with self.assertRaises(ValueError):
                    compare(path, path)
                path = self.atlas(f"ev{i}", [line(12, 117.)])
                p = path / "index.json"
                idx = json.loads(p.read_text())
                idx["groups"][0]["evidence"] = [
                    dict(**entry, tag="possible", name="Invalid", confidence="possible", at=None)]
                p.write_text(json.dumps(idx))
                with self.assertRaises(ValueError):
                    compare(path, path)

    def test_reordering_dedup_and_source_id_churn(self):
        rows = [line(15, 117.), line(15, 117.1), line(15, 117., "GA")]
        a = self.atlas("a", rows + [rows[0]], ["Short", "SHORT"])
        b = self.atlas("b", rows[::-1], ["short"])
        c = self.atlas("c", [line(16, 117.), line(16, 117.1), rows[-1]])
        out = compare(a, b)
        self.assertEqual(out["sources"]["OSM"]["displayed_ids"]["before"], 1)
        self.assertEqual(out["sources"]["OSM"]["id_shape_pairs"]["before"], 2)
        self.assertEqual(out["distinct_alias_pairs"]["before"], 1)
        self.assertEqual(out["distinct_alias_pairs"]["added"], 0)
        self.assertEqual(out["distinct_shapes"]["after"], 2)
        self.assertIsNone(out["alias_evidence"]["comparison"])
        changed = compare(b, c)
        self.assertEqual(changed["sources"]["OSM"]["displayed_ids"]["removed"], 1)
        self.assertEqual(changed["sources"]["OSM"]["distinct_shapes"]["removed"], 0)
        self.assertEqual(changed["sources"]["GA"]["displayed_ids"]["added"], 0)
        self.assertEqual(changed["distinct_alias_pairs"]["removed"], 1)

    def test_quarantined_record_and_real_geometry_edit(self):
        a = self.atlas("a", [line(1, 117.), line(2, 117.3, "GA", step=0)])
        b = self.atlas("b", [line(1, 117.1)], quarantine=[{"source": "GA", "id": "2"}])
        out = compare(a, b)
        self.assertEqual(out["sources"]["GA"]["recorded_ids"]["removed"], 0)
        self.assertEqual(out["sources"]["GA"]["displayed_ids"]["removed"], 1)
        self.assertEqual(out["sources"]["GA"]["nonzero_shapes"]["removed"], 0)
        self.assertEqual(out["sources"]["OSM"]["geometry_edits_on_shared_ids"], 1)

    def test_same_label_different_evidence_and_metadata(self):
        r = line(1, 117.)
        a = self.atlas("a", [r], ["Local Road"])
        r[4] = 2
        b = self.atlas("b", [r], ["Local Road"])
        for root, tag in ((a, "loc_name"), (b, "old_name")):
            p = root / "index.json"
            idx = json.loads(p.read_text())
            ev = dict(name="Local Road", source="OSM", id="1", tag=tag,
                      confidence="source-tag", at=[-35, 117])
            idx["groups"][0]["evidence"] = [ev, ev]
            p.write_text(json.dumps(idx))
        result = compare(a, b)
        self.assertEqual(result["distinct_alias_pairs"]["added"], 0)
        self.assertEqual(result["alias_evidence"]["comparison"]["added"], 1)
        self.assertEqual(result["alias_evidence"]["comparison"]["removed"], 1)
        self.assertEqual(result["sources"]["OSM"]["description_or_flags_only"], 1)
        self.assertEqual(result["sources"]["OSM"]["geometry_edits_on_shared_ids"], 0)

    def test_reject_escaping_and_symlink_cells(self):
        root = self.atlas("bad", [], cell="../remote")
        with self.assertRaises(ValueError):
            compare(root, root)
        link = self.atlas("link", [])
        cell = link / "35-117.json"
        cell.unlink()
        cell.symlink_to(root / cell.name)
        with self.assertRaises(ValueError):
            compare(link, link)


if __name__ == "__main__":
    unittest.main()
