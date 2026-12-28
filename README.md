# bbd1tools — Block Breaker Deluxe Modding Studio

Desktop modding studio built with Python and Qt (`Qt.py`) for inspecting, editing, and repacking **Block Breaker Deluxe** (J2ME Regular, J2ME Legacy variants, and PC *Midnight Challenge*).

![bbd1tools Screenshot](screenshot.png)

## Supported Editions

* **Regular / Modern J2ME** — Standard `/l`, `/s`, `/d1`, `/si`, `/sm`, `/smg`, `/sb` builds (e.g. Sony Ericsson X1i, W810i, LG KP500, Nokia E71).
* **Legacy J2ME** — Auto-detected across multiple engine layouts:
 * **Legacy v1** (`/levels.dat` + standalone `.bsprite` & `.str`, e.g. Nokia N80)
 * **Legacy Packed** (`/r0`..`/r7`, e.g. Nokia 6230i)
 * **Legacy PAK** (`/s.pak`, `/f.pak`, `/i.pak`, `/d`, e.g. Samsung SGH-E370)
 * **Legacy Concat** (`/l0`..`/l4`, e.g. Nokia 6111)
 * **Legacy MotoL6** (`/s`, `/ss`, `/i`, `/Text.bin`, e.g. Motorola L6)
 * **Legacy E310** (`/s`, `/i`, `/d`, `/strings.str`, e.g. Samsung SGH-E310)
 * **Legacy 3220 / 3100** (`/l`, `/gm`, `/d`, `/t`, e.g. Nokia 3220, 3100, 128×128)
 * **Legacy C380** (`/file.c` + `/levels.dat`, e.g. Motorola C380 / V220)
* **PC — Midnight Challenge** — Flat game folder (`levels.dat`, `strings.str`, `image.res`).

## Features

* **Levels:** Interactive grid editor with **Bricks** and **Switch 1–3** layers, eyedropper (middle-click), Undo/Redo, background preview, bonus/trigger manager, JSON import/export, and dynamic grid size/offset controls (`W`, `H`, `Off X`, `Off Y`) for Legacy and Midnight levels.
* **Blocks:** Brick tileset browser with direct jump to the Sprites tab.
* **Sprites:** Multi-format sprite viewer and editor for Regular BSprites and Legacy sprite formats.
* **Images:** Standalone JAR PNG viewer/replacer and Midnight Challenge `image.res` (`BBM`) viewer, PNG replacer, and batch exporter.
* **Strings:** Virtual-table string editor with live bitmap font preview, `{PAL:x}` / `{G:x}` control tags, search filter, and JSON import/export.
* **Archives:** Container browser with role/track descriptions, filtering, raw entry export, and replacement.
* **Tools → Font Glyph Map...:** Visual editor for Regular `/d1` font glyph maps with clickable glyph sheet, live text preview, and JSON import/export.

## Requirements

* Python 3.7+
* `Qt.py` with a Qt backend (`PySide6`, `PySide2`, or `PyQt5`)

## Usage

1. Launch the application from the repository root:
  ```bash
  python main.py
  ```

2. Open a game:

  * J2ME: File -> Open JAR... (Ctrl+O) or drag & drop a .jar onto the window.
       
  * PC Midnight Challenge: File -> Open Midnight (PC)... and select the    game directory containing levels.dat, strings.str, and image.res.

3. Save changes:

  * J2ME: File -> Save JAR As... (Ctrl+S) — automatically repacks modified archives and strips JAR signatures.

  * PC Midnight Challenge: File -> Save Midnight (PC)... — writes levels.dat, strings.str, and image.res to the target folder.
