from __future__ import annotations

from Qt import QtCore, QtWidgets

from parser import detect_extension
from src.bbd1_codec import (
    BBD1_KNOWN_ALPHA_PAIRS,
    BBD1_LANGUAGE_NAMES,
    describe_level_index,
)


SND_TRACK_LABELS: dict[int, str] = {
    0: "BGM: Main Menu / Map Theme",
    1: "BGM: Stage Clear / Fanfare",
    2: "BGM: Stage Start Jingle",
    3: "SFX: Life Lost / Game Over",
    4: "SFX: Power-up Pickup",
    5: "SFX: Bomb / Chain Explosion",
    6: "SFX: Laser Shot",
    7: "SFX: Metal / Unbreakable Hit",
    8: "SFX: Brick Break",
    10: "SFX: Armored Hit / Boss Hit",
    11: "SFX: Switch Activated",
}

D1_ENTRY_LABELS: dict[int, str] = {
    0: "Font BSprite #0 (HUD / Digits)",
    1: "Font BSprite #1 (Small / Body)",
    2: "Font BSprite #2 (Large / Title)",
    3: "Sparkle / Shine Effect",
    4: "Dialog Background Tile",
    5: "Dialog Corners & Speech Tail",
    6: "Menu Button Caps & Bar",
    7: "Trig Table (Cos 0..180, short[181])",
    8: "Font Glyph Map (b.a)",
}

SI_ENTRY_LABELS: dict[int, str] = {
    0: "Paddle & Balls (a[39])",
    1: "Ball Trail / Particles (a[40])",
    2: "Brick Tileset (a[41])",
    3: "Armored Brick Hit/Break (a[42])",
    4: "Normal Brick Break (a[43])",
    5: "Explosion / Spawn Effect (a[44])",
    6: "Special Break Effect (a[45])",
    7: "Teleport/Regen Effect (a[46])",
    8: "Metal Hit Spark (a[47])",
    9: "Bomb Explosion (a[48])",
    12: "Power-Up Icons (a[19]/a[51])",
    13: "Paddle Destroy FX #1 (a[52])",
    14: "Paddle Destroy FX #2 (a[53])",
}

SM_ENTRY_LABELS: dict[int, str] = {
    0: "Title Screen Anim (a[7])",
    1: "Title Overlay Bottom (a[8])",
    2: "Title Logo / Artwork (a[9])",
    3: "Menu Arrows & Copyright (a[10])",
    4: "New Badge Icon (a[11])",
    5: "HUD Life Icon (a[12])",
    6: "Board Inner Border Frame (a[13])",
    7: "Board Side Accents (a[14])",
    8: "Board Outer Frame (a[15])",
    9: "World Map Background Strips (a[16])",
    10: "World Map Locations (a[17])",
    11: "World Map Selection Glow (a[18])",
    12: "Power-Up Icons (a[19])",
    13: "Magazine Cover BG (a[20])",
    14: "Magazine Header (a[21])",
    15: "Menu Gradient Strip (a[22])",
    24: "Location 1 Gifts (a[31])",
    25: "Location 2 Gifts (a[32])",
    26: "Location 3 Gifts (a[33])",
    27: "Location 4 Gifts (a[34])",
    28: "Location 5 Gifts (a[35])",
    29: "Shop / Stats Carousel Icons (a[36])",
    30: "Carousel Pedestal / Glow (a[37])",
    31: "Shop Upgrades & Lock/Check (a[38])",
}

SMG_ENTRY_LABELS: dict[int, str] = {
    0: "Slot Machine Frame (a[56])",
    1: "Dice / Craps Board (a[57])",
    2: "Poker Board (a[58])",
    3: "Dice Brick Faces (a[59])",
    4: "Card Suit Bricks (a[60])",
    5: "Slot & Card Suit Symbols (a[61])",
    6: "Minigame Sprite #6 (a[62])",
    7: "Craps Dice Faces (a[63])",
    8: "Casino Chips / Boss 3 Lives (a[64])",
    9: "Card Brick Break FX (a[65])",
}

SB_ENTRY_LABELS: dict[int, str] = {
    0: "Boss 1 Sprite (a[67])",
    1: "Boss 4 Sprite (a[68])",
    2: "Boss 2 Body (a[69])",
    3: "Boss 2 Sparks (a[70])",
    4: "Boss 2 Aura (a[71])",
    5: "Boss 2 Charge FX (a[72])",
    6: "Boss 2 HP Bar Fill (a[73])",
    7: "Boss 2 HP Bar Empty (a[74])",
    8: "Boss 1 HP Bar (a[75])",
}

