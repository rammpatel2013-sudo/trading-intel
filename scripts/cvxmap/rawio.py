"""Incremental reader for the collector's raw_YYYYMMDD.ndjson.gz (2026-11-14, O2 / code audit B1).

stdlib only (the cockpit scripts stay importable on their own). The collector appends ONE gzip
member per record (gzip.open(path, "at") + one json line + "\\n"), so a reader can remember the byte
offset of the last complete member and decompress only what came after it.

    lines, off, line0 = read_lines(path, off, line0)

returns the complete lines after byte ``off`` as (line_no, text) pairs - line numbers continue from
``line0``, exactly as ``enumerate(gzip.open(path, "rt"))`` would number them - plus the new offset
and line number to pass next time. Only whole members whose text ends in "\\n" move the offset; a
half-written member (or a line the collector has not finished) is left for the next call, where
``gzip.open`` would raise EOFError. From offset 0 the lines are the same lines gzip gives
(a CRLF line end reads as LF, as in gzip "rt" - the NAS collector writes LF; a file written by
Windows text mode has CRLF, fixed 2026-11-14 after the o2 ship tests failed on the laptop).
Same idea as extraw.read_new (Straddle / Constellation feeds) and wide_feed.RawReader (Orbs).
"""
import os
import sys
import zlib

CHUNK = 1 << 20
MAGIC = b"\x1f\x8b\x08"
STUCK = 16 << 20     # compressed bytes with no member end = not a half-written record, a broken one


def resync(path, start):
    """Byte offset of the next GOOD gzip member at or after ``start`` (2026-11-30).

    A power cut in the middle of an append leaves a cut-off member in the file; the collector then appends
    good members after it. Every reader stopped at the cut-off member and returned the same offset forever
    (11/30: live.json / flow / Orbs / straddle / whales froze until 423 bytes were cut out by hand).
    A good member = starts with the gzip magic, decompresses to its end, and its text ends in a line end.
    None when there is no such member yet (then the broken bytes may simply be the record being written)."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    with open(path, "rb") as fh:
        pos = start
        while pos < size:
            fh.seek(pos)
            blob = fh.read(CHUNK)
            if not blob:
                return None
            i = blob.find(MAGIC)
            if i < 0:
                if len(blob) < CHUNK:
                    return None
                pos += len(blob) - 2          # the magic may straddle two chunks
                continue
            cand = pos + i
            fh.seek(cand)
            dz, text, ok = zlib.decompressobj(31), bytearray(), False
            while True:
                data = fh.read(CHUNK)
                if not data:
                    break
                try:
                    text += dz.decompress(data)
                except zlib.error:
                    break
                if dz.eof:
                    ok = bool(text) and text.endswith(b"\n")
                    break
                if len(text) > 8 * STUCK:
                    break
            if ok:
                return cand
            pos = cand + 1
    return None


def _skip_note(path, a, b):
    print("rawio: skipped %d broken bytes at %d in %s" % (b - a, a, os.path.basename(path)), file=sys.stderr)


def read_lines(path, offset=0, line0=0):
    if not os.path.exists(path):
        return [], offset, line0
    out = []
    good_off, good_line = offset, line0
    with open(path, "rb") as fh:
        fh.seek(offset)
        dz = zlib.decompressobj(31)
        buf = bytearray()   # text decompressed since the last clean boundary
        pend = 0            # compressed bytes read since the last clean boundary
        while True:
            data = fh.read(CHUNK)
            if not data:
                break
            while data:
                try:
                    buf += dz.decompress(data)
                except zlib.error:
                    return _after_break(path, out, good_off, good_line)
                if not dz.eof:
                    pend += len(data)
                    break
                rest = dz.unused_data
                pend += len(data) - len(rest)
                if not buf or buf.endswith(b"\n"):     # member ends on a line end: a clean boundary
                    for ln in bytes(buf).split(b"\n")[:-1]:
                        if ln.endswith(b"\r"):              # CRLF line end -> same text gzip "rt" gives
                            ln = ln[:-1]
                        out.append((good_line, ln.decode("utf-8", "replace")))
                        good_line += 1
                    good_off += pend
                    pend = 0
                    buf = bytearray()
                dz = zlib.decompressobj(31)
                data = rest
    if pend > STUCK:
        return _after_break(path, out, good_off, good_line)
    return out, good_off, good_line


def _after_break(path, out, good_off, good_line):
    """The member at ``good_off`` is broken: jump to the next good one, if the file has one."""
    nxt = resync(path, good_off + 1)
    if nxt is None:
        return out, good_off, good_line            # nothing good after it yet: keep what was good
    _skip_note(path, good_off, nxt)
    more, off, line = read_lines(path, nxt, good_line)
    return out + more, off, line
