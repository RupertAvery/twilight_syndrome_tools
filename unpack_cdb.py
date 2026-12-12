#!/usr/bin/env python3
"""Unpack Twilight Syndrome Kyuumei-hen CDB archives into an "extracted" tree.

Every *.CDB found under SRC is unpacked to OUT/<same folders>/<NAME>/ :

  NN.<kind>            raw entry NN (kind = vab, seq, bgp, tms, psdb, txt, tim, bin ...)
  NN_SSS.tim / .png    TIM image SSS found in entry NN (decompressed)
  NN_SSS_pK.png        same image drawn with CLUT row K (when a TIM has several)
  NN_data/SSS.bin      decompressed streams that are not TIMs (scripts, frames ...)
  NN_font.png          font sheet (16x16 4bpp glyphs), plus NN_glyphs.bin / NN_palette.bin
  screens/NN_A-B.png   320x240 backgrounds rebuilt from 64px / 160px strips
  manifest.json        what came from where

usage:
  python unpack_cdb.py [SRC] [-o OUT] [--no-png] [-j JOBS]
    SRC   folder (searched recursively) or a single .CDB  (default: ./cdb)
    OUT   default: ./extracted
"""
import argparse
import json
import os
import re
import struct
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdblib import (read_entries, decode_chain, rle_decode, parse_tim, tim_rows,
                    color15, write_png)

# compressed stream that decodes to a TIM header: lit(10) run0x3 lit(flag) run0x3
RLE_TIM_SIG = re.compile(rb"\x00\x10\x80\x00\x00[\x00-\x0b]\x80\x00")
RAW_TIM_SIG = re.compile(rb"\x10\x00\x00\x00[\x00-\x03\x08-\x0b]\x00\x00\x00")
MAX_CLUT_ROWS = 16


def kind_of(d):
    for magic, kind in ((b"pBAV", "vab"), (b"pQES", "seq"), (b"BGP ", "bgp"),
                        (b"TMS ", "tms"), (b"PSDB", "psdb"), (b"/* ", "txt")):
        if d.startswith(magic):
            return kind
    if parse_tim(d):
        return "tim"
    if not any(d[:16]):
        return "spu"          # SPU-ADPCM sample data starts with a zero block
    return "bin"


# ------------------------------------------------------------------ payload discovery
def items_psdb(d):
    """PSDB2.4: magic(8) u32 count, count*u32 offsets, count flag bytes (1 = compressed)."""
    n, = struct.unpack_from("<I", d, 8)
    if n == 0 or 12 + 5 * n > len(d):
        return None
    offs = list(struct.unpack_from(f"<{n}I", d, 12))
    flags = d[12 + 4 * n:12 + 5 * n]
    ends = offs[1:] + [len(d)]
    out = []
    for o, e, fl in zip(offs, ends, flags):
        if not (0 < o <= len(d)):
            continue
        if fl:
            s, _, ok = rle_decode(d, o)
            if ok and s:
                out.append(s)
                continue
        out.append(d[o:e])
    return out


def next_signature(d, pos):
    """Offset of the next raw or compressed TIM signature at/after pos, or None."""
    hits = [m.start() for m in (RLE_TIM_SIG.search(d, pos), RAW_TIM_SIG.search(d, pos)) if m]
    return min(hits) if hits else None


def valid_rle_tim(d, pos):
    s, _, ok = rle_decode(d, pos)
    return ok and parse_tim(s) is not None


