# Block Breaker Deluxe — Asset Formats Reference

This document summarizes the binary layouts handled by `bbd1tools` across **Regular (Modern J2ME)**, **Legacy (J2ME)**, and **Midnight Challenge (PC)** editions.

---

## 1. Regular (Modern J2ME)

Used by newer 240×320 / 240×400 / 320×240 builds (e.g. X1i, W810i, KP500, E71).

### Container Archives
Most assets live in Gameloft pack archives (`/l`, `/s`, `/d1`, `/si`, `/sm`, `/smg`, `/sb`, `/bg`, `/snd`, `/sl`, `/hst`):
* **Header:** `uint16 LE` entry count + `uint32 LE` offset table + concatenated entry payloads.
* **Sprites (`/d1`, `/si`, `/sm`, `/smg`, `/sb`):** `BBD1Sprite` (BSprite indexed or PNG-atlas format). Some entries are paired with a separate 4-bit alpha map entry in the same archive.

### Levels (`/l`)
* Each entry in `/l` stores a level grid (brick plane + bonus/trigger plane).
* Brick dimensions default to `19×10` px (or the rendered frame size of `/si[2]`).
* Special bricks: dice (`/smg[3]`) and card suits (`/smg[4]`).

### Strings (`/s`) & Fonts (`/d1`)
* `/s` stores pairs of `(text_blob, offset_table)` per language. Single-language builds (e.g. KP500) may omit the offset table and rely on `0x00` terminators.
* Control bytes inside strings: `0x01 <pal>` (`{PAL:x}` / `0xFF` = `{PAL:RST}`) and `0x02 <glyph>` (`{G:x}`).
* `/d1[0..2]` are the three font BSprites (HUD, Small, Large).
* `/d1[7]` or `/d1[8]` is the 256-byte **Font Glyph Map** (`b.a`) mapping byte codes `0..255` to FMod/module indices.

### Backgrounds
Resolved in order:
1. Standalone root PNGs (`/bg01`..`/bg06`)
2. Packed PNGs inside `/bg`
3. Six 42 px vertical strips (`/bg0X0`..`/bg0X5`) stitched into a single image.

---

## 2. Legacy (J2ME)

Used by early 128×116, 128×128, 128×160, 208×208, and 352×416 builds.

### Level Format (`/levels.dat`, `/l`, or `/r0[0]`)
All Legacy variants share the same binary level container:
* **Container:** `uint16 LE` count + `uint32 LE[count]` relative start offsets + level payloads.
* **Per-Level Payload (`5 + 2 × width × height` bytes):**
 * `byte[0]`: `offset_x` (horizontal cell offset)
 * `byte[1]`: `offset_y` (vertical cell offset)
 * `byte[2]`: `width` (columns)
 * `byte[3]`: `height` (rows)
 * `byte[4]`: `extra_byte`
 * Next `w × h` bytes: Brick IDs (`0..29`)
 * Next `w × h` bytes: Bonus / Switch trigger IDs (`1..20` power-ups, `29` gift, `30..89` switch actions).

### Variant Architectures

