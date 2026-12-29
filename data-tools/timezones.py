"""Pinned Valhalla 3.9.3 timezone input. Never synthesize a regional boundary."""
from contextlib import closing
import hashlib
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit, urljoin
import zipfile

import requests

# Same 1970 + oceans dataset as scripts/valhalla_build_timezones at 5c7f918e.
URL = ('https://github.com/evansiroky/timezone-boundary-builder/releases/download/'
       '2026f/timezones-with-oceans-1970.shapefile.zip')
SHA = '1e9829c867229c1cbc9ebd20a3d77211e63e54e20376583b056f642802dcc3d3'
LENGTH = 77208520
FILES = {'dbf': 24690, 'prj': 145, 'shp': 115445628, 'shx': 2532}
LAYER = 'combined-shapefile-with-oceans-1970.'
SOURCE = dict(url=URL, sha256=SHA, bytes=LENGTH, version='2026f', licence='ODbL-1.0',
              attribution='Timezone Boundary Builder and OpenStreetMap contributors')
TOWNS = [(115.86,-31.95), (117.883,-35.026), (117.35,-34.96), (122.24,-17.96),
         (128.74,-15.77)]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(path):
    check(path.is_file() and not path.is_symlink() and path.stat().st_size == LENGTH,
          'timezone archive length or type')
    with path.open('rb') as stream:
        check(hashlib.file_digest(stream,'sha256').hexdigest() == SHA, 'timezone archive SHA-256')


def fetch(path):
    """Only the pinned GitHub release and a verified GitHub asset redirect."""
    for attempt in range(3):
        try:
            with requests.Session() as session:
                session.trust_env = False
                url = URL
                for _ in range(4):
                    parsed = urlsplit(url)
                    check(url == URL or (parsed.scheme == 'https' and not parsed.fragment and
                          parsed.netloc in ('release-assets.githubusercontent.com','objects.githubusercontent.com')),
                          'foreign timezone URL')
                    with session.get(url,stream=True,allow_redirects=False,timeout=(10,60),
                                     headers={'Accept-Encoding':'identity'}) as res:
                        if res.is_redirect:
                            url = urljoin(url, res.headers['Location'])
                            continue
                        if res.status_code in (429,500,502,503,504):
                            raise requests.RequestException('temporary response')
                        check(res.status_code == 200 and res.headers.get('Content-Encoding','identity') == 'identity'
                              and int(res.headers.get('Content-Length', -1)) == LENGTH,
                              'timezone asset transport')
                        with path.open('xb') as dst:
                            for chunk in res.iter_content(256*1024):
                                check(dst.tell()+len(chunk) <= LENGTH, 'oversized timezone input')
                                dst.write(chunk)
                        verify(path)
                        return
                raise ValueError('timezone redirect limit')
        except requests.RequestException:
            path.unlink(missing_ok=True)
            if attempt == 2:
                raise RuntimeError('timezone asset unavailable') from None
            time.sleep(2**attempt)


def probe_database(db):
    check(db.execute('PRAGMA integrity_check').fetchall()==[('ok',)], 'timezone SQLite integrity')
    check(db.execute('SELECT count(*),count(DISTINCT tzid) FROM tz_world').fetchone()==(304,304),
          'incomplete timezone inventory')
    for lon,lat,area in [(*p,'Australia/Perth') for p in TOWNS]+[(128.886,-31.677,'Australia/Eucla')]:
        rows=db.execute('SELECT tzid FROM tz_world WHERE ROWID IN '
            "(SELECT ROWID FROM SpatialIndex WHERE f_table_name='tz_world' "
            "AND search_frame=MakePoint(?,?,4326)) AND ST_Contains(geom,MakePoint(?,?,4326))=1",
            (lon,lat,lon,lat)).fetchall()
        check(rows==[(area,)],'missing or ambiguous routing timezone')


def prepare(cache, work):
    archive=cache/(SHA+'.zip')
    if not archive.exists() and not archive.is_symlink():
        with TemporaryDirectory(dir=cache) as tmp:
            source=Path(tmp)/'source.zip'
            fetch(source)
            source.rename(archive)
    verify(archive)
    target=work/'tz_world.sqlite'
    check(not target.exists() and not target.is_symlink(), 'timezone staging conflict')
    with TemporaryDirectory(dir=work) as tmp:
        with zipfile.ZipFile(archive) as z:
            names={LAYER+ext for ext in FILES}
            check(len(z.infolist())==len(names) and set(z.namelist())==names, 'unexpected timezone members')
            for ext, size in FILES.items():
                entry=z.getinfo(LAYER+ext)
                check(entry.orig_filename==LAYER+ext and entry.file_size==size, 'bad timezone member')
                with z.open(entry) as source, (Path(tmp)/('source.'+ext)).open('xb') as out:
                    shutil.copyfileobj(source,out)
        database=Path(tmp)/'zones.sqlite'
        with closing(sqlite3.connect(database)) as db:
            db.enable_load_extension(True)
            try:
                db.load_extension('/usr/lib/x86_64-linux-gnu/mod_spatialite.so')
            finally:
                db.enable_load_extension(False)
            # Read only verified shapes via the installed SpatiaLite module.
            shape=str(Path(tmp)/'source').replace("'", "''")
            check(db.execute('SELECT InitSpatialMetaData(1)').fetchone()==(1,), 'spatial metadata')
            db.execute(f"CREATE VIRTUAL TABLE boundaries USING VirtualShape('{shape}', 'UTF-8', 4326)")
            db.execute('CREATE TABLE tz_world (TZID TEXT UNIQUE NOT NULL)')
            check(db.execute("SELECT AddGeometryColumn('tz_world','geom',4326,'MULTIPOLYGON','XY',1)").fetchone()==(1,),
                  'timezone schema')
            db.execute('INSERT INTO tz_world(TZID,geom) SELECT tzid,CastToMultiPolygon(geometry) '
                       'FROM boundaries ORDER BY pkuid')
            db.execute('DROP TABLE boundaries')
            check(db.execute("SELECT CreateSpatialIndex('tz_world','geom')").fetchone()==(1,),
                  'timezone index')
            db.commit()
            probe_database(db)
        database.rename(target)
    return target
