"""Read-only field diagnostics after native validation. Never decide acceptance here.

Valhalla 3.9.3 (5c7f918e61306521d79cc4496d40c19c5305fa4b), little-endian
Linux x86-64, baldr/{graphtileheader,complexrestriction}.h. Offsets here
are absolute in a tile, unlike the existing body-relative byte ranges.
"""
from struct import unpack_from


def header_class(a, b):
    if a[:272] == b[:272]:
        return 'equal'
    if (len(a) < 272 or len(b) < 272 or a[:88] != b[:88] or a[96:272] != b[96:272]
            or a[16:22] != b'3.9.3\0'):
        return 'other'
    if a[88:94] == b[88:94]:
        return 'build_id_only'
    if a[94:96] == b[94:96]:
        return 'checksum_only'
    return 'checksum_and_build_id'


# Only date fields qualify for the hypothesis. In particular via_count
# shares a byte with dow, and probability starts immediately after end_mins.
DATE_FIELDS = (
    (0, 47, 17, 'begin_date_hours'), (1, 46, 1, 'dt_type'),
    (1, 47, 17, 'end_date_hours'), (2, 21, 7, 'dow'),
    (2, 28, 6, 'begin_mins'), (2, 34, 6, 'end_mins'),
)


def sections(data):
    if (len(data) < 272 or data[16:22] != b'3.9.3\0'
            or unpack_from('<I', data, 224)[0] != len(data)):
        return None
    fwd, rev, end = unpack_from('<III', data, 96)
    # The start can be four bytes off an eight-byte boundary. Each
    # fixed record and its via list still occupy whole 64-bit words.
    if (272 <= fwd <= rev <= end <= len(data) and fwd % 4 == 0
            and (rev-fwd) % 8 == 0 and (end-rev) % 8 == 0):
        return fwd, rev, end
    return None


def restriction_analysis(a, b):
    """Walk both sections in lockstep and account for every changed body bit."""
    unknown = dict(classification='unclassified')
    layout = sections(a)
    if not layout or len(a) != len(b) or layout != sections(b):
        return unknown
    fwd, rev, end = layout
    left, right = memoryview(a), memoryview(b)
    other = left[272:fwd] != right[272:fwd] or left[end:] != right[end:]
    changed, samples = 0, []
    for section, pos, stop in (('forward', fwd, rev), ('reverse', rev, end)):
        while pos < stop:
            if pos + 24 > stop:
                return unknown
            x, y = unpack_from('<QQQ', a, pos), unpack_from('<QQQ', b, pos)
            vias = (x[2] >> 16) & 31
            nxt = pos + 24 + 8 * vias
            if nxt > stop or vias != (y[2] >> 16) & 31:
                return unknown
            if left[pos:nxt] != right[pos:nxt]:
                changed += 1
                timed = bool((x[0] | y[0]) & (1 << 46))
                diff = [i ^ j for i, j in zip(x, y)]
                fields = []
                for word, start, width, name in DATE_FIELDS:
                    bits = ((1 << width) - 1) << start
                    if diff[word] & bits:
                        fields.append(name)
                        diff[word] &= ~bits
                if any(diff) or left[pos+24:nxt] != right[pos+24:nxt]:
                    fields.append('other')
                    other = True
                if timed:
                    other = True
                if len(samples) < 16:
                    samples.append(dict(section=section, offset=pos, timed=timed, fields=fields))
            pos = nxt
    return dict(classification='inactive_datetime_only' if changed and not other else 'other_or_active',
                changed_records=changed, records=samples)
