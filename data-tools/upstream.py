"""Server-only WA OSM cache. Usage: python3 upstream.py /path/outside/git

Use anonymous Geofabrik HTTPS, exact regional replication headers and bounded
transfers. Geofabrik offers an MD5 sidecar for dated snapshots. Its regional
.osc.gz stream has no detached digest. Validate its origin, sequence, time,
gzip CRC and XML before merging, retaining local SHA-256 audit hashes.
These are transport/integrity checks, not a source signature.
"""
import argparse
from contextlib import closing
import datetime as dt
import fcntl
import gzip
import hashlib
import io
import json
import re
import tempfile
import time
import zlib
from pathlib import Path
from xml.etree.ElementTree import ParseError

import osmium
import requests
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

BASE = 'https://download.geofabrik.de/australia-oceania/australia/western-australia'
STREAM = BASE + '/updates'
LATEST = BASE + '/western-australia-latest.osm.pbf'
MAX_PBF = 512 * 1024**2
MAX_XML = 32 * 1024**2
MAX_STEPS = 14
LICENSE_URL = 'https://opendatacommons.org/licenses/odbl/1-0/'
ERRORS = (ValueError, OSError, KeyError, TypeError, RuntimeError, EOFError, zlib.error,
          ParseError, DefusedXmlException, requests.RequestException)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha_file(path, algo='sha256'):
    with path.open('rb') as f:
        return hashlib.file_digest(f, algo).hexdigest()


def get(url, cap=4096, path=None):
    """Only allow a redirect from the latest PBF to the same region's dated file."""
    require(url.startswith(BASE + '/'), 'unexpected source')
    for attempt in range(3):
        try:
            with requests.Session() as session:
                session.auth = lambda request: request  # never load .netrc credentials
                session.headers.update({'User-Agent': 'WA-Maps-data/1.0 (regional cache)',
                                        'Accept-Encoding': 'identity'})
                resolved = url
                args = dict(stream=True, timeout=(12, 60), allow_redirects=False)
                if url == LATEST:
                    with session.head(url, **args) as head:
                        if head.is_redirect:
                            resolved = head.headers['Location']
                            require(re.fullmatch(re.escape(BASE) + r'/western-australia-\d{6}\.osm\.pbf',
                                                 resolved), 'unexpected snapshot location')
                        else:
                            require(head.status_code == 200, 'latest PBF unavailable')
                with session.get(resolved, **args) as resp:
                    resp.raise_for_status()
                    require(resp.status_code == 200, 'unexpected status')
                    require(resp.headers.get('Content-Encoding', 'identity') == 'identity',
                            'unexpected HTTP content encoding')
                    size = int(resp.headers.get('Content-Length', -1))
                    require(size <= cap, 'source exceeds size cap')
                    count = 0
                    with path.open('wb') if path else io.BytesIO() as dst:
                        for chunk in resp.iter_content(256 * 1024):
                            count += len(chunk)
                            require(count <= cap, 'source exceeds size cap')
                            dst.write(chunk)
                        require(count > 0 and size in (-1, count), 'truncated response')
                        body = None if path else dst.getvalue()
                    validators = {k: resp.headers.get(k) for k in ('Last-Modified', 'ETag')}
                    return body, dict(url=resolved, bytes=count, validators=validators)
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def check_licence():
    """Fail closed if the public regional index stops declaring ODbL 1.0."""
    index, _ = get(BASE + '/index.html', 512 * 1024)
    text = ' '.join(index.decode('utf-8').lower().split())
    link = (r"""href=["']https?://opendatacommons\.org/licenses/odbl/(?:1-0/)?["']>"""
            r'\s*license:\s*odbl 1\.0\s*</a>')
    require(re.search(link, text) and 'openstreetmap contributors' in text,
            'regional licence changed or unrecognised')


def timecheck(timestamp):
    require(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', timestamp), 'invalid timestamp')
    when = dt.datetime.fromisoformat(timestamp)
    require(when <= dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5), 'future watermark')
    return timestamp


