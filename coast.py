import sqlite3,json,sys
from shapely.ops import linemerge
from shapely.geometry import MultiLineString,Polygon
from shapely import make_valid
db=sqlite3.connect(sys.argv[1])
coasts=linemerge(MultiLineString([json.loads(g) for g, in db.execute("select geom from features where kind='coastline'")]))
main,*islands=sorted(coasts.geoms,key=lambda x:-x.length)
assert main.coords[0][1]>128 and main.coords[-1][1]>128
db.execute("create table land(x1,x2,y1,y2,geom)")
for i,line in enumerate([main]+islands):
    p=list(line.coords)
    if i==0:p.extend([(p[-1][0],140),(p[0][0],140)])
    elif not line.is_ring:continue
    shape=make_valid(Polygon(p))
    a,b,c,d=shape.bounds
    db.execute('insert into land values(?,?,?,?,?)',(b,d,a,c,shape.wkb))
db.commit()