| Variant | Detection Files | Sprites & Backgrounds | Strings |
|:--- |:--- |:--- |:--- |
| **Legacy v1** (N80) | `/levels.dat` + `*.bsprite` | Standalone `.bsprite` files; BGs stitched from `bg0X.bsprite` + `bg1X.bsprite` | `*.str` (`uint16 count` + `[uint16 len][bytes]`) |
| **Legacy Packed** (6230i) | `/r0` + `/r2` | `/r0[0]` levels, `/r1[5..9]` PNG BGs, `/r2` sprites (`/r2[16]` bricks) | `/r7[1]` (`.str` format) |
| **Legacy PAK** (SGH-E370) | `/levels.dat` + `/s.pak` | `.pak` (`uint32 total` + `uint16 count` + `uint32[]` abs offsets); bricks `/s.pak[35]` merged with `[36..38]` via 27-byte table at `/d+6457`; BGs in `/i.pak[10..14]` | `*.str` |
| **Legacy Concat** (6111) | `/levels.dat` + `/l1` + `/l3` | `/l0`..`/l4` back-to-back raw `BBD1LegacySprite` streams; BGs `/l3[0..4]`, bricks `/l3[5]` | `*.str` |
| **Legacy MotoL6** | `/levels.dat` + `/s` + `/i` (no `/d`) | `/s` & `/ss` paired `(meta, png_data)` entries; bricks `/s[18]` merged with `[19..21]`; `/i` & `/adds` (`uint8 count` + `uint16[]` abs offsets), BGs `/i[5..9]` | `/Text*.bin` (`uint32 count` + `uint32[]` char ends + UTF-8) |
| **Legacy E310** | `/levels.dat` + `/s` + `/i` + `/d` | `/s` paired sprites; bricks `/s[22]` merged with `[23..25]` via 27-byte table at `/d+9211`; `/i` raw PNG pack (static offsets), BG `/i[1]` | `*.str` |
| **Legacy 3220 / 3100** | `/l` + `/gm` + `/d` | `/l` (`levels.dat` format); `/d`, `/gm`, `/mn`, `/g`, `/b`, `/b1`, `/b2`, `/cs`, `/spl` concatenated sprites; bricks `/gm[0]`; BGs `/d[1]` (2 mirrored modules or 5 horizontal strips) | `/t` (`uint16[]` offset table + encoded bytes + trailing 59/63/75-byte alphabet) |
| **Legacy C380** | `/levels.dat` + `/file.c` | `/file.c` sliced by static 82-offset table; entries `0..51` PNG atlases, `52..80` metadata; BGs `[0..4]`, bricks `(15, 56)`, fonts `(43,72)`, `(44,73)`, `(45,74)` | `*.str` |

---

## 3. Midnight Challenge (PC)

The PC release replaces the J2ME `.jar` with three flat data files in the installation directory:

### `levels.dat`
* Binary-identical to the J2ME Legacy `/levels.dat` format (`BBD1LegacyLevel`).

### `strings.str`
* `uint32 LE` entry count, followed by repeated `[uint32 LE char_count][UTF-16LE bytes + 0x0000]`.
* `char_count` includes the terminating UTF-16 NUL character.

### `image.res` (`GLPK` Container)
* **Header:** Magic `GLPK` (4 bytes) + `uint32 LE` entry count.
* **Directory:** `count + 1` pairs of `(uint32 LE name_hash, uint32 LE abs_offset)`; the final sentinel entry gives the end offset of the last chunk.
* **Name Hash:** `hash = (hash * 31 + signed_byte(ch)) & 0xFFFFFFFF` with `/` normalized to `\`. Original paths can be recovered by hashing ASCII strings from `bbd_mc.exe`.
* **Chunk Compression:** Each entry starts with `uint32 LE uncompressed_size` + `uint8 lzma_props` (typically `0x5D`: `lc=3, lp=0, pb=2`) + raw LZMA1 stream.

### `BBM` Images & Atlases (inside `image.res`)
* **Header (9 bytes):** Magic `BBM` (3 bytes) + depth (`0x18` = 24-bit BGR, `0x20` = 32-bit BGRA) + `uint8 flag` + `uint16 LE width` + `uint16 LE height`.
* **Pixels:** Raw top-down BGR or BGRA rows; 24-bit sprite/font atlases use `#FF00FF` (magenta) as a transparency key.
* **Sprite/Font Descriptors:** `uint32 BE` rect count + repeated `[x, y, w, h]` as `uint16 BE`.
 * Brick tileset: descriptor `image.res[165]` + atlas `image.res[166]`.
 * Bitmap fonts: pairs `(106, 170/171)`, `(138, 116/117)`, `(137, 114/115)`, and `(35, 36)`.
