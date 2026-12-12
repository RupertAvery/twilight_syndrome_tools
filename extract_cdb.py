#!/usr/bin/env python3
"""Find every .CDB file in a PS1 BIN/CUE image and copy it out, keeping the
disc's folder layout (e.g. DAT/FONT/KFONT.CDB -> OUT/DAT/FONT/KFONT.CDB).

usage:
  python extract_cdb.py GAME.cue [-o OUTDIR] [--list] [--all]

  -o OUTDIR   output folder (default: "cdb" next to this script)
  --list      only print the disc's file tree, extract nothing
  --all       extract every file on the disc, not only *.CDB
"""
import argparse
import os
import re
import struct
import sys

RAW = 2352
USER = 2048


class Disc:
    """Read 2048-byte user-data sectors out of a raw BIN track."""

    def __init__(self, bin_path, mode):
        self.f = open(bin_path, "rb")
        if mode in ("MODE2/2352",):
            self.raw, self.hdr = RAW, 24      # sync(12) + header(4) + subheader(8)
        elif mode in ("MODE1/2352",):
            self.raw, self.hdr = RAW, 16
        elif mode in ("MODE1/2048", "MODE2/2048"):
            self.raw, self.hdr = USER, 0
        else:
            raise SystemExit(f"unsupported track mode {mode}")

    def read(self, lba, count=1):
        out = bytearray()
        for n in range(count):
            self.f.seek((lba + n) * self.raw + self.hdr)
            out += self.f.read(USER)
        return bytes(out)

    def read_file(self, lba, size):
        sectors = (size + USER - 1) // USER
        return self.read(lba, sectors)[:size]


def parse_cue(cue_path):
    """Return (bin_path, mode) of the first data track."""
    base = os.path.dirname(os.path.abspath(cue_path))
    bin_path = mode = None
    with open(cue_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r'\s*FILE\s+"?(.+?)"?\s+BINARY', line, re.I)
            if m and bin_path is None:
                bin_path = os.path.join(base, m.group(1))
            m = re.match(r"\s*TRACK\s+\d+\s+(\S+)", line, re.I)
            if m and mode is None and m.group(1).upper() != "AUDIO":
                mode = m.group(1).upper()
    if not bin_path or not mode:
        raise SystemExit("could not find a data track in the cue sheet")
    return bin_path, mode


def walk(disc, lba, size, path=""):
    """Yield (path, lba, size, is_dir) for an ISO9660 directory tree."""
    data = disc.read(lba, (size + USER - 1) // USER)
    off = 0
    while off < len(data):
        rec_len = data[off]
        if rec_len == 0:                       # pad to next sector
            off = (off // USER + 1) * USER
            continue
        ext_lba, = struct.unpack_from("<I", data, off + 2)
        ext_size, = struct.unpack_from("<I", data, off + 10)
        flags = data[off + 25]
        name_len = data[off + 32]
        name = data[off + 33:off + 33 + name_len]
        off += rec_len
        if name in (b"\0", b"\1"):             # "." and ".."
            continue
        name = name.decode("ascii", "replace").split(";")[0]
        full = f"{path}/{name}" if path else name
        if flags & 2:
            yield full, ext_lba, ext_size, True
            yield from walk(disc, ext_lba, ext_size, full)
        else:
            yield full, ext_lba, ext_size, False


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cue")
    ap.add_argument("-o", "--out", default=os.path.join(here, "cdb"))
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    bin_path, mode = parse_cue(args.cue)
    disc = Disc(bin_path, mode)
    pvd = disc.read(16)
    if pvd[1:6] != b"CD001":
        raise SystemExit("no ISO9660 primary volume descriptor at sector 16")
    root = pvd[156:156 + 34]
    root_lba, = struct.unpack_from("<I", root, 2)
    root_size, = struct.unpack_from("<I", root, 10)
    print(f"volume: {pvd[40:72].decode('ascii', 'replace').strip()}  ({mode})")

    found = 0
    for path, lba, size, is_dir in walk(disc, root_lba, root_size):
        if is_dir:
            if args.list:
                print(f"  {path}/")
            continue
        wanted = args.all or path.upper().endswith(".CDB")
        if args.list:
            print(f"  {path:40} lba={lba:7} size={size:10}{'  <- CDB' if path.upper().endswith('.CDB') else ''}")
            continue
        if not wanted:
            continue
        dst = os.path.join(args.out, *path.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(disc.read_file(lba, size))
        found += 1
        print(f"  {path:40} {size:10} bytes")
    if not args.list:
        print(f"{found} file(s) written to {args.out}")


if __name__ == "__main__":
    sys.exit(main())