R2_ENTRY_LABELS: dict[int, str] = {
    0: "Board Border Kit (aZ)",
    1: "Boss Life Icon (PNG)",
    2: "Location 1 Gifts (KI[0])",
    3: "Location 2 Gifts (KI[1])",
    4: "Location 3 Gifts (KI[2])",
    5: "Location 4 Gifts (KI[3])",
    6: "Location 5 Gifts (KI[4])",
    7: "HUD Life Icon (PNG)",
    8: "Explosion FX (SI)",
    9: "Magnet Paddle FX (D.E)",
    10: "Newspaper Header (PNG)",
    11: "Player Paddle (D.S)",
    12: "VS / Pong Paddle (D.A)",
    13: "Paddle Reactor FX (D.H)",
    14: "Small Map Graphic (PNG)",
    15: "Balls & Trails (PI)",
    16: "Brick Tileset (B.C)",
    17: "Brick Explosion FX (BI)",
    18: "Power-Up Items (y)",
    19: "Laser Turret FX (D.G)",
    20: "Brick Destroy FX (vZ)",
    21: "Font HUD / Digits (n[2])",
    22: "Font Small / Body (n[0])",
    23: "Font Large / Title (n[1])",
    24: "Shop Boat / Upgrade Icon (B)",
    25: "Boss 1 Sprite (JI)",
    26: "Boss 4 Jackpot Body",
    27: "Boss 4 Jackpot Diamond",
    28: "Boss 4 Jackpot Light",
    29: "Boss 4 Jackpot Lever",
    30: "Boss 4 Jackpot Roll",
    31: "Boss 4 Jackpot Slot",
    32: "Boss 2 UFO Body",
    33: "Boss 2 UFO Effect",
    34: "Boss 2 UFO Base",
}

R6_ENTRY_LABELS: dict[int, str] = {
    6: "World Map Background (PNG)",
    7: "World Map Selection Cursor (PNG)",
    9: "Menu Arrow Triangle (PNG)",
}


def describe_archive_entry(archive_name: str, idx: int, blob: bytes, ext: str) -> str:
    """Return a concise in-game role or track description for a BBD1 archive entry."""
    if not blob:
        return "Empty slot"

    logical = archive_name.lstrip("/").lower()

    if logical == "snd":
        if idx in SND_TRACK_LABELS:
            return SND_TRACK_LABELS[idx]
        return f"BGM / MIDI Track #{idx:02d}" if ext == ".mid" else f"SFX #{idx:02d}"

    if logical == "l":
        return describe_level_index(idx)

    if logical == "levels.dat":
        return describe_level_index(idx)

    if logical == "image.res":
        if len(blob) >= 9 and blob[:3] == b"BBM" and blob[3] in (0x18, 0x20):
            bpp = 32 if blob[3] == 0x20 else 24
            w = int.from_bytes(blob[5:7], "little")
            h = int.from_bytes(blob[7:9], "little")
            return f"Midnight Image {w}x{h} ({bpp}bpp)"
        return f"Midnight Resource Data #{idx:02d}"

    if logical == "s":
        lang = idx // 2
        lang_name = BBD1_LANGUAGE_NAMES.get(lang, f"Lang {lang}")
        part = "Text Data" if (idx % 2 == 0) else "Offset Table"
        return f"{lang_name} - {part}"

    if logical == "sl":
        lang_name = BBD1_LANGUAGE_NAMES.get(idx, f"Lang {idx}")
        return f"Localized Cover Text ({lang_name})"

    if logical == "bg":
        return f"Location {idx + 1} Background (PNG)"

    if logical == "hst":
        return f"Character Portrait #{idx} (PNG)"

    if logical == "r0":
        if idx == 0:
            return "Levels Pack (levels.dat format)"
        if idx == 1:
            return "Gameloft Logo (PNG)"

    if logical == "r1":
        if 0 <= idx < 5:
            return f"Character Portrait #{idx + 1} (PNG)"
        if 5 <= idx < 10:
            return f"Location {idx - 4} Background (PNG)"
        if 10 <= idx < 15:
            return f"Location {idx - 9} Intro Thumb (PNG)"
        if idx == 15:
            return "Title / Splash Screen (PNG)"

    if logical == "r2":
        return R2_ENTRY_LABELS.get(idx, f"Legacy Sprite #{idx:02d}")

    if logical == "r6":
        return R6_ENTRY_LABELS.get(idx, f"World Map Building Sprite #{idx:02d}")

    if logical == "r7":
        return "Dialog Box (PNG)" if idx == 0 else ("Strings Table (.str)" if idx == 1 else f"UI Data #{idx:02d}")

    pairs = BBD1_KNOWN_ALPHA_PAIRS.get(logical, {})
    for sp_idx, alpha_idx in pairs.items():
        if idx == alpha_idx:
            return f"4-bit Alpha Map for /{logical}[{sp_idx:02d}]"

    table_map = {
        "d1": (D1_ENTRY_LABELS, "Core Sprite"),
        "si": (SI_ENTRY_LABELS, "In-Game Sprite"),
        "sm": (SM_ENTRY_LABELS, "Menu Sprite"),
        "smg": (SMG_ENTRY_LABELS, "Minigame Sprite"),
        "sb": (SB_ENTRY_LABELS, "Boss Sprite"),
    }
    if logical in table_map:
        labels, fallback = table_map[logical]
        base = labels.get(idx, f"{fallback} #{idx:02d}")
        if idx in pairs:
            base += f" (+alpha[{pairs[idx]:02d}])"
        return base

    return f"Entry #{idx:02d}"


