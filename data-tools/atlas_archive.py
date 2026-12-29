"""Build the flat Westward atlas ZIP strictly from verified v1 objects."""
import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
import zipfile


# Use the same checkout's verifier even when invoked outside a feed build.
_spec = importlib.util.spec_from_file_location(
    'wa_protocol', Path(__file__).resolve().parents[1] / 'client' / 'protocol.py')
protocol = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(protocol)

MAX_ZIP = 48_000_000
MAX_RAW = 112_000_000


def build(objects: Path, files: dict, dest: Path) -> dict:
    """Create a new file and return its digest for the signed sources field.

    Encode the raw bytes, never the transport object. An identical file may
    reuse a predecessor's gzip with different compression settings or mtime.
    """
    protocol.require(objects.is_dir() and not objects.is_symlink(), 'invalid atlas object directory')
    keys = sorted(k for k in files if k.startswith('atlas/'))
    protocol.require({'atlas/index.json', 'atlas/overview.json'} <= files.keys(),
                     'missing atlas index or overview')
    total = 0
    for key in keys:
        entry = files[key]
        protocol.require(protocol.KEY.fullmatch(key), 'unsafe atlas member')
        protocol.require(all(isinstance(entry.get(k), str) and protocol.HASH.fullmatch(entry[k])
                             for k in ('sha256', 'raw_sha256')) and
                         protocol.integer(entry.get('size'), 128 * protocol.MIB) and
                         protocol.integer(entry.get('raw_size'), MAX_RAW), 'bad atlas hash or raw size')
        total += entry['raw_size']
        protocol.require(total <= MAX_RAW, 'atlas raw byte limit exceeded')

    # Write privately and create the requested name only after all validation,
    # including the final central directory. Never overwrite another artifact.
    with tempfile.NamedTemporaryFile(dir=dest.parent) as tmp:
        with zipfile.ZipFile(tmp, 'w', allowZip64=False) as archive:
            for key in keys:
                entry = files[key]
                raw = protocol.verify_object(objects / (entry['sha256'] + '.gz'), entry)
                info = zipfile.ZipInfo(key.removeprefix('atlas/'), (1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
                protocol.require(tmp.tell() <= MAX_ZIP, 'atlas ZIP byte limit exceeded')
        size = tmp.tell()
        protocol.require(size <= MAX_ZIP, 'atlas ZIP byte limit exceeded')
        tmp.seek(0)
        digest = hashlib.file_digest(tmp, 'sha256').hexdigest()
        os.link(tmp.name, dest)
    return {'sha256': digest, 'size': size}
