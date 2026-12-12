# Twilight Syndrome Kyuumei-hen — CDB tools

A tool to extract CDBs from an ISO and extract assets from CDBs

# Requirements 

Python 3.8+, no extra packages.

# Usage

```
python extract_cdb.py "Twilight Syndrome - Kyuumei-hen (Japan).cue"   # -> cdb\DAT\...\*.CDB
python unpack_cdb.py                                                  # cdb\ -> extracted\
```

| Script | Purpose |
|---|---|
| `extract_cdb.py CUE [-o DIR] [--list] [--all]` | Reads the ISO9660 filesystem straight from the BIN and copies every `.CDB` out, keeping the disc's folders. `--list` prints the disc tree; `--all` extracts every file. |
| `unpack_cdb.py [SRC] [-o DIR] [--no-png] [-j N]` | Unpacks every CDB under `SRC` (default `cdb`) into `DIR` (default `extracted`), mirroring the folders: `extracted\DAT\CAP5\W5LINK\...` |
| `cdblib.py` | Shared code: CDB table, decompressor, TIM parser, PNG writer. |

## Output per CDB
- `NN.<kind>`: raw entry (`vab` sound bank, `seq` music, `spu` audio, `tms`/`bgp`/`psdb` containers, `txt`, `tim`, `bin`)
- `NN_SSS.tim` + `.png`: every image (transparency = PSX colour 0; `_pK.png` = alternate palettes)
- `screens\NN_A-B.png`: 320x240 backgrounds rebuilt from their 64px / 160px strips
- `NN_font.png`, `NN_glyphs.bin`, `NN_palette.bin`: KFONT font sheets
- `NN_frames\SSS.png`, `NN_sheet.png`: AFRM/SIKFORM character animation frames + contact sheet;
  `NN_frames\palette_variants.png` shows frame 0 under every palette, `palettes.bin` holds them raw
- `NN_data\SSS.bin`: decompressed non-image streams (event scripts/text, raw frame pixels)
- `manifest.json`: bpp, size, VRAM position and source of everything

## Format notes
- **CDB**: sector 0 = `u16 start_sector, u16 sector_count` pairs (2048-byte sectors), ended by start 0.
  `HITO\SIKFORM.CDB` uses `u32` pairs instead (detected automatically).
- **Compression**: chain of streams, each ending with `FF`. Control byte `c`:
  `00-7F` literal c+1 · `80-BF` run of c-125 · `C0-DF` copy c-188 from distance (u16 BE) · `E0-EF` arithmetic run c-220 (step, start).
- Most compressed streams are standard PSX **TIM** files.
- **PSDB2.4**: `u32 count`, `count × u32` offsets, `count` flag bytes (1 = compressed), then the streams.
- **TMS / BGP / HIM 6-8**: header and tables with compressed TIMs embedded; found by signature scan.
- **AFRM / SIKFORM frames** (`PSDB2.4` / `PSDB2.0`): item 0 = `u16 count` + one `u16` ID per item;
  512-byte items = 256-colour palettes (first = normal, others = lighting variants);
  the rest = headerless 8bpp pixels, shape decided by size:

  | Bytes | Size | Content |
  |---|---|---|
  | 16384 | 128x128 | character frames (most) |
  | 14336 | 128x112 | shorter frames |
  | 8192 | 64x128 | shadow-figure silhouettes |
  | 30720 | 128x240 | tall effect sprites (reaching hand) |
  | 2048 | 32x64 | small object (16 px column) |

  Entries without palettes (AFRM 16-40, SIKFORM 6-19) borrow the file's first palette set;
  this was checked visually against every other palette in the file.

## Still unknown
- Which palette the game really picks for frames in palette-less entries: a few frames
  (e.g. the end of SIKFORM 10) come out in wrong colours with the borrowed palette.
- 2048-byte frame shape is a best guess (32x64 gives a clean, centred shape).
- `TMS` / `BGP` header tables (probably sprite placement / animation data).
- `CAP7\K7LINK` 00-02: uncompressed data that looks like raw 16-bit pixels.

Format research builds on kkHAIKE/twilight_syndrome (CDB + compression) and
UUSWDUU/twilight-syndrome-kyuumei-translation-kit.

# Disclaimer

I did not write any line of code.

This was built by Claude using Opus 5.5 and tested on a Redump image of the game.

One prompt:

```
use references

https://github.com/kkHAIKE/twilight_syndrome

https://github.com/UUSWDUU/twilight-syndrome-kyuumei-translation-kit

Help me decode the CDB format and see if there are any image formats

This is a PS1 game
```