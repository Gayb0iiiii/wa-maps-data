"""Run both native builds with identical inputs, config, cwd and clean scratch."""
from collections import Counter
from pathlib import Path
from hashlib import sha256
import shutil
import os

from graph_diagnostics import header_class, restriction_analysis


def native_executor(execute):
    """Bind both builds to the same tested executable. Never search PATH."""
    path = Path(os.environ.get('WA_TILE_BUILDER', ''))
    expected = os.environ.get('WA_TILE_BUILDER_SHA256')

    def run(args, cwd):
        if (args[0] != 'valhalla_build_tiles' or not path.is_absolute() or path.is_symlink()
                or not path.is_file() or not os.access(path, os.X_OK)
                or sha256(path.read_bytes()).hexdigest() != expected):
            raise ValueError('missing or changed native tile builder')
        execute([path, *args[1:]], cwd)

    return run


def build_graph(work, pbf, configure, destination, execute, *, expected_config=None):
    scratch = work / 'graph-build'
    if scratch.exists() or scratch.is_symlink() or destination.exists() or destination.is_symlink():
        raise ValueError('graph build destination must be fresh')
    output = scratch / 'pack/tiles'
    scratch.mkdir()
    try:
        # pyvalhalla resolves paths strictly in the caller, before the native
        # subprocess changes cwd. Give it the existing, isolated output path.
        output.mkdir(parents=True)
        config_bytes = configure(output.resolve(strict=True))
        if expected_config is not None and config_bytes != expected_config:
            raise ValueError('native graph configuration changed between builds')
        (scratch / 'build.json').write_bytes(config_bytes)
        execute(['valhalla_build_tiles', '-c', 'build.json', '-j', '1', pbf], scratch)
        if not any(output.rglob('*.gph')):
            raise ValueError('empty native graph build')
        output.rename(destination)
        return config_bytes
    finally:
        shutil.rmtree(scratch)


def byte_differences(first, second, limit=32):
    """Bounded locations and counts, never modify or mask native bytes."""
    spans = []
    total = abs(len(first) - len(second))
    start = None
    end = min(len(first),len(second))
    for i in range(end):
        if first[i] != second[i]:
            total += 1
            if start is None:
                start = i
        elif start is not None:
            if len(spans) < limit:
                spans.append([start,i])
            start = None
    if start is not None and len(spans) < limit:
        spans.append([start,end])
    if len(first) != len(second) and len(spans) < limit:
        spans.append([end,max(len(first),len(second))])
    return dict(different_bytes=total, first_ranges=spans,
                first_size=len(first), second_size=len(second))


def compare_snapshots(first, second, a, b):
    """Compare all bytes after native validation, including header-only mismatches."""
    keys=sorted(k for k in a.keys() | b.keys() if a.get(k)!=b.get(k))
    exact=0
    header_only=[]
    headers=Counter()
    for k in sorted(a.keys()&b.keys()):
        x,y=(Path(first)/k).read_bytes(),(Path(second)/k).read_bytes()
        headers[header_class(x,y)] += 1
        if x==y:
            exact+=1
        elif a[k]==b[k] and len(header_only)<3:
            header_only.append(dict(path=k,first_raw_sha256=sha256(x).hexdigest(),
                                    second_raw_sha256=sha256(y).hexdigest(),
                                    header=byte_differences(x[:272],y[:272])))
    details={}
    for key in keys:
        if key not in a or key not in b:
            details[key]=dict(first_body_sha256=a.get(key),second_body_sha256=b.get(key))
            continue
        x,y=(Path(first)/key).read_bytes(),(Path(second)/key).read_bytes()
        details[key]=dict(first_body_sha256=a[key],second_body_sha256=b[key],
                          first_raw_sha256=sha256(x).hexdigest(),second_raw_sha256=sha256(y).hexdigest(),
                          header=byte_differences(x[:272],y[:272]),
                          body=byte_differences(x[272:],y[272:]),
                          restriction_analysis=restriction_analysis(x,y))
    return dict(header_classes=dict(headers), header_only_samples=header_only,
                body_diagnostics=details, exact=exact, total=len(a.keys()|b.keys()), body_differences=keys,
                equal_bodies=len(a.keys()|b.keys())-len(keys))