def seqpath(n):
    require(type(n) is int and 0 <= n <= 999999999, 'invalid regional sequence')
    digits = f'{n:09}'
    return f'{STREAM}/{digits[:3]}/{digits[3:6]}/{digits[6:]}'


def state(n=None):
    raw, _ = get(STREAM + '/state.txt' if n is None else seqpath(n) + '.state.txt')
    entries = {}
    for line in raw.decode('ascii').splitlines():
        if line and not line.startswith('#'):
            key, value = line.split('=', 1)
            require(key not in entries, 'duplicate replication key')
            entries[key] = value.replace(r'\:', ':')
    seq = int(entries['sequenceNumber'])
    seqpath(seq)
    require(n is None or n == seq, 'wrong replication sequence')
    return seq, timecheck(entries['timestamp'])


def header(path):
    with osmium.io.Reader(str(path)) as reader:
        h = reader.header()
        require(not h.has_multiple_object_versions, 'history file')
        require(h.get('sorting') == 'Type_then_ID', 'unsorted PBF')
        url = h.get('osmosis_replication_base_url').rstrip('/')
        require(url in (STREAM, BASE + '-updates'), 'incompatible replication origin')
        seq = int(h.get('osmosis_replication_sequence_number'))
        seqpath(seq)
        return seq, timecheck(h.get('osmosis_replication_timestamp'))


def md5_sidecar(url):
    data, _ = get(url + '.md5')
    digest, name = data.decode('ascii').split()
    require(re.fullmatch('[a-fA-F0-9]{32}', digest) and name == url.rsplit('/', 1)[1],
            'invalid snapshot validator')
    return digest.lower()


def checked_snapshot(path, meta, digest, remote):
    require(sha_file(path, 'md5') == digest, 'snapshot checksum mismatch')
    require(path.stat().st_size == meta['bytes'], 'snapshot size mismatch')
    seq, stamp = header(path)
    if remote is not None:
        require((seq, stamp) == remote, 'snapshot and replication state disagree')
    return dict(sequence=seq, timestamp=stamp, sha256=sha_file(path), md5=digest,
                method='snapshot', replication_url=STREAM, **meta)


def change(seq, prev_stamp):
    sequence, new_stamp = state(seq)
    require(sequence == seq and new_stamp > prev_stamp, 'non-sequential change')
    data, meta = get(seqpath(seq) + '.osc.gz', 8 * 1024**2)
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        xml = f.read(MAX_XML + 1)
    require(len(xml) <= MAX_XML, 'oversized change')
    root = ElementTree.fromstring(xml, forbid_dtd=True)
    require(root.tag == 'osmChange' and root.get('version') == '0.6', 'unexpected change format')
    for action in root:
        require(action.tag in ('create', 'modify', 'delete'), 'unexpected operation')
        for item in action:
            require(item.tag in ('node', 'way', 'relation') and int(item.attrib['id']) > 0,
                    'unexpected feature')
            require(timecheck(item.attrib['timestamp']) <= new_stamp, 'future feature')
    return xml, dict(sequence=seq, timestamp=new_stamp, sha256=hashlib.sha256(data).hexdigest(), **meta)


def merge(base, target, start, remote):
    """Apply one fully validated contiguous interval; never accept a prefix."""
    seq, stamp = start
    require(0 < remote[0] - seq <= MAX_STEPS, 'diff interval out of bounds')
    require(state(seq) == start, 'cached base no longer matches regional history')
    reader = osmium.MergeInputReader()
    changes = []
    budget = 128 * 1024**2
    for n in range(seq + 1, remote[0] + 1):
        xml, record = change(n, stamp)
        require(record['sequence'] == n and record['timestamp'] > stamp, 'discontinuous stream')
        stamp = record['timestamp']
        budget -= len(xml)
        require(budget >= 0, 'change interval too large')
        reader.add_buffer(xml, 'osc')
        changes.append(record)
    require(stamp == remote[1], 'final state changed during replication')
    h = osmium.io.Header()
    h.set('sorting', 'Type_then_ID')
    h.set('osmosis_replication_base_url', STREAM)
    h.set('osmosis_replication_sequence_number', str(remote[0]))
    h.set('osmosis_replication_timestamp', stamp)
    with osmium.io.Reader(str(base)) as src, closing(osmium.io.Writer(str(target), h)) as dst:
        reader.apply_to_reader(src, dst, False)
    require(header(target) == remote, 'merged header mismatch')
    require(0 < target.stat().st_size <= MAX_PBF, 'merged size outside limit')
    return dict(sequence=remote[0], timestamp=stamp, sha256=sha_file(target),
                bytes=target.stat().st_size, url=STREAM, replication_url=STREAM,
                method='diffs', changes=changes, base_sha256=sha_file(base))


