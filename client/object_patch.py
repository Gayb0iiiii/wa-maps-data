"""One bounded copy/literal stream. Never interpret map or routing fields."""
import gzip
import struct

from protocol import MIB, integer, require, sha

MAGIC = b'WAD1'
OP = struct.Struct('>II')
LITERAL = 0xffffffff
MAX_OPS = 1 << 20


def decode(base, stream, size):
    require(integer(len(base), 128*MIB) and integer(size, 128*MIB)
            and len(stream) <= 128*MIB and stream.startswith(MAGIC), 'invalid delta header')
    pos = len(MAGIC)
    out = bytearray()
    count = 0
    while pos < len(stream):
        count += 1
        require(count <= MAX_OPS and len(stream)-pos >= OP.size, 'invalid delta operation')
        offset, n = OP.unpack_from(stream, pos)
        pos += OP.size
        require(0 < n <= size-len(out), 'invalid delta output length')
        if offset == LITERAL:
            require(n <= len(stream)-pos, 'truncated literal')
            out.extend(memoryview(stream)[pos:pos+n])
            pos += n
        else:
            require(offset+n <= len(base), 'copy outside donor')
            out.extend(memoryview(base)[offset:offset+n])
    require(len(out) == size, 'incomplete delta')
    return out


def restore_object(base, stream, target):
    raw = decode(base, stream, target['raw_size'])
    require(sha(raw) == target['raw_sha256'], 'delta target raw hash mismatch')
    obj = gzip.compress(raw, compresslevel=5, mtime=0)
    require(len(obj) == target['size'] and sha(obj) == target['sha256'],
            'delta target gzip mismatch')
    return obj
