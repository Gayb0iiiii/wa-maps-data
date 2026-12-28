from pathlib import Path
import tempfile
import unittest
from graph_build import build_graph, byte_differences, compare_snapshots

class GraphBuildTests(unittest.TestCase):
    def test_identical_clean_invocation(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root)
            pbf = work/'source.pbf'
            pbf.write_bytes(b'fixture')
            calls = []
            def configure(tiles):
                self.assertEqual(tiles, (work/'graph-build/pack/tiles').resolve(strict=True))
                self.assertEqual(list(tiles.iterdir()), [])
                return str(tiles).encode()
            def execute(args, cwd):
                calls.append((args, cwd, (cwd/'build.json').read_bytes()))
                self.assertEqual(list((cwd/'pack/tiles').iterdir()), [])
                self.assertFalse((cwd/'intermediate').exists())
                (cwd/'intermediate').touch()
                (cwd/'pack/tiles/a.gph').write_bytes(b'fixture tile')
            first = build_graph(work,pbf,configure,work/'first',execute)
            self.assertEqual(first, calls[0][2])
            build_graph(work,pbf,configure,work/'second',execute,expected_config=first)
            self.assertEqual(calls[0],calls[1])
            self.assertEqual((work/'first/a.gph').read_bytes(),(work/'second/a.gph').read_bytes())
            self.assertFalse((work/'graph-build').exists())

    def test_failure_cleans_but_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as root:
            work=Path(root)
            def fail(*args): raise ValueError('native failed')
            with self.assertRaisesRegex(ValueError,'native failed'):
                build_graph(work,work/'fixture.pbf',lambda tiles: str(tiles).encode(),work/'dest',fail)
            self.assertFalse((work/'dest').exists())
            self.assertFalse((work/'graph-build').exists())

    def test_configuration_failure_or_drift_stops_before_native_build(self):
        with tempfile.TemporaryDirectory() as root:
            work = Path(root)
            def unexpected(*args):
                self.fail('native process started before configuration checks')
            def reject(tiles):
                self.assertTrue(tiles.is_dir())
                raise ValueError('configuration rejected')
            with self.assertRaisesRegex(ValueError, 'configuration rejected'):
                build_graph(work, work/'input', reject, work/'dest', unexpected)
            self.assertFalse((work/'graph-build').exists())
            with self.assertRaisesRegex(ValueError, 'configuration changed'):
                build_graph(work, work/'input', lambda tiles: b'different', work/'dest',
                            unexpected, expected_config=b'first')
            self.assertFalse((work/'dest').exists())
            self.assertFalse((work/'graph-build').exists())

    def test_byte_diagnostics_no_masking(self):
        result=byte_differences(b'abcdef',b'axcyefg')
        self.assertEqual(result['different_bytes'],3)
        self.assertEqual(result['first_ranges'],[[1,2],[3,4],[6,7]])
        self.assertEqual(byte_differences(b'a'*100,b'b'*100)['different_bytes'],100)

    def test_header_only_and_body_mismatch_remain_failures(self):
        with tempfile.TemporaryDirectory() as root:
            first,second=Path(root)/'first',Path(root)/'second'
            first.mkdir();second.mkdir()
            (first/'a.gph').write_bytes(b'a'*272+b'body')
            (second/'a.gph').write_bytes(b'b'*272+b'body')
            (first/'b.gph').write_bytes(b'a'*272+b'old')
            (second/'b.gph').write_bytes(b'a'*272+b'new')
            report=compare_snapshots(first,second,{'a.gph':'same','b.gph':'old'},
                                     {'a.gph':'same','b.gph':'new'})
            self.assertEqual(report['exact'],0)
            self.assertEqual(report['total'],2)
            self.assertEqual(report['equal_bodies'],1)
            self.assertEqual(report['body_differences'],['b.gph'])
            self.assertEqual(report['header_only_samples'][0]['header']['different_bytes'],272)
            self.assertEqual(report['body_diagnostics']['b.gph']['body']['different_bytes'],3)
