"""Approximate overlap for choosing a display layer and finding reviewable names.

There are deliberately no edits to the geometry or access properties.
"""
from collections import defaultdict
from functools import lru_cache
import math

import numpy as np
from pyproj import Transformer
import shapely as sh

from readers import norm

PROJECT = Transformer.from_crs(4326, 3577, always_xy=True).transform
WA = sh.box(112, -35.5, 129, -13.4)
PRIORITY = {"OSM": 0, "NR": 1, "PAVE": 2, "MRWA": 3, "OV": 4, "GA": 5, "GA_EXTRA": 6}
name_key = lru_cache(maxsize=100000)(norm)


def prepare(rows, quarantine):
    shapes = np.array([r.shape for r in rows])
    if not sh.is_valid(shapes).all():
        raise ValueError("Invalid source geometry")
    # Keep border-crossing lines intact. Remove external territories attributed to WA.
    inside = sh.intersects(shapes, WA)
    projected, keep, same = [], [], {}
    for i in range(0, len(rows), 10000):
        chunk = shapes[i:i+10000]
        rounded = sh.remove_repeated_points(sh.set_precision(chunk, 1e-6, mode="pointwise"))
        for j, g in enumerate(rounded, i):
            r = rows[j]
            if not inside[j]:
                continue
            if g.is_empty or not g.is_valid:
                quarantine.append((r.key, "collapsed at six decimals", r.shape.wkt))
                continue
            r.shape = g
            if r.kind != "name_only":
                # Ignore direction for exact duplicates. Keep all distinct records as evidence.
                key = sh.normalize(g).wkb
                same.setdefault(key, []).append(len(keep))
            keep.append(r)
        projected.extend(sh.transform([r.shape for r in keep[len(projected):]], PROJECT, interleaved=False))
    duplicates = {other: ids[0] for ids in same.values() for other in ids[1:]}
    return keep, np.array(projected), duplicates


def chunks(lines):
    # Index short pieces to keep a winding 200 km track from matching every nearby box.
    pieces, owners = [], []
    for start in range(0, len(lines), 10000):
        gs = lines[start:start+10000]
        xy, parent = sh.get_coordinates(gs, return_index=True)
        counts = sh.get_num_coordinates(gs)
        offs = np.arange(len(xy)) - np.repeat(np.cumsum(counts) - counts, counts)
        split = (offs > 0) & (offs % 12 == 0) & (offs < counts[parent]-1)
        indexes = np.repeat(np.arange(len(xy)), 1 + split.astype(int))
        ids = np.cumsum((offs[indexes] == 0) | (split[indexes] & (indexes == np.roll(indexes, 1)))) - 1
        pieces.extend(sh.linestrings(xy[indexes], indices=ids))
        owners.extend(start + parent[(offs == 0) | split])
    return sh.STRtree(pieces), np.array(owners)


def tangent(lines, offsets):
    a = sh.get_coordinates(sh.line_interpolate_point(lines, np.maximum(0, offsets - 4)))
    b = sh.get_coordinates(sh.line_interpolate_point(lines, offsets + 4))
    vec = b - a
    return vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)


def analyse(rows, lines, duplicates):
    length = sh.length(lines)
    baseline = np.array([r.baseline for r in rows])
    base = sh.STRtree(lines[baseline])
    visible = np.array([r.kind != "name_only" for r in rows])
    outside = np.flatnonzero(visible & ~baseline & (length >= 100))
    isolated = np.zeros(len(rows), dtype=bool)
    isolated[outside] = True
    for offset in range(0, len(outside), 5000):
        ids = outside[offset:offset+5000]
        i, _ = base.query(lines[ids], predicate="dwithin", distance=100)
        isolated[ids[i]] = False
    del base
    print("Checked 100 m separation", int(isolated.sum()), flush=True)
    rank = np.array([PRIORITY[r.source] for r in rows])
    named = np.array([bool(r.name) for r in rows])
    tree, owner = chunks(lines)
    print("Indexed", len(owner), "line pieces", flush=True)
    # Low priority records remain separately searchable even where the main overlay hides them.
    overlap, proposals = {}, {}
    active = np.flatnonzero(visible)
    for start in range(0, len(active), 2500):
        ids = active[start:start+2500]
        n = np.clip(np.ceil(length[ids] / 40).astype(int), 9, 61)
        starts = np.cumsum(n) - n
        targets = np.repeat(ids, n)
        seq = np.arange(len(targets)) - np.repeat(starts, n)
        pos = length[targets] * ((seq + .5) / np.repeat(n, n))
        points = sh.line_interpolate_point(lines[targets], pos)
        sample, piece = tree.query(points, predicate="dwithin", distance=15)
        left, right = targets[sample], owner[piece]
        useful = ((rank[left] != rank[right]) &
                  (((rank[left] > rank[right]) & visible[right]) |
                   ((~named[left]) & named[right] & (rank[right] <= 3) & (length[left] >= 150))))
        sample, piece = sample[useful], piece[useful]
        if not len(sample):
            continue
        # Parallel or antiparallel only. Reject perpendicular crossings.
        donor = tree.geometries[piece]
        a = tangent(lines[targets[sample]], pos[sample])
        b = tangent(donor, sh.line_locate_point(donor, points[sample]))
        ok = np.abs((a * b).sum(axis=1)) >= math.cos(math.radians(18))
        sample, right = sample[ok], owner[piece[ok]]
        votes = defaultdict(lambda: defaultdict(int))
        for i, j, bit in zip(targets[sample].tolist(), right.tolist(), seq[sample].tolist()):
            votes[i][j] |= 1 << bit
        for i, count in zip(ids.tolist(), n.tolist()):
            if i not in votes:
                continue
            supports, total = [], 0
            names = defaultdict(int)
            for j, bits in votes[i].items():
                if visible[j] and rank[j] < rank[i]:
                    total |= bits
                    supports.append((j, bits.bit_count()))
                if (not named[i] and named[j] and rank[j] <= 3 and length[i] >= 150
                        and rows[i].attrs.get("way", {}).get("noname") != "yes"):
                    names[name_key(rows[j].name)] |= bits
            if total.bit_count() >= count * .95 and length[i] >= 30:
                overlap[i] = (total.bit_count(), count, sorted(supports))
            # Never replace a source name. A spatial suggestion can be wrong, even with
            # agreement between providers that use the same upstream data.
            candidates = [k for k, v in names.items() if v.bit_count() >= .20 * count]
            if len(candidates) == 1 and names[candidates[0]].bit_count() >= .95 * count:
                k = candidates[0]
                evidence = sorted((j, bits.bit_count()) for j, bits in votes[i].items()
                                  if rank[j] <= 3 and named[j] and name_key(rows[j].name) == k)
                proposals[i] = (names[k].bit_count(), count, evidence)
        if start % 50000 == 0:
            print("Compared", start, "of", len(active), flush=True)
    for i, j in duplicates.items():
        overlap[i] = (1, 1, [(j, 1)])
    return isolated, overlap, proposals