def walk_items(d):
    """Walk an entry, collecting raw TIMs and compressed stream chains.

    At each position: a raw TIM is taken as-is; a chain of compressed streams is
    accepted if it runs to the end of the entry / zero padding, or yields a TIM.
    Anything else (unknown headers such as TMS/BGP) is skipped up to the next
    TIM signature.
    """
    out, pos, n = [], 0, len(d)
    while pos < n:
        if not any(d[pos:pos + 16]):                    # zero padding
            while pos < n and d[pos] == 0:
                pos += 1
            continue
        t = parse_tim(d[pos:]) if d[pos] == 0x10 else None
        if t:
            out.append(d[pos:pos + t["end"]])
            pos += t["end"]
            continue
        streams, ends, end, resume = [], [], pos, None
        while end < n and any(d[end:end + 16]):
            s, j, ok = rle_decode(d, end)
            if not ok or not s:
                break
            if not parse_tim(s):
                # junk decoded from a header must not swallow a real TIM stream
                resume = next((m.start() for m in RLE_TIM_SIG.finditer(d, end + 1, j)
                               if valid_rle_tim(d, m.start())), None)
                if resume is not None:
                    break
            streams.append(s)
            ends.append(j)
            end = j
        if resume is not None:
            if any(parse_tim(s) for s in streams):
                out += streams
            pos = resume
            continue
        ends_clean = end >= n - 4 or not any(d[end:end + 16])
        if streams and ends_clean:
            out += streams
            pos = end
            continue
        last_tim = max((k for k, s in enumerate(streams) if parse_tim(s)), default=-1)
        if last_tim >= 0:                                # keep up to the last TIM only
            out += streams[:last_tim + 1]
            pos = ends[last_tim]
            continue
        nxt = next_signature(d, pos + 1)
        if nxt is None:
            break
        pos = nxt
    return out


def find_items(d, kind):
    if kind == "psdb":
        r = items_psdb(d)
        if r is not None:
            return r
    if kind in ("vab", "seq", "spu", "txt"):
        return []
    return walk_items(d)


# ------------------------------------------------------------------ outputs
def is_font(items):
    return len(items) > 50 and sum(len(s) == 128 for s in items[1:]) > 0.9 * (len(items) - 1) \
        and len(items[0]) <= 512 and len(items[0]) % 2 == 0


