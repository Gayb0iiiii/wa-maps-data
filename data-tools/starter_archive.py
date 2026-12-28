"""Fetch a single immutable public atlas for the isolated Ubuntu validation job."""
import argparse
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
from io import BytesIO
import json
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from atlas_identity import verified_atlas


INVENTORY = Path(__file__).resolve().parents[1] / 'baseline-inventory.json'
INVENTORY_SHA256 = 'f633e73b2691b4db1817053f57cf28cc4c77c95c2fc4bdab98b8b488a2752715'
COMMIT = 'd24811af2c21a1eab58ffdcd09553c23a51e6fc7'
ZIP_SIZE = 7_865_312
ZIP_SHA256 = 'b2f1abf084904b09f04f95c44f09109369749c0adfe0543d91fed60467152964'


def inventory(data):
    if sha256(data).hexdigest() != INVENTORY_SHA256:
        raise ValueError('unexpected starter inventory SHA-256')
    files = json.loads(data)['files']
    atlas = {name: entry for name, entry in files.items() if name.startswith('atlas/')}
    if len(atlas) != 274 or sum(entry['raw_size'] for entry in atlas.values()) != 17_995_923:
        raise ValueError('incomplete starter inventory')
    return atlas


def request_path():
    if not re.fullmatch('[a-f0-9]{40}', COMMIT):
        raise ValueError('expected full staging commit')
    return f'/Gayb0iiiii/wa-maps-data/{COMMIT}/validation-starter/starter-atlas.zip'


def checked_body(stream):
    data = stream.read(ZIP_SIZE + 1)
    if len(data) != ZIP_SIZE:
        raise ValueError(f'starter ZIP length mismatch, received {len(data)} bytes within read bound')
    if sha256(data).hexdigest() != ZIP_SHA256:
        raise ValueError('starter ZIP SHA-256 mismatch')
    return data


def download():
    # No credentials, URL overrides, automatic redirects or fallback to a branch tip.
    path = request_path()
    connection = HTTPSConnection('raw.githubusercontent.com', timeout=60)
    try:
        connection.request('GET', path, headers={'Accept-Encoding': 'identity'})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f'starter ZIP returned HTTP {response.status}')
        if response.headers.get('Content-Encoding', 'identity') != 'identity':
            raise ValueError('unexpected starter ZIP encoding')
        if response.headers.get('Content-Length', str(ZIP_SIZE)) != str(ZIP_SIZE):
            raise ValueError('unexpected starter ZIP Content-Length')
        return checked_body(response)
    finally:
        connection.close()


def unpack(data, files, target):
    """Write only known JSON names to a private sibling, then expose the complete atlas."""
    expected = {key.removeprefix('atlas/'): value for key, value in files.items()}
    if not expected or any(not re.fullmatch(r'(?:index|overview|[0-9]{1,2}-[0-9]{3})\.json', n)
                           for n in expected):
        raise ValueError('unsafe starter inventory path')
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    with ZipFile(BytesIO(data)) as z, TemporaryDirectory(dir=target.parent) as temp:
        infos = z.infolist()
        if len(infos) != len(expected) or set(z.namelist()) != set(expected):
            raise ValueError('starter ZIP has missing, extra, duplicate or unsafe names')
        staging = Path(temp) / 'atlas'
        staging.mkdir(mode=0o700)
        for info in infos:
            name = info.filename
            entry = expected[name]
            if (info.orig_filename != name or info.create_system != 3
                    or not stat.S_ISREG(info.external_attr >> 16)
                    or info.flag_bits & 1 or info.compress_type != ZIP_DEFLATED
                    or info.file_size != entry['raw_size']):
                raise ValueError(f'invalid starter ZIP member type or size for {name}')
            with z.open(info) as stream:
                raw = stream.read(entry['raw_size'] + 1)
            if len(raw) != entry['raw_size'] or sha256(raw).hexdigest() != entry['raw_sha256']:
                raise ValueError(f'starter raw hash or size mismatch for {name}')
            # Use the same per-object compression as regions.py, independent of the ZIP.
            packed = gzip.compress(raw, compresslevel=5, mtime=0)
            if len(packed) != entry['size'] or sha256(packed).hexdigest() != entry['sha256']:
                raise ValueError(f'starter regional gzip mismatch for {name}')
            (staging / name).write_bytes(raw)
        verified_atlas(staging, files)
        staging.rename(target)


def stage(cache):
    files = inventory(INVENTORY.read_bytes())
    cache.mkdir(mode=0o700)
    starter = cache / 'starter'
    starter.mkdir(mode=0o700)
    print(f'Fetching public WA starter at {COMMIT}', flush=True)
    unpack(download(), files, starter / 'atlas')
    print(f'Verified {ZIP_SIZE} bytes, SHA-256 {ZIP_SHA256}, {len(files)} raw and gzip entries')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, required=True)
    stage(parser.parse_args().cache)
