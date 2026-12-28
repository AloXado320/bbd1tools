# Block Breaker Deluxe — Findings

---

## 1. Editions and engine families

The JARs fall into several distinct engines rather than one codebase with small port changes:

| Family | Typical builds | Identifying files / assets |
|:--- |:--- |:--- |
| **Regular / Modern J2ME** | Sony Ericsson X1i, W810i, K500i, K810i, C902; Nokia N96, N85, 5310, 6101; Samsung F480; LG KP500 | Gameloft archives `/l`, `/s`, `/d1`, `/si`, `/sm`, `/smg`, `/sb`, `/snd`, `/sl`; root PNGs or `/bg` archive; `/s` is a localized string archive |
| **Legacy v1** | Nokia N70, N80; Motorola RAZR V3, E1000, RAZR V8; LG KG800, U880, KE970; SE K750i, K700; Samsung D900, L700, F480, KU990 | `levels.dat` + standalone `*.bsprite`, `*.str`; either a single `strings.str` or localized `strings0.str`–`strings5.str` |
| **Legacy Packed** | Nokia 6230i, 3250, 6600, 6680 | `/r0` levels, `/r1` PNGs, `/r2` sprites, `/r7` UI/text data (note: `/r7[0]`, `/r7[3]`, `/r7[4]` are PNGs; only `/r7[1]` is the string table) |
| **Legacy PAK** | Samsung SGH-E370 / E350 | `levels.dat`, `s.pak`, `f.pak`, `i.pak`, `d`, `texts.str`, `gifts.str` |
| **Legacy Concat** | Nokia 5200, 6101, 6111; Christmas/Valentine Z500 | `levels.dat`, `l0`–`l4`, `strings.str`; note `s.dat` is actually a MIDI file (`MThd`), not a string table |
| **Legacy MotoL6** | Motorola L6 | `levels.dat`, `s`, `ss`, `i`, `adds`, `Text.bin`, `font.bin`, `ad0`–`ad3` |
| **Legacy E310** | Samsung E310 / X660 (Christmas build in `jar/christ`) | `levels.dat`, `strings.str` (Legacy `.str` format), `d`, `i`, `s`, `levels_txt.dat` |
| **Legacy 3220 / 3100** | Nokia 3220, 3100, 3100 CZECH; Christmas 128×128 | `/l` (`levels.dat` format), `d`, `gm`, `mn`, `g`, `b`, `b1`, `b2`, `cs`, `spl`, `t` (custom-encoded string table) |
| **Legacy C380** | Motorola C380 / V220 | `levels.dat`, `file.c`, `strings.str` (Legacy `.str` format); `s.dat` is again a MIDI file |
| **“Block Breaker Deluxe 1.5”** | LG KP500, Nokia E71, Nokia C3-00 | Branded as version 1.5 in the manifest; uses the Regular/Modern engine layout |
| **PC — Midnight Challenge** | Standalone Windows release | Flat folder: `levels.dat` (Legacy level format), `strings.str` (UTF-16LE), `image.res` (`GLPK` + LZMA + `BBM` images) |
| **Seasonal variants** | Block Breaker Christmas (128×128, 128×160, 176×220), Block Breaker Valentine (128×160, 176×220) | Re-skinned builds based on different Legacy families; text and gift names changed |

Other packaging quirks found while scanning:

- Many JARs carry duplicate/leftover art files (e.g. `Copy of splash.bsprite`, `font_i.bsprite_`, `0.mid_bak`, `vssver.scc`).
- Manifest MIDlet class names vary between builds (`cMIDlet`, `GameloftBB`, `GloftBBRK`, `GloftBB15`, etc.) and are not a reliable engine indicator by themselves.

---

## 2. Unused Text

### 2.1 `levels_txt.dat` (early Legacy v1)

`levels_txt.dat` is **not a plain text file**. It uses the same container layout as Legacy `levels.dat`:

- `uint16 LE` entry count (55 entries)
- `uint32 LE[55]` relative offsets, followed by the entry payloads
- Each payload is itself a small string table:
  - `uint16 LE` string count
  - repeated `[uint16 LE length][raw bytes]`

Contents in the early builds (N70, RAZR V3, LG KG800/U880, K750i, Samsung L700/ZV10, misc `158888`, Christmas/Valentine RAZR, and transitional F480/KU990):

- **First string of all 55 entries** — repeated 55 times:
  ```text
  OH, IT'S SO GOOD TO BE FREE~AGAIN! GOD, LOOK AT THE TIME!~IF I HURRY, I CAN STILL BE~IN TIME AT MY DATE WITH~SAM FISHER...
  ```
  The `~` characters are line-break markers in the game’s text renderer. There is no Sam Fisher character in the final game; this is clearly leftover sample copy written for an early dating-sim-style intro.

- **Second string** — the gift name for each level. Entries 0–49 contain real gift labels (`ROSE`, `SUNGLASSES`, `BOX OF CHOCOLATES`, …); entries **50–54** contain the placeholder:
  ```text
  GIFT MESSAGE LEVEL1
  ```
  repeated 5 times.