def write_font(odir, nn, items, want_png):
    pal_raw = bytes(items[0])
    glyphs = [s for s in items[1:] if len(s) == 128]
    open(os.path.join(odir, f"{nn}_palette.bin"), "wb").write(pal_raw)
    open(os.path.join(odir, f"{nn}_glyphs.bin"), "wb").write(b"".join(glyphs))
    if want_png:
        pal = [color15(v) for v in struct.unpack(f"<{len(pal_raw) // 2}H", pal_raw)][:16]
        pal += [b"\0\0\0\xff"] * (16 - len(pal))
        pal[0] = b"\0\0\0\0"
        cols = 32
        rows = [bytearray(cols * 64) for _ in range(((len(glyphs) + cols - 1) // cols) * 16)]
        for gi, g in enumerate(glyphs):
            gx, gy = gi % cols * 16, gi // cols * 16
            for y in range(16):
                for x in range(8):
                    b = g[y * 8 + x]
                    p = (gx + 2 * x) * 4
                    rows[gy + y][p:p + 8] = pal[b & 15] + pal[b >> 4]
        write_png(os.path.join(odir, f"{nn}_font.png"), cols * 16, len(rows), [bytes(r) for r in rows])
    return {"kind": "font", "glyphs": len(glyphs)}


# Headerless 8bpp animation frames in HITO/AFRM.CDB and HITO/SIKFORM.CDB
# (PSDB containers: item 0 = ID table, 512-byte items = 256-colour palettes,
#  everything else = raw 8bpp pixels whose size gives the frame shape).
FRAME_SHAPES = {16384: (128, 128), 14336: (128, 112), 8192: (64, 128),
                30720: (128, 240), 2048: (32, 64)}


def is_frame_set(items):
    return len(items) > 2 and sum(len(s) in FRAME_SHAPES for s in items) >= 0.5 * len(items)


def frame_palettes(items):
    return [bytes(s) for s in items if len(s) == 512]


def write_frames(odir, nn, items, want_png, fallback_pals):
    """Entries without their own palettes borrow the first palette set of the
    same CDB (verified visually for AFRM entries 16-40: same character)."""
    pals = frame_palettes(items)
    borrowed = not pals
    if borrowed:
        pals = fallback_pals
    if not pals:
        return {"kind": "frames", "frames": 0, "note": "no palette available"}
    fdir = os.path.join(odir, f"{nn}_frames")
    os.makedirs(fdir, exist_ok=True)
    if not borrowed:
        open(os.path.join(fdir, "palettes.bin"), "wb").write(b"".join(pals))
    frames = [(k, s) for k, s in enumerate(items) if len(s) in FRAME_SHAPES]
    rec = {"kind": "frames", "frames": len(frames), "palettes": len(pals),
           "palette_source": "borrowed: first palette set in this CDB" if borrowed else "own"}
    if not want_png:
        return rec
    pal = [color15(v, alpha=True) for v in struct.unpack("<256H", pals[0])]
    rendered = []
    for k, s in frames:
        w, h = FRAME_SHAPES[len(s)]
        rows = [b"".join(pal[b] for b in s[y * w:(y + 1) * w]) for y in range(h)]
        write_png(os.path.join(fdir, f"{k:03}.png"), w, h, rows)
        rendered.append((w, h, rows))
    # contact sheet, 16 per row, cells sized to the largest frame
    cw, ch, cols = max(r[0] for r in rendered), max(r[1] for r in rendered), 16
    sheet = [bytearray(cols * cw * 4) for _ in range(((len(rendered) + cols - 1) // cols) * ch)]
    for i, (w, h, rows) in enumerate(rendered):
        gx, gy = i % cols * cw, i // cols * ch
        for y in range(h):
            sheet[gy + y][gx * 4:(gx + w) * 4] = rows[y]
    write_png(os.path.join(odir, f"{nn}_sheet.png"), cols * cw, len(sheet), [bytes(r) for r in sheet])
    # one frame under every palette (lighting variants)
    w, h = FRAME_SHAPES[len(frames[0][1])]
    strip = [bytearray(len(pals) * w * 4) for _ in range(h)]
    for p, praw in enumerate(pals):
        pp = [color15(v, alpha=True) for v in struct.unpack("<256H", praw)]
        for y in range(h):
            strip[y][p * w * 4:(p + 1) * w * 4] = b"".join(pp[b] for b in frames[0][1][y * w:(y + 1) * w])
    write_png(os.path.join(fdir, "palette_variants.png"), len(pals) * w, h, [bytes(r) for r in strip])
    return rec


def stitch(odir, nn, tims):
    """tims: [(stream_no, tim)] in order. Join 240-high strips into 320-wide screens."""
    made, acc = [], []
    for sno, t in tims:
        if t["height"] != 240 or t["width"] not in (64, 160) or (acc and acc[0][1]["width"] != t["width"]):
            acc = []
            if t["height"] != 240 or t["width"] not in (64, 160):
                continue
        acc.append((sno, t))
        if sum(a[1]["width"] for a in acc) == 320:
            parts = [tim_rows(a[1]) for a in acc]
            rows = [b"".join(p[y] for p in parts) for y in range(240)]
            name = f"{nn}_{acc[0][0]:03}-{acc[-1][0]:03}.png"
            os.makedirs(os.path.join(odir, "screens"), exist_ok=True)
            write_png(os.path.join(odir, "screens", name), 320, 240, rows)
            made.append(name)
            acc = []
    return made


def unpack_one(job):
    cdb_path, odir, want_png = job
    os.makedirs(odir, exist_ok=True)
    buf = open(cdb_path, "rb").read()
    manifest = []
    fallback_pals = None          # first PSDB palette set, computed on demand
    for idx, d in read_entries(buf):
        nn = f"{idx:02}"
        if not d:
            manifest.append({"entry": idx, "kind": "empty"})
            continue
        kind = kind_of(d)
        open(os.path.join(odir, f"{nn}.{kind}"), "wb").write(d)
        rec = {"entry": idx, "kind": kind, "size": len(d), "raw": f"{nn}.{kind}"}
        items = find_items(d, kind)
        if items and is_font(items):
            rec.update(write_font(odir, nn, items, want_png))
            manifest.append(rec)
            continue
        if kind == "psdb" and is_frame_set(items):
            if fallback_pals is None:
                fallback_pals = next((p for p in (frame_palettes(items_psdb(e) or [])
                                                  for _, e in read_entries(buf)
                                                  if e.startswith(b"PSDB")) if p), [])
            rec.update(write_frames(odir, nn, items, want_png, fallback_pals))
        tims, data = [], 0
        for sno, s in enumerate(items):
            t = parse_tim(s)
            if not t:
                ddir = os.path.join(odir, f"{nn}_data")
                os.makedirs(ddir, exist_ok=True)
                open(os.path.join(ddir, f"{sno:03}.bin"), "wb").write(s)
                data += 1
                continue
            base = f"{nn}_{sno:03}"
            open(os.path.join(odir, base + ".tim"), "wb").write(s)
            tims.append((sno, t))
            img = {"stream": sno, "bpp": t["bpp"], "w": t["width"], "h": t["height"],
                   "vram": [t["x"], t["y"]], "file": base + ".png"}
            if t["clut"]:
                img["clut_rows"] = t["clut"]["h"]
            if want_png:
                strip = t["height"] == 240
                write_png(os.path.join(odir, base + ".png"), t["width"], t["height"],
                          tim_rows(t, 0, alpha=not strip))
                if t["clut"] and t["bpp"] in (4, 8):
                    ncol = 16 if t["bpp"] == 4 else 256
                    npal = min(len(t["clut"]["data"]) // ncol, MAX_CLUT_ROWS)
                    for k in range(1, npal):
                        t2 = dict(t, clut=dict(t["clut"], data=t["clut"]["data"][k * ncol:]))
                        write_png(os.path.join(odir, f"{base}_p{k}.png"), t["width"], t["height"],
                                  tim_rows(t2, 0, alpha=not strip))
            rec.setdefault("images", []).append(img)
        if data:
            rec["data_streams"] = data
        if want_png and tims:
            screens = stitch(odir, nn, tims)
            if screens:
                rec["screens"] = screens
        manifest.append(rec)
    with open(os.path.join(odir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    n_img = sum(len(r.get("images", [])) for r in manifest)
    n_scr = sum(len(r.get("screens", [])) for r in manifest)
    n_frm = sum(r.get("frames", 0) for r in manifest)
    return (f"{os.path.relpath(cdb_path)}: {len(manifest)} entries, {n_img} images, "
            f"{n_scr} screens, {n_frm} frames")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?", default=os.path.join(here, "cdb"))
    ap.add_argument("-o", "--out", default=os.path.join(here, "extracted"))
    ap.add_argument("--no-png", action="store_true", help="only write .tim/.bin, skip PNG rendering")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count())
    args = ap.parse_args()

    if os.path.isfile(args.src):
        root, files = os.path.dirname(os.path.abspath(args.src)), [os.path.abspath(args.src)]
    else:
        root = os.path.abspath(args.src)
        files = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(root)
                       for f in fs if f.upper().endswith(".CDB"))
    if not files:
        raise SystemExit(f"no .CDB files under {args.src}")

    jobs = []
    for f in files:
        rel = os.path.relpath(f, root)
        odir = os.path.join(args.out, os.path.splitext(rel)[0])
        jobs.append((f, odir, not args.no_png))
    # biggest first so the pool stays busy
    jobs.sort(key=lambda j: -os.path.getsize(j[0]))
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for line in pool.map(unpack_one, jobs):
            print(line)
    print(f"done -> {args.out}")


if __name__ == "__main__":
    main()