def cache_state(base, meta):
    require(meta['sha256'] == sha_file(base) and meta['bytes'] == base.stat().st_size,
            'cached base hash or size mismatch')
    actual = header(base)
    require(actual == (meta['sequence'], meta['timestamp']), 'cached base header mismatch')
    return actual


def check_progress(candidate, floor):
    """A regional sequence identifies one effective time, even after a cache loss."""
    if floor is None:
        return
    seq, stamp = candidate['sequence'], candidate['timestamp']
    old_seq, old_stamp = floor['sequence'], timecheck(floor['timestamp'])
    seqpath(old_seq)
    require(seq >= old_seq and stamp >= old_stamp, 'regional sequence or clock regressed')
    require((seq == old_seq) == (stamp == old_stamp), 'conflicting regional watermark')


def refresh(cache, work, *, predecessor=None):
    """Caller holds cache lock. A torn two-file cache always fails the next hash check."""
    base, record = cache / 'wa.osm.pbf', cache / 'state.json'
    target = work / 'candidate.osm.pbf'
    check_licence()
    latest_md5 = md5_sidecar(LATEST)
    reason = None
    try:
        remote = state()
    except ERRORS as err:
        reason = 'replication unavailable: ' + type(err).__name__
        remote = None
    floor = None
    cached_timestamp = None
    unchanged = False
    ready = None
    if record.exists():
        try:
            prev = json.loads(record.read_bytes())
            # A surviving record still bounds a replacement snapshot. Never
            # use its bytes as a diff base without the full cache check.
            cached_timestamp = timecheck(prev['timestamp'])
            seqpath(prev['sequence'])
            floor = prev
            start = cache_state(base, prev)
            if remote is not None and start == remote and latest_md5 == prev['latest_md5']:
                unchanged = True
                ready = prev
            elif remote is not None:
                ready = merge(base, target, start, remote)
                require(md5_sidecar(LATEST) == latest_md5 and state() == remote,
                        'upstream advanced during merge')
        except ERRORS as err:
            ready = None
            reason = 'cache or change chain rejected: ' + type(err).__name__
    if ready is None:
        _, meta = get(LATEST, MAX_PBF, target)
        digest = md5_sidecar(meta['url'])
        require(digest == latest_md5, 'snapshot moved or conflicting validators')
        ready = checked_snapshot(target, meta, digest, remote)
        if reason:
            ready['fallback'] = reason
    if floor is None and cached_timestamp is not None:
        # Retain clock protection even if the sequence field alone is corrupt.
        require(ready['timestamp'] >= cached_timestamp, 'source clock regressed')
    check_progress(ready, floor)
    check_progress(ready, predecessor)
    if unchanged:
        return dict(ready, poll='unchanged', license_url=LICENSE_URL)
    ready.update(latest_md5=latest_md5, license='ODbL-1.0', license_url=LICENSE_URL,
                 attribution='© OpenStreetMap contributors via Geofabrik')
    temp = work / 'state.json'
    temp.write_text(json.dumps(ready, sort_keys=True, indent=2) + '\n', encoding='utf8')
    target.replace(base)
    temp.replace(record)
    return dict(ready, poll='updated')


def run(cache, *, predecessor=None):
    cache = Path(cache).resolve()
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (cache / 'refresh.lock').open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=cache, prefix='refresh-') as temp:
            return refresh(cache, Path(temp), predecessor=predecessor)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('cache', type=Path)
    print(json.dumps(run(cli.parse_args().cache), sort_keys=True))