The Christmas E310 build has a different `levels_txt.dat`: it has 55 entries with only one string each (the “Sam Fisher” dummy run is gone) and uses Christmas gift names such as `MISTLETOE`, `WRAPPED PRESENT`, `JINGLE BELLS`, etc. The five `GIFT MESSAGE LEVEL1` placeholders are still present.

`levels_txt.dat` is absent from Regular/modern builds, MotoL6, Concat, PAK, Packed and 3220/3100 builds. Many later Legacy v1 builds (e.g. N73/N95, KE970, KF510, KS360, KU800, RIZR Z6, 5300, E50, 6500 Classic) also dropped it.

### 2.2 `strings.str` / localized string tables

In early Legacy v1 builds (single `strings.str`, length 355–359 entries; e.g. N70, RAZR V3, K750i, KG800, U880, L700, ZV10, misc `158888`):

- **16 ×** `no text` — placeholder for the intro/flavour text at the start of levels
- **5 ×** `This is the text which will be displayed at the beginning of level N` (N = 1..5)
- **5 ×** `Here will came text description for level N which will be long enough to fill this space` (N = 1..5)

Example indices in the N70 single-language table: `no text` at 12–16, 52–53, 126–134; the `This is...` block at 304, 306, 308, 310, 312; the `Here will came...` block at 315–319.

Later/transitional localized Legacy v1 builds keep the same placeholders but translate the surrounding UI, while the placeholders themselves stay in English:

| Build | String files | Placeholders per language |
|:--- |:--- |:--- |
| Samsung SGH-F480 | `strings_de/en/es/fr/it.str` + `strings_*.str` localized UI | 11 × `no text`, 5 × `This is...`, 5 × `Here will came...` = 21 per language |
| LG KU990 | `str0.str`–`str4.str` | 16 × `no text`, 5 × `This is...`, 5 × `Here will came...` = 26 per language |
| Christmas E310 | `strings.str` | 16 × `NO TEXT` (uppercase), 5 × `THIS IS...`, 5 × `HERE WILL CAME...` |
| PC Midnight Challenge | `strings.str` (UTF-16LE, 403 entries) | 11 × `no text`, 5 × `This is...`, 5 × `Here will came...` (same layout as the later localized builds) |

Later Legacy v1 builds with `strings0.str`–`strings5.str` (N73/N95, KE970, KF510, KS360, KU800, etc.) have 287–301 strings per language and **no** placeholder strings at all.

Regular/modern builds store 7 localized tables in `/s` (e.g. 603 strings per language in K500i, 621 in X1i; KP500 uses a single string table in `/s` with 625 entries). None of the modern `/s` archives checked contain `no text`, `This is the text...`, `Here will came...`, `SAM FISHER` or `GIFT MESSAGE LEVEL1`.

Other Legacy families also dropped the dummy strings:

- **Legacy PAK (SGH-E370)**: `texts.str` has 297 strings in uppercase; it retains only **2 ×** `NO TEXT` and the five `THIS IS THE TEXT WHICH WILL BE DISPLAYED AT THE BEGINNING OF LEVEL N` lines. The `HERE WILL CAME...` block is absent.
- **Legacy Packed (6230i)**: `/r7[1]` is a localized Legacy `.str` table (e.g. 401 entries in the Czech build) with no dummy text.
- **Legacy Concat (5200/6101/6111)**: `strings.str` has 384 entries and no dummy text.
- **Legacy MotoL6**: `Text.bin` has 316 entries and no dummy text.
- **Legacy 3220 / 3100**: custom `t` table has 247 entries and no dummy text.
- **Legacy C380**: `strings.str` has 376 entries and no dummy text.

---

## 3. Cheat Codes and Debug Functions

The game detects keypad sequences by converting key codes into bitmasks (`1 = 0x80`, `2 = 0x100`, `3 = 0x200`, `4 = 0x400`, `5 = 0x800`, `6 = 0x1000`, `7 = 0x2000`, `8 = 0x4000`, `9 = 0x8000`, `* = 0x20000`, `# = 0x40000`). Sequences are matched one key at a time and usually only on the main menu / map state.

### 3.1 Regular / Modern builds

Default modern engine (X1i, W810i, K500i, 5310, C902, N96, KP500, etc.) — arrays in the class decompile to:

- **`*1397*`** — toggles the debug/cheat mode. It clears/sets the `CHEATS ENABLED` boolean and shows the blinking **`CHEATS ENABLED`** label for a short time.
- **`#3179#`** — unlocks all locations, all 50 levels and the 5 gift/location flags, and shows **`ALL LOCATIONS UNLOCKED`**.
- While cheats are enabled, in-game keys do:
  - **`0`** — ends/beats the current level
  - **`3`** — adds one life (up to 99)
  - **`9`** — adds 1,000,000 to the currency balance

Variant: the decompiled Nokia E71 class matches **`*1313*`** to toggle cheats and **`#3131#`** to unlock everything instead of the usual `*1397*` / `#3179#` pair.

### 3.2 Legacy J2ME builds

These builds use shorter sequences instead of the modern `*1397*` / `#3179#` pair:

