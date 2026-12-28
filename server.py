import polyline,shutil,functools
from shapely import from_wkb,clip_by_rect
import json, os, sqlite3, time, threading, re, subprocess, math, logging
from pathlib import Path
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
from defusedxml.ElementTree import fromstring
from flask import Flask,request,abort,Response
import valhalla

root=Path(__file__).resolve().parent/'synthetic-test-only'
pack=(root/'pack').resolve()
gps=root/'synthetic.json'
app=Flask(__name__,static_folder='web',static_url_path='')
app.config.update(MAX_CONTENT_LENGTH=8_000_000,TRUSTED_HOSTS=['127.0.0.1'])
lock=threading.Lock()
actor=None
def db():
    return sqlite3.connect(root/'trips.db',timeout=10)
def maps():
    return sqlite3.connect((pack/'map.db').as_uri()+'?mode=ro&immutable=1',uri=True)
def init():
    root.mkdir(parents=True,exist_ok=True)
    with db() as c:
        c.executescript('''pragma journal_mode=WAL;
        create table if not exists trips(id integer primary key,name text,active int);
        create unique index if not exists single_active on trips(active) where active=1;
        create table if not exists pts(trip int,seg int,lat real,lon real,t real,alt real);
        create index if not exists by_trip on pts(trip);
        create table if not exists pins(name text,lat real,lon real);''')
def coord(a,b):
    a,b=float(a),float(b)
    if not (-90<=a<=90 and -180<=b<=180):raise ValueError('Invalid position')
    return a,b
def fix():
    try:
        data=json.loads(gps.read_text())['payload']
        f=data['fix']
        r=data.get('receiver') or {}
        t=f['fixTs']/1000
        if r.get('connected') is False or r.get('fixMode')=='none' or not -2<=time.time()-t<6:return
        return [*coord(f['lat'],f['lng']),t,f.get('alt')]
    except (ValueError,KeyError,OSError,TypeError):return
def sample():
    f=fix()
    if not f:return
    with db() as c:
        c.execute('begin immediate')
        row=c.execute('select id from trips where active=1').fetchone()
        if not row:return
        last=c.execute('select seg,t from pts where trip=? order by rowid desc limit 1',row).fetchone()
        if last and last[1]>=f[2]:return
        seg=last[0]+int(f[2]-last[1]>12) if last else 0
        c.execute('insert into pts values(?,?,?,?,?,?)',(*row,seg,*f))
def record():
    while True:
        try:sample()
        except Exception:logging.exception('Recording failed')
        time.sleep(1)
@app.before_request
def restrict():
    if request.method=='POST' and request.headers.get('X-WA')!='local':abort(403)
@app.get('/')
def home():return app.send_static_file('index.html')
@app.get('/state')
def state():
    with db() as c:
        active=c.execute('select id from trips where active=1').fetchone()
        tail=c.execute('select max(t) from pts where trip=?',(active[0],)).fetchone()[0] if active else None
        return dict(fix=fix(),active=active and active[0],last=tail,date=(pack/'date').read_text().strip() if (pack/'date').exists() else '',pack=(pack/'map.db').exists())
@app.get('/library')
def library():
    with db() as c:return dict(trips=c.execute('select id,name,active from trips order by id desc').fetchall(),pins=c.execute('select * from pins order by rowid desc').fetchall())
@app.post('/record')
def toggle():
    with db() as c:
        if request.json['start']:
            if not fix():abort(409)
            c.execute('insert or ignore into trips(name,active) values(?,1)',(datetime.now().strftime('Drive %d %b %Y %H.%M'),))
        else:c.execute('update trips set active=0 where active=1')
    return state()
@app.post('/pin')
def pin():
    with db() as c:c.execute('insert into pins values(?,?,?)',(request.json['name'][:90],*coord(*request.json['p'])))
    return {}
@app.post('/name/<int:i>')
def rename(i):
    with db() as c:c.execute('update trips set name=? where id=?',(request.json['name'][:100],i))
    return {}
@app.get('/track/<int:i>')
def track(i):
    with db() as c:
        after=int(request.args.get('after',0))
        return c.execute('select rowid,seg,lat,lon from pts where trip=? and rowid>? order by rowid',(i,after)).fetchall()
@app.get('/export/<int:i>.gpx')
def export(i):
    g=ET.Element('gpx',version='1.1',creator='WA Maps',xmlns='http://www.topografix.com/GPX/1/1')
    tr=ET.SubElement(g,'trk')
    prev=None
    with db() as c:
        ET.SubElement(tr,'name').text=c.execute('select name from trips where id=?',(i,)).fetchone()[0]
        for s,a,b,t,h in c.execute('select seg,lat,lon,t,alt from pts where trip=? order by rowid',(i,)):
            if prev!=s:seg=ET.SubElement(tr,'trkseg');prev=s
            pt=ET.SubElement(seg,'trkpt',lat=str(a),lon=str(b))
            if h is not None:ET.SubElement(pt,'ele').text=str(h)
            if t:ET.SubElement(pt,'time').text=datetime.fromtimestamp(t,timezone.utc).isoformat().replace('+00:00','Z')
    return Response(ET.tostring(g,encoding='utf-8'),mimetype='application/gpx+xml',headers={'Content-Disposition':f'attachment; filename=drive-{i}.gpx'})
