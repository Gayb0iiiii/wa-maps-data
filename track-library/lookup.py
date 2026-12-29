"""Search the offline library or export a named selection as GeoJSON with source notices."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3


def query(db, text=None, bbox=None, fourwd=False, primary=False, limit=30):
    where, args, joins = [], [], []
    if text:
        joins.append("JOIN search ON search.rowid=t.id")
        where.append("search MATCH ?")
        args.append('"' + text.replace('"', '""') + '"')
    if bbox:
        w, s, e, n = bbox
        if not -180 <= w <= e <= 180 or not -90 <= s <= n <= 90:
            raise ValueError("Expected west south east north")
        joins.append("JOIN bounds b ON b.id=t.shape_id")
        where.append("b.east>=? AND b.north>=? AND b.west<=? AND b.south<=?")
        args.extend(bbox)
    if primary:
        where.append("t.layer='primary'")
    if not where and not fourwd:
        raise ValueError("Specify a name, area, bounding box or filter")
    src = "fourwd" if fourwd else "tracks"
    sql = f"SELECT t.* FROM {src} t " + " ".join(joins)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += """ ORDER BY t.layer='historical', t.name IS NULL, t.layer!='primary',
              t.name COLLATE NOCASE, t.length_m DESC, t.id LIMIT ?"""
    return db.execute(sql, [*args, limit])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("database", type=Path)
    p.add_argument("text", nargs="?", help="Search a name, route, possible match or settlement")
    p.add_argument("--bbox", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    p.add_argument("--primary", action="store_true", help="Hide historical, review and overlapping references")
    p.add_argument("--fourwd", action="store_true", help="Explicit 4WD tags including recommendations")
    p.add_argument("--limit", type=int, default=30, help="Maximum returned sections, -1 for all")
    p.add_argument("--geojson", type=Path, help="Create a new file. Requires polyline.")
    a = p.parse_args()
    with closing(sqlite3.connect(a.database.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        result = query(db, a.text, a.bbox, a.fourwd, a.primary, a.limit)
        if a.geojson:
            import polyline
            meta = {row[0]: row[1] for row in db.execute("SELECT * FROM metadata")}
            meta["credits"] = [dict(r) for r in db.execute("SELECT * FROM sources")]
            with a.geojson.open("x", encoding="utf8") as f:
                f.write('{"type":"FeatureCollection","metadata":'+json.dumps(meta)+',"features":[')
                for i, row in enumerate(result):
                    props = dict(row)
                    pts = polyline.decode(props.pop("polyline6"), 6, geojson=True)
                    props["attrs"] = json.loads(props["attrs"])
                    if i:
                        f.write(",")
                    json.dump(dict(type="Feature",properties=props,
                                   geometry=dict(type="LineString",coordinates=pts)), f)
                f.write("]}\n")
        else:
            print("Reference only. Check access, closures and conditions separately.")
            for r in result:
                note = " · check restrictions" if r["caution"] else ""
                possible = " · possible "+r["suggestion"] if r["suggestion"] else ""
                print(f"{r['display_name']}{possible} | {r['key']} | {r['area']} | "
                      f"{r['length_m']/1000:.2f} km | {r['layer']} | {r['fourwd_tag'] or '–'}{note}")


if __name__ == "__main__":
    main()
