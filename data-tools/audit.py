"""Compare native outputs from two independent runs. Never touch tile headers."""
from pathlib import Path
from valhalla import _valhalla as native
from manifest import graph_details
from qa import check
from graph_build import compare_snapshots


def snapshot(folder):
    folder=Path(folder)
    build=native.compute_tileset_build_id(str(folder))
    result={}
    datasets=set()
    for p in sorted(folder.rglob('*.gph')):
        entry,dataset=graph_details(p,build)
        datasets.add(dataset)
        result[p.relative_to(folder).as_posix()]=entry['semantic_sha256']
    check(len(datasets)==1 and result,'no single complete graph')
    return result


def repeat(first,second):
    a,b=snapshot(first),snapshot(second)
    return compare_snapshots(first,second,a,b)
