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
- `NN_data\SSS.bin`: decompressed non-image streams (event scripts/text, AFRM/SIKFORM frame data)
- `manifest.json`: bpp, size, VRAM position and source of everything

## Format notes
- **CDB**: sector 0 = `u16 start_sector, u16 sector_count` pairs (2048-byte sectors), ended by start 0.
- **Compression**: chain of streams, each ending with `FF`. Control byte `c`:
  `00-7F` literal c+1 · `80-BF` run of c-125 · `C0-DF` copy c-188 from distance (u16 BE) · `E0-EF` arithmetic run c-220 (step, start).
- Most compressed streams are standard PSX **TIM** files.
- **PSDB2.4**: `u32 count`, `count × u32` offsets, `count` flag bytes (1 = compressed), then the streams.
- **TMS / BGP / HIM 6-8**: header and tables with compressed TIMs embedded; found by signature scan.

## Still unknown
- `HITO\AFRM`, `HITO\SIKFORM`: PSDB of 512-byte palettes + 16 KB pixel blocks with no TIM header (animation frames, size unknown).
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