@app.post('/import')
def ingest():
    try:
        tree=fromstring(request.data)
        with db() as c:
            ident=c.execute('insert into trips values(null,?,0)',((tree.findtext('.//{*}name') or 'Imported GPX')[:100],)).lastrowid
            count=0
            for s,segment in enumerate(tree.findall('.//{*}trkseg')+tree.findall('.//{*}rte')):
                for pt in segment:
                    if pt.tag.split('}')[-1] not in ('trkpt','rtept'):continue
                    a,b=coord(pt.get('lat'),pt.get('lon'))
                    alt=pt.findtext('{*}ele')
                    date=pt.findtext('{*}time')
                    t=datetime.fromisoformat(date.replace('Z','+00:00')).timestamp() if date else None
                    c.execute('insert into pts values(?,?,?,?,?,?)',(ident,s,a,b,t,float(alt) if alt else None))
                    count+=1
            if not count:raise ValueError()
        return dict(id=ident)
    except (ET.ParseError,TypeError,ValueError,OverflowError):abort(400)
@functools.lru_cache(256)
def land_shape(i):
    with maps() as c:return from_wkb(c.execute('select geom from land where rowid=?',(i,)).fetchone()[0])
def land(c,x,y,X,Y,z):
    out=[]
    tol=0.16/(2**max(0,z-4))
    for i, in c.execute('select rowid from land where x1<=? and x2>=? and y1<=? and y2>=? and x2-x1>?',(X,x,Y,y,tol)):
        part=clip_by_rect(land_shape(i),y,x,Y,X).simplify(tol,preserve_topology=False)
        for poly in getattr(part,'geoms',[part]):
            if not poly.is_empty and poly.geom_type=='Polygon':out.append(list(poly.exterior.coords))
    return out
@app.get('/view')
def view():
    x,y,X,Y,z=map(float,request.args['b'].split(','))
    with maps() as c:
        if z<10:
            return dict(land=land(c,x,y,X,Y,z),full=True,rows=c.execute('select kind,name,info,geom from overview where x1<=? and x2>=? and y1<=? and y2>=? and z<=?',(X,x,Y,y,z)).fetchall())
        rows=c.execute('''select kind,name,info,geom from boxes cross join features on features.rowid=boxes.id
        where x1<=? and x2>=? and y1<=? and y2>=? and z<=? order by z limit 6501''',(X,x,Y,y,z)).fetchall()
        return dict(land=land(c,x,y,X,Y,z),full=len(rows)<6501,rows=rows)
@functools.lru_cache(1)
def four_wheel():
    with maps() as c:
        return [(n,i,json.loads(g)) for n,i,g in c.execute("select name,info,geom from features where kind='4wd'")]
@app.get('/near')
def nearby():
    a,b=coord(request.args['a'],request.args['b'])
    scale=math.cos(math.radians(a))
    def d(p):return math.hypot(p[0]-a,(p[1]-b)*scale)*111.2
    results={}
    for name,info,points in four_wheel():
        p=min(points,key=d)
        key=name or (round(p[0],2),round(p[1],2))
        if key not in results or d(p)<results[key][0]:
            results[key]=(d(p),name or 'Unnamed track',info,p)
    return sorted(results.values())[:40]
@app.get('/find')
def find():
    q=' '.join('"'+w+'"*' for w in re.findall(r'\w+',request.args['q'][:80]))
    if not q:return []
    with maps() as c:return c.execute('select name,lat,lon from search where search match ? group by name,round(lat,1),round(lon,1) order by min(rankval),length(name) limit 30',(q,)).fetchall()
@app.post('/route')
def route():
    global actor
    loc=[dict(lat=a,lon=b,radius=60) for a,b in map(lambda p:coord(*p),request.json['points'])]
    if len(loc)!=2:abort(400)
    with lock:
        if not actor:actor=valhalla.Actor(valhalla.get_config(tile_dir=str(pack/'tiles'),tile_extract=''))
        try:
            trip=actor.route(dict(locations=loc,date_time={'type':0},costing='auto',shape_format='polyline6',units='kilometers',costing_options={'auto':{'use_tracks':0,'exclude_unpaved':False}}))['trip']
            leg=trip['legs'][0]
            return dict(shape=polyline.decode(leg['shape'],6),steps=[[m['begin_shape_index'],m['instruction']] for m in leg['maneuvers']],km=trip['summary']['length'])
        except RuntimeError:abort(422)
