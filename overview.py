import sqlite3,json,sys
from shapely.geometry import MultiLineString
from shapely.ops import linemerge
db=sqlite3.connect(sys.argv[1])
db.execute('create table overview(z,kind,name,info,geom,x1,x2,y1,y2)')
for z,k in db.execute("select distinct z,kind from features where z<10"):
    if k=='place':
        db.execute("insert into overview select z,kind,name,info,geom,x1,x2,y1,y2 from features join boxes on features.rowid=id where kind='place' and z<10")
        continue
    lines=[json.loads(g) for g, in db.execute('select geom from features where kind=? and z=?',(k,z))]
    merged=linemerge(MultiLineString(lines))
    for l in getattr(merged,'geoms',[merged]):
        if l.length<.002:continue
        a,b,c,d=l.bounds
        db.execute('insert into overview values(?,?,?,?,?,?,?,?,?)',(z,k,'','',json.dumps(list(l.simplify(.0006).coords)),b,d,a,c))
db.commit()
