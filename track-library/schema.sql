PRAGMA foreign_keys=ON;
PRAGMA user_version=1;

CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE sources(
    source TEXT PRIMARY KEY, title TEXT, url TEXT, licence TEXT, attribution TEXT,
    edition TEXT, input_sha256 TEXT
) WITHOUT ROWID;
CREATE TABLE shapes(
    id INTEGER PRIMARY KEY, polyline6 TEXT NOT NULL, length_m REAL NOT NULL CHECK(length_m>0),
    latitude REAL NOT NULL, longitude REAL NOT NULL
);
CREATE VIRTUAL TABLE bounds USING rtree(id, west, east, south, north);
CREATE TABLE segments(
    id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, source TEXT REFERENCES sources, source_id TEXT,
    part INTEGER NOT NULL, shape_id INTEGER NOT NULL REFERENCES shapes,
    name TEXT, area TEXT NOT NULL, area_km REAL NOT NULL, kind TEXT NOT NULL,
    surface TEXT, fourwd_tag TEXT,
    caution INTEGER NOT NULL, baseline INTEGER NOT NULL, separated_100m INTEGER NOT NULL,
    layer TEXT NOT NULL CHECK(layer IN ('primary','alternate','historical','review')),
    suggestion TEXT, attrs TEXT NOT NULL
);
CREATE TABLE names(
    segment INTEGER REFERENCES segments, label TEXT NOT NULL, role TEXT NOT NULL,
    source TEXT REFERENCES sources, source_id TEXT NOT NULL,
    PRIMARY KEY(segment,label,role,source,source_id)
) WITHOUT ROWID;
CREATE TABLE matches(
    segment INTEGER REFERENCES segments, purpose TEXT NOT NULL, other_key TEXT NOT NULL,
    samples_hit INTEGER NOT NULL, samples_total INTEGER NOT NULL, combined_hits INTEGER NOT NULL,
    PRIMARY KEY(segment,purpose,other_key)
) WITHOUT ROWID;
CREATE TABLE guides(title TEXT PRIMARY KEY, url TEXT, aliases TEXT) WITHOUT ROWID;
CREATE TABLE quarantine(key TEXT PRIMARY KEY, reason TEXT, wkt TEXT) WITHOUT ROWID;
CREATE VIRTUAL TABLE search USING fts5(labels, area, content='', tokenize='unicode61 remove_diacritics 2');
CREATE VIEW tracks AS
SELECT s.*,g.polyline6,g.latitude,g.longitude,g.length_m,
       CASE WHEN name IS NULL THEN 'Unnamed near '||area||' · '||key ELSE name END AS display_name,
       'unknown' AS public_access, 'unknown' AS closure_status
FROM segments s JOIN shapes g ON g.id=s.shape_id;
CREATE VIEW overlay AS SELECT * FROM tracks WHERE layer='primary';
CREATE VIEW fourwd AS SELECT * FROM tracks WHERE fourwd_tag IN ('yes','only','recommended','4WD');
