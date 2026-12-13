"""Compare native outputs from two independent runs. Never touch tile headers."""
from pathlib import Path
from valhalla import _valhalla as native
from manifest import graph_details
from qa import check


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
    keys=sorted(k for k in a.keys() | b.keys() if a.get(k)!=b.get(k))
    exact=sum((Path(first)/k).read_bytes()==(Path(second)/k).read_bytes() for k in a.keys()&b.keys())
    return dict(exact=exact, total=len(a.keys()|b.keys()), body_differences=keys,
                equal_bodies=len(a.keys()|b.keys())-len(keys))
