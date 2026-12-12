"""Shared helpers for Twilight Syndrome Kyuumei-hen (PS1) CDB archives.

CDB container (sector = 2048 bytes)
  sector 0 : table of (u16 start_sector, u16 sector_count) little-endian pairs,
             terminated by start_sector == 0.
  entries  : whole sectors, zero padded.

Entry payloads are either raw data (VAB / SEQ / SPU audio / BGP / TMS ...) or a
chain of compressed streams. Each stream uses the game's RLE/LZ codec and ends
with 0xFF. Most streams decode to standard PSX TIM images.

Codec control byte c:
  00-7F  literal: copy next c+1 bytes
  80-BF  run: repeat next byte c-125 times
  C0-DF  back-reference: copy c-188 bytes, distance = next u16 big-endian
  E0-EF  arithmetic run: c-220 bytes, params (step, start)
  FF     end of stream
"""
import struct
import zlib

SECTOR = 2048


# ------------------------------------------------------------------ CDB
def _table(buf, fmt):
    size = struct.calcsize(fmt)
    table, off = [], 0
    while off + size <= SECTOR:
        start, count = struct.unpack_from(fmt, buf, off)
        if start == 0:
            break
        table.append((start, count))
        off += size
    return table


def _table_fits(table, buf):
    return bool(table) and max(s + c for s, c in table) * SECTOR <= len(buf) + SECTOR \
        and any(c for _, c in table)


def read_table(buf):
    """Return [(start_sector, sector_count), ...] from a CDB image.

    Most CDBs use u16 pairs; some (e.g. HITO/SIKFORM.CDB) use u32 pairs.
    """
    t16 = _table(buf, "<HH")
    if _table_fits(t16, buf) and all(c for _, c in t16[:1]):
        return t16
    t32 = _table(buf, "<II")
    return t32 if _table_fits(t32, buf) else t16


def read_entries(buf):
    """Yield (index, raw_bytes_with_trailing_zeros_stripped)."""
    for idx, (start, count) in enumerate(read_table(buf)):
        data = buf[start * SECTOR:(start + count) * SECTOR]
        yield idx, data.rstrip(b"\0")


# ------------------------------------------------------------------ codec
def rle_decode(d, i=0, limit=1 << 22):
    """Decode one stream starting at d[i]. Returns (out, next_i, ok)."""
    r = bytearray()
    n = len(d)
    try:
        while i < n:
            c = d[i]
            i += 1
            if c < 0x80:
                c += 1
                r += d[i:i + c]
                i += c
            elif c < 0xC0:
                r += bytes([d[i]]) * (c - 125)
                i += 1
            elif c < 0xE0:
                c -= 188
                dist = (d[i] << 8) | d[i + 1]
                i += 2
                if dist == 0 or dist > len(r):
                    return r, i, False
                s = len(r) - dist
                for k in range(c):
                    r.append(r[s + k])
            elif c < 0xF0:
                c -= 220
                step, base = d[i], d[i + 1]
                i += 2
                r += bytes((base + j * step) & 0xFF for j in range(c))
            elif c == 0xFF:
                return r, i, True
            else:
                return r, i, False
            if len(r) > limit:
                return r, i, False
    except IndexError:
        pass
    return r, i, False


def decode_chain(d, start=0):
    """Decode consecutive streams. Returns (list_of_streams, end_offset)."""
    out, i = [], start
    while i < len(d):
        if not any(d[i:i + 16]):
            break
        s, j, ok = rle_decode(d, i)
        if not ok or not s:
            break
        out.append(s)
        i = j
    return out, i


# ------------------------------------------------------------------ TIM
def parse_tim(d):
    """Parse a PSX TIM. Returns dict or None."""
    if len(d) < 20:
        return None
    magic, flag = struct.unpack_from("<II", d, 0)
    if magic != 0x10 or flag & ~0xF or (flag & 7) > 3:
        return None
    bpp = (4, 8, 16, 24)[flag & 7]
    off = 8
    tim = {"bpp": bpp, "clut": None}
    try:
        if flag & 8:
            ln, x, y, w, h = struct.unpack_from("<I4H", d, off)
            tim["clut"] = {"x": x, "y": y, "w": w, "h": h,
                           "data": struct.unpack_from(f"<{w * h}H", d, off + 12)}
            off += ln
        ln, x, y, w, h = struct.unpack_from("<I4H", d, off)
    except struct.error:
        return None
    pix = d[off + 12:off + 12 + w * h * 2]
    if len(pix) != w * h * 2 or (bpp in (4, 8) and not tim["clut"]):
        return None
    tim.update(x=x, y=y, iw=w, height=h, pix=pix, end=off + 12 + w * h * 2,
               width=(w * 2 // 3) if bpp == 24 else (w * 16 // bpp))
    return tim


def color15(v, alpha=False):
    r, g, b = v & 31, (v >> 5) & 31, (v >> 10) & 31
    a = 0 if (alpha and v == 0) else 255
    return bytes(((r << 3) | (r >> 2), (g << 3) | (g >> 2), (b << 3) | (b >> 2), a))


def tim_rows(tim, clut_row=0, alpha=False):
    """Return a list of RGBA row byte strings."""
    bpp, w, h, pix = tim["bpp"], tim["width"], tim["height"], tim["pix"]
    stride = tim["iw"] * 2
    pal = None
    if bpp in (4, 8):
        cl = tim["clut"]
        base = clut_row * cl["w"]
        n = 16 if bpp == 4 else 256
        pal = [color15(cl["data"][base + k], alpha) if base + k < len(cl["data"])
               else b"\0\0\0\xff" for k in range(n)]
    rows = []
    for y in range(h):
        line = pix[y * stride:(y + 1) * stride]
        if bpp == 4:
            row = b"".join(pal[b & 15] + pal[b >> 4] for b in line)
        elif bpp == 8:
            row = b"".join(pal[b] for b in line)
        elif bpp == 16:
            row = b"".join(color15(line[k] | line[k + 1] << 8, alpha)
                           for k in range(0, len(line), 2))
        else:
            row = b"".join(bytes(line[k:k + 3]) + b"\xff" for k in range(0, w * 3, 3))
        rows.append(row[:w * 4])
    return rows


# ------------------------------------------------------------------ PNG
def write_png(path, w, h, rows):
    """Write RGBA rows (list of bytes, each w*4 long) as PNG."""
    raw = b"".join(b"\0" + r for r in rows)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 6)))
        f.write(chunk(b"IEND", b""))