class ArchiveManagerTab(QtWidgets.QWidget):
    """Tab for inspecting, filtering, exporting, and replacing container archive entries."""

    modified = QtCore.Signal()
    archive_entry_replaced = QtCore.Signal(str, int)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.archive_buffers: dict[str, list[bytes]] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)
        bar.addWidget(QtWidgets.QLabel("Archive:"))

        self.archive_combo = QtWidgets.QComboBox()
        self.archive_combo.setMinimumWidth(90)
        self.archive_combo.currentTextChanged.connect(self._populate_table)
        bar.addWidget(self.archive_combo)

        bar.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Search track, role, index, or type...")
        self.filter_edit.textChanged.connect(self._filter_table)
        bar.addWidget(self.filter_edit, 1)

        btn_replace = QtWidgets.QPushButton("Replace Entry...")
        btn_replace.clicked.connect(self.action_replace_entry)
        bar.addWidget(btn_replace)

        btn_export = QtWidgets.QPushButton("Export Entry...")
        btn_export.clicked.connect(self.action_export_entry)
        bar.addWidget(btn_export)

        layout.addLayout(bar)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Index", "Description / Track", "Type", "Size (Bytes)", "Status"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

    def load_archives(self, buffers: dict[str, list[bytes]]) -> None:
        self.archive_buffers = buffers
        self.archive_combo.blockSignals(True)
        self.archive_combo.clear()
        for name in buffers.keys():
            self.archive_combo.addItem(name)
        self.archive_combo.blockSignals(False)

        if self.archive_combo.count() > 0:
            self._populate_table(self.archive_combo.currentText())
        else:
            self.table.setRowCount(0)

    def _populate_table(self, archive_name: str) -> None:
        payloads = self.archive_buffers.get(archive_name, [])
        self.table.setRowCount(len(payloads))
        for idx, blob in enumerate(payloads):
            size = len(blob)
            ext = ".empty" if size == 0 else detect_extension(blob)
            desc = describe_archive_entry(archive_name, idx, blob, ext)
            status = "Empty (keep)" if size == 0 else "Active"

            self.table.setItem(idx, 0, QtWidgets.QTableWidgetItem(f"{idx:02d}"))
            self.table.setItem(idx, 1, QtWidgets.QTableWidgetItem(desc))
            self.table.setItem(idx, 2, QtWidgets.QTableWidgetItem(ext))
            self.table.setItem(idx, 3, QtWidgets.QTableWidgetItem(str(size)))
            self.table.setItem(idx, 4, QtWidgets.QTableWidgetItem(status))

        self._filter_table(self.filter_edit.text())

    def _filter_table(self, query: str) -> None:
        needle = query.strip().lower()
        for row in range(self.table.rowCount()):
            if not needle:
                self.table.setRowHidden(row, False)
                continue
            matched = False
            for col in (0, 1, 2):
                item = self.table.item(row, col)
                if item is not None and needle in item.text().lower():
                    matched = True
                    break
            self.table.setRowHidden(row, not matched)

    def action_replace_entry(self) -> None:
        archive_name = self.archive_combo.currentText()
        row = self.table.currentRow()
        if not archive_name or row < 0:
            QtWidgets.QMessageBox.information(self, "Select Entry", "Select an archive and entry row first.")
            return

        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, f"Replace {archive_name}[{row:02d}]", "", "All Files (*)"
        )
        if not in_path:
            return

        try:
            with open(in_path, "rb") as f:
                new_data = f.read()
            self.archive_buffers[archive_name][row] = new_data
            self._populate_table(archive_name)
            self.modified.emit()
            self.archive_entry_replaced.emit(archive_name, row)
            self.status_message.emit(f"Replaced '{archive_name}' entry {row:02d} ({len(new_data)} bytes).")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Replace Entry Error", str(exc))

    def action_export_entry(self) -> None:
        archive_name = self.archive_combo.currentText()
        row = self.table.currentRow()
        if not archive_name or row < 0:
            return

        blob = self.archive_buffers[archive_name][row]
        ext = ".empty" if len(blob) == 0 else detect_extension(blob)
        default_name = f"{archive_name.lstrip('/')}_entry_{row:02d}{ext}"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Entry", default_name, "All Files (*)")
        if not out_path:
            return

        with open(out_path, "wb") as f:
            f.write(blob)
        self.status_message.emit(f"Exported '{default_name}' ({len(blob)} bytes).")