| Engine / build | Unlock all | Unlimited lives | Other |
|:--- |:--- |:--- |:--- |
| Legacy v1 (N80) | `*#13` — unlocks all 50 levels and shows a message from string table | `*#79` — sets lives/status to 0 and shows a message | `*#2828` — `Level end cheat activated`; an extra 6-key sequence `194637` switches the screen state to 145 |
| Legacy C380 | `*#13` | `*#79` | Similar to v1; message is `Cheat activated: …` |
| Legacy Concat 6111 | `*#13` | `*#79` | Message `Cheat activated: …` |
| Legacy 3220 / 3100 | `*#13` | `*#79` | Unlock sets all 50 levels + 5 location/gift flags |
| Legacy SGH-E370 | `*#13` | `*#79` | Extra sequence `*#93` sets an otherwise unused/hidden flag (`g.h = true`) |
| Legacy E310  | `*#13` | Not found in the decompiled class | Secret-table messages exist in the class (`You unlocked our secret`, `Block Breaker table!`) |
| Legacy MotoL6 | Cheat activation UI exists (`CHEAT ACTIVATED`); exact sequence not decoded | — | — |
| Legacy Packed 6230i | Cheat-activated message exists; debug save label `levels test (cheat)` | — | — |

---

## 4. Revisional / Version Differences

- **Early Legacy v1** keeps the original single-language `strings.str` and ships `levels_txt.dat` with the Sam Fisher placeholder and `GIFT MESSAGE LEVEL1` in 5 entries.
- **Transitional Legacy v1** (F480, KU990) splits the UI into per-language string files and keeps `levels_txt.dat`; placeholders are still present (F480 has 11 `no text` per language, KU990 has 16).
- **Late Legacy v1** (N73/N95, KE970, KF510, KS360, KU800, etc.) has per-language `strings0.str`–`strings5.str` and `levels0.str`–`levels5.str` for localized gift names. Placeholder strings were removed and `levels_txt.dat` is absent.
- **Regular / Modern engine** replaces the Legacy `.bsprite`/`.str` layout with Gameloft archives (`/l`, `/s`, `/d1`, `/si`, `/sm`, `/smg`, `/sb`, etc.). `/s` holds 7 localized string tables (single-table variant on KP500) and contains no dummy text. This engine is used by the 1.5-branded KP500 / E71 / C3-00 builds.
- **Legacy Packed / PAK / Concat / MotoL6 / 3220 / C380 / E310** each adapted the Legacy level format to a different media container. Most use no dummy text at all; the SGH-E370 PAK keeps a small uppercase subset (`NO TEXT` ×2, `THIS IS THE TEXT...` ×5).
- **Seasonal builds** changed the UI copy (`NEW GAME` instead of `CITY MAP` in some, uppercase placeholder strings in Christmas E310) and the gift names; the Christmas E310 `levels_txt.dat` removes the Sam Fisher dummy line entirely.
- **Midnight Challenge (PC)** is a separate release: same level binary format, but `strings.str` is UTF-16LE, images live in a single `image.res` (`GLPK` container with LZMA-compressed entries and `BBM` images), fonts/brick atlases are descriptor+atlas pairs inside `image.res`, and the leftover placeholders in `strings.str` are the 11/5/5 set.

---

## 5. Asset Formats 

The formats are now reverse-engineered and implemented in `bbd1tools`:

- **Gameloft archives** (`/l`, `/s`, `/d1`, `/si`, `/sm`, etc.): `uint16 LE` entry count + `uint32 LE` offset table + concatenated payloads.
- **Legacy `levels.dat`**: `uint16 LE` count + `uint32 LE[count]` relative offsets; each level is `offset_x, offset_y, width, height, extra_byte` + brick plane + bonus/trigger plane.
- **Regular `/l` level entries**: width/height + two tile planes, with brick/bonus IDs mapped in the game.
- **Strings**: modern `/s` stores `(text_blob, offset_table)` pairs per language with `0x01 <pal>` / `0x02 <glyph>` control codes; Legacy `.str` uses `uint16 count` + `[uint16 len][bytes]`; MotoL6 `Text.bin` uses a char-end table + UTF-8; 3220/3100 `/t` uses an offset table + custom alphabet.
- **Sprites**: BBD1 `BSprite` frames/modules/palettes, including PNG-atlas variants; Legacy families additionally use paired/merged sprites, `.pak` packs, concatenated raw sprite streams, and `file.c` slices.
- **Fonts**: Regular `/d1[0..2]` BSprites + 256-byte glyph map (`/d1[7]` or `/d1[8]`); Legacy variants use standalone/embedded font BSprites; PC uses `image.res` descriptor+atlas pairs.
- **PC Midnight Challenge**: `GLPK` container (`uint32 name_hash`, `uint32 offset` directory with sentinel), LZMA1 chunks (`uint32 size + uint8 props + raw LZMA`), BBM images (9-byte header + BGR/BGRA pixels, `#FF00FF` key colour for 24-bit atlases) and BE rectangle descriptors for fonts/brick atlases.

See **[ASSETS.md](ASSETS.md)** for the complete binary layout reference.
