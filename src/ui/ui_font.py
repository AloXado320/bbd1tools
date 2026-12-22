from __future__ import annotations

import json
import math
import os

from Qt import QtCore, QtGui, QtWidgets

from src.sprite_loader import BBD1Sprite


PRIMARY_FONT_ENTRIES = (1, 2, 0)
FONT_ROLE_NAMES = {
    0: "HUD / Digits",
    1: "Small / Body",
    2: "Large / Title",
}


def _event_xy(event) -> tuple[int, int]:
    if hasattr(event, "position"):
        pt = event.position()
        return int(pt.x()), int(pt.y())
    return int(event.x()), int(event.y())


def _is_bsprite(blob: bytes) -> bool:
    if len(blob) < 6:
        return False
    try:
        sp = BBD1Sprite(blob)
        return sp.num_modules > 0 or sp.num_frames > 0
    except Exception:
        return False


def _fmod_count(sprite: BBD1Sprite | None) -> int:
    if sprite is None:
        return 0
    for attr in ("fmod_id", "fmod_mod", "fmods"):
        arr = getattr(sprite, attr, None)
        if arr is not None:
            return len(arr)
    return sprite.num_modules


def _fmod_to_mod(sprite: BBD1Sprite | None, fmod_idx: int) -> int:
    if sprite is None or fmod_idx < 0:
        return -1
    for attr in ("fmod_id", "fmod_mod"):
        arr = getattr(sprite, attr, None)
        if arr is not None:
            return int(arr[fmod_idx]) if fmod_idx < len(arr) else -1
    fmods = getattr(sprite, "fmods", None)
    if fmods is not None and fmod_idx < len(fmods):
        entry = fmods[fmod_idx]
        return int(entry[0]) if isinstance(entry, (tuple, list)) else int(getattr(entry, "mod_id", -1))
    return fmod_idx if fmod_idx < sprite.num_modules else -1


def _render_glyph(sprite: BBD1Sprite | None, glyph_idx: int, palette_idx: int, src_mode: str) -> QtGui.QImage:
    if sprite is None or glyph_idx < 0 or glyph_idx >= 255:
        return QtGui.QImage()
    if src_mode == "fmods":
        mod_idx = _fmod_to_mod(sprite, glyph_idx)
        return sprite.render_module(mod_idx, palette_idx) if 0 <= mod_idx < sprite.num_modules else QtGui.QImage()
    if src_mode == "frames":
        if glyph_idx < sprite.num_frames:
            img, _, _ = sprite.render_frame(glyph_idx, palette_idx)
            return img
        return QtGui.QImage()
    if glyph_idx < sprite.num_modules:
        return sprite.render_module(glyph_idx, palette_idx)
    return QtGui.QImage()


def _glyph_count_for_mode(sprite: BBD1Sprite | None, src_mode: str) -> int:
    if sprite is None:
        return 0
    if src_mode == "fmods":
        return _fmod_count(sprite)
    return sprite.num_frames if src_mode == "frames" else sprite.num_modules


def _format_char_label(local_code: int, bank_idx: int) -> str:
    if bank_idx > 0:
        return f"Bank {bank_idx} [0x{local_code:02X}]"
    if local_code == 32:
        return "SPACE"
    if 33 <= local_code <= 126 or 161 <= local_code <= 255:
        return chr(local_code)
    if local_code == 10:
        return "\\n (LF)"
    if local_code == 1:
        return "CTRL:PAL"
    if local_code == 2:
        return "CTRL:GLYPH"
    return f"<{local_code:02X}>"


def detect_bbd1_glyph_map_entry(d1_entries: list[bytes]) -> int:
    """Find the /d1 glyph map entry (usually index 7 or 8, 128..260 bytes, non-BSprite)."""
    for idx in range(len(d1_entries) - 1, -1, -1):
        blob = d1_entries[idx]
        if blob and 128 <= len(blob) <= 260 and not _is_bsprite(blob):
            return idx
    if len(d1_entries) > 7 and d1_entries[7] and not _is_bsprite(d1_entries[7]):
        return 7
    return -1


class GlyphSheetPickerWidget(QtWidgets.QWidget):
    """Clickable cached grid of all glyphs in the selected BBD1 font sprite."""

    glyph_picked = QtCore.Signal(int)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._thumbs: list[QtGui.QPixmap] = []
        self._selected_glyph: int = -1
        self._cols: int = 8
        self._cell_w: int = 34
        self._cell_h: int = 38
        self.setMouseTracking(True)

    def set_font(self, sprite: BBD1Sprite | None, palette_idx: int, src_mode: str) -> None:
        self._thumbs.clear()
        total = _glyph_count_for_mode(sprite, src_mode)
        max_w = self._cell_w - 6
        max_h = self._cell_h - 14

        for idx in range(total):
            img = _render_glyph(sprite, idx, palette_idx, src_mode)
            if not img.isNull():
                pm = QtGui.QPixmap.fromImage(img)
                if pm.width() > max_w or pm.height() > max_h:
                    pm = pm.scaled(max_w, max_h, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation)
                self._thumbs.append(pm)
            else:
                self._thumbs.append(QtGui.QPixmap())

        rows = max(1, math.ceil(max(1, total) / self._cols))
        self.setMinimumSize(self._cols * self._cell_w + 4, rows * self._cell_h + 4)
        self.resize(self.minimumSize())
        self.update()

    def set_selected_glyph(self, glyph_idx: int) -> None:
        if self._selected_glyph != glyph_idx:
            self._selected_glyph = glyph_idx
            self.update()

    def _index_at(self, x: int, y: int) -> int:
        col = (x - 2) // self._cell_w
        row = (y - 2) // self._cell_h
        if 0 <= col < self._cols and row >= 0:
            idx = row * self._cols + col
            if 0 <= idx < len(self._thumbs):
                return idx
        return -1

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        mx, my = _event_xy(event)
        idx = self._index_at(mx, my)
        if idx >= 0:
            self.glyph_picked.emit(idx)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        clip = event.rect()
        painter.fillRect(clip, QtGui.QColor("#181B22"))

        total = len(self._thumbs)
        if total == 0:
            painter.setPen(QtGui.QColor("#8E99A8"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "No font sprite loaded")
            return

        painter.setFont(QtGui.QFont("Consolas", 7))
        first_row = max(0, (clip.top() - 2) // self._cell_h)
        last_row = min((total - 1) // self._cols, (clip.bottom() - 2) // self._cell_h + 1)
        max_h = self._cell_h - 14

        for row in range(first_row, last_row + 1):
            ry = row * self._cell_h + 2
            for col in range(self._cols):
                idx = row * self._cols + col
                if idx >= total:
                    break
                rx = col * self._cell_w + 2

                is_sel = idx == self._selected_glyph
                bg = QtGui.QColor("#2E436E") if is_sel else QtGui.QColor("#212630")
                painter.fillRect(rx, ry, self._cell_w - 2, self._cell_h - 2, bg)

                border = QtGui.QColor("#00E5FF") if is_sel else QtGui.QColor("#333B4A")
                painter.setPen(QtGui.QPen(border, 2 if is_sel else 1))
                painter.drawRect(rx, ry, self._cell_w - 2, self._cell_h - 2)

                painter.setPen(QtGui.QColor("#AAB4C2"))
                painter.drawText(rx + 2, ry + 10, f"#{idx}")

                pm = self._thumbs[idx]
                if not pm.isNull():
                    gx = rx + (self._cell_w - 2 - pm.width()) // 2
                    gy = ry + 11 + (max_h - pm.height()) // 2
                    painter.drawPixmap(gx, gy, pm)


class FontTextPreviewWidget(QtWidgets.QWidget):
    """Live preview rendering sample text using the active BBD1Sprite font and /d1 glyph map."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._sprite: BBD1Sprite | None = None
        self._glyph_map: bytearray = bytearray()
        self._bank_offset: int = 0
        self._palette_idx: int = 0
        self._src_mode: str = "modules"
        self._text: str = ""
        self._scale: int = 2
        self._pixmap_cache: dict[int, QtGui.QPixmap] = {}
        self.setMinimumHeight(54)

    def update_preview(
        self,
        text: str,
        sprite: BBD1Sprite | None,
        glyph_map: bytearray,
        bank_offset: int,
        palette_idx: int,
        src_mode: str,
        scale: int = 2,
    ) -> None:
        if sprite is not self._sprite or palette_idx != self._palette_idx or src_mode != self._src_mode:
            self._pixmap_cache.clear()
        self._text = text
        self._sprite = sprite
        self._glyph_map = glyph_map
        self._bank_offset = bank_offset
        self._palette_idx = palette_idx
        self._src_mode = src_mode
        self._scale = max(1, min(4, scale))
        self.update()

    def _pixmap_for_glyph(self, glyph_idx: int) -> QtGui.QPixmap:
        pm = self._pixmap_cache.get(glyph_idx)
        if pm is None:
            img = _render_glyph(self._sprite, glyph_idx, self._palette_idx, self._src_mode)
            pm = QtGui.QPixmap.fromImage(img) if not img.isNull() else QtGui.QPixmap()
            self._pixmap_cache[glyph_idx] = pm
        return pm

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#14171D"))
        painter.setPen(QtGui.QColor("#2E3542"))
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

        if self._sprite is None or not self._glyph_map or not self._text:
            return

        sf = self._scale
        cur_x = 8
        cur_y = 8
        line_h = 14 * sf
        spacing = 1 * sf

        for ch in self._text:
            if ch == "\n":
                cur_x = 8
                cur_y += line_h + 2 * sf
                continue

            cp = ord(ch)
            map_pos = self._bank_offset + cp
            if not (0 <= cp < 256) or not (0 <= map_pos < len(self._glyph_map)):
                cur_x += 5 * sf
                continue

            glyph_idx = self._glyph_map[map_pos]
            pm = self._pixmap_for_glyph(glyph_idx)
            if pm.isNull():
                cur_x += 5 * sf
                continue

            dw = pm.width() * sf
            dh = pm.height() * sf
            line_h = max(line_h, dh)
            painter.drawPixmap(cur_x, cur_y, dw, dh, pm)
            cur_x += dw + spacing


class FontGlyphMapDialog(QtWidgets.QDialog):
    """Non-modal visual editor for BBD1 Modern /d1 glyph map with /d1[0..2] font preview."""

    glyph_map_modified = QtCore.Signal(str, int, bytes)
    open_sprite_requested = QtCore.Signal(str, int, str, int)  # (archive, entry_idx, view_mode, item_idx)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Font Glyph Map Editor")
        self.setMinimumSize(700, 500)
        self.resize(780, 560)

        self._archive_buffers: dict[str, list[bytes]] = {}
        self._d1_name: str = ""
        self._glyph_map_entry: int = -1
        self._glyph_map: bytearray = bytearray()
        self._font_sprite: BBD1Sprite | None = None
        self._icon_cache: dict[int, QtGui.QIcon] = {}

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Row 1: Font, Edit in Sprites, Palette, Source Mode, Bank, Import/Export
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(4)

        row1.addWidget(QtWidgets.QLabel("Font:"))
        self.font_combo = QtWidgets.QComboBox()
        self.font_combo.setMinimumWidth(145)
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        row1.addWidget(self.font_combo)

        self.btn_edit_font = QtWidgets.QPushButton("Edit in Sprites ->")
        self.btn_edit_font.setEnabled(False)
        self.btn_edit_font.setToolTip("Open the selected font BSprite in the Sprites tab")
        self.btn_edit_font.clicked.connect(self._on_edit_font_clicked)
        row1.addWidget(self.btn_edit_font)

        row1.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.currentIndexChanged.connect(self._on_display_options_changed)
        row1.addWidget(self.palette_combo)

        row1.addWidget(QtWidgets.QLabel("Src:"))
        self.source_combo = QtWidgets.QComboBox()
        self.source_combo.addItem("FMods (Font)", "fmods")
        self.source_combo.addItem("Modules", "modules")
        self.source_combo.addItem("Frames", "frames")
        self.source_combo.currentIndexChanged.connect(self._on_display_options_changed)
        row1.addWidget(self.source_combo)

        row1.addWidget(QtWidgets.QLabel("Bank:"))
        self.bank_combo = QtWidgets.QComboBox()
        self.bank_combo.currentIndexChanged.connect(self._on_bank_changed)
        row1.addWidget(self.bank_combo)

        row1.addStretch(1)

        btn_import = QtWidgets.QPushButton("Import JSON...")
        btn_import.clicked.connect(self.action_import_json)
        row1.addWidget(btn_import)

        btn_export = QtWidgets.QPushButton("Export JSON...")
        btn_export.clicked.connect(self.action_export_json)
        row1.addWidget(btn_export)
        layout.addLayout(row1)

        # Row 2: Filter, info, Unmap button
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(4)
        row2.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by hex, decimal, char, or glyph #...")
        self.filter_edit.textChanged.connect(self._apply_filter)
        row2.addWidget(self.filter_edit, 1)

        self.lbl_info = QtWidgets.QLabel("No /d1 archive loaded.")
        row2.addWidget(self.lbl_info)

        btn_clear = QtWidgets.QPushButton("Unmap (255)")
        btn_clear.setToolTip("Set selected character code to 255 (unmapped)")
        btn_clear.clicked.connect(self._on_unmap_selected)
        row2.addWidget(btn_clear)
        layout.addLayout(row2)

        # Center splitter: Mapping table + Glyph sheet
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Code", "Char", "Glyph #", "Preview"])
        self.table.setIconSize(QtCore.QSize(22, 22))
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setDefaultSectionSize(24)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.Interactive)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.Interactive)
        hdr.setSectionResizeMode(3, QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(0, 96)
        self.table.setColumnWidth(2, 62)
        self.table.setColumnWidth(3, 56)

        self.table.currentCellChanged.connect(self._on_row_selected)
        self.table.itemChanged.connect(self._on_table_item_changed)
        splitter.addWidget(self.table)

        right_box = QtWidgets.QGroupBox("Glyph Sheet (Click to Assign)")
        right_layout = QtWidgets.QVBoxLayout(right_box)
        right_layout.setContentsMargins(4, 6, 4, 4)

        picker_scroll = QtWidgets.QScrollArea()
        picker_scroll.setWidgetResizable(False)
        self.glyph_picker = GlyphSheetPickerWidget()
        self.glyph_picker.glyph_picked.connect(self._on_glyph_picked)
        picker_scroll.setWidget(self.glyph_picker)
        right_layout.addWidget(picker_scroll)
        splitter.addWidget(right_box)

        splitter.setSizes([415, 335])
        layout.addWidget(splitter, 1)

        # Bottom: Live Text Preview
        prev_box = QtWidgets.QGroupBox("Live Text Preview")
        prev_layout = QtWidgets.QVBoxLayout(prev_box)
        prev_layout.setContentsMargins(4, 6, 4, 4)
        prev_layout.setSpacing(4)

        self.sample_edit = QtWidgets.QLineEdit("ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789")
        self.sample_edit.textChanged.connect(self._refresh_text_preview)
        prev_layout.addWidget(self.sample_edit)

        self.text_preview = FontTextPreviewWidget()
        prev_layout.addWidget(self.text_preview)
        layout.addWidget(prev_box)

    def load_archives(self, buffers: dict[str, list[bytes]]) -> None:
        self._archive_buffers = buffers
        self._d1_name = ""
        self._glyph_map_entry = -1
        self._glyph_map = bytearray()
        self._font_sprite = None
        self._icon_cache.clear()

        for name in buffers.keys():
            if name.lstrip("/").lower() == "d1":
                self._d1_name = name
                break

        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        self.bank_combo.blockSignals(True)
        self.bank_combo.clear()

        if self._d1_name:
            entries = buffers[self._d1_name]
            gm_idx = detect_bbd1_glyph_map_entry(entries)
            if gm_idx >= 0:
                self._glyph_map_entry = gm_idx
                self._glyph_map = bytearray(entries[gm_idx])

            if self._glyph_map:
                self.setWindowTitle(f"Font Glyph Map Editor (/{self._d1_name.lstrip('/')}[{self._glyph_map_entry}])")
            else:
                self.setWindowTitle("Font Glyph Map Editor")

            num_banks = max(1, math.ceil(len(self._glyph_map) / 256)) if self._glyph_map else 0
            for b_idx in range(num_banks):
                start = b_idx * 256
                end = min(len(self._glyph_map) - 1, start + 255)
                self.bank_combo.addItem(f"B{b_idx} ({start}..{end})", b_idx)

            ordered = list(PRIMARY_FONT_ENTRIES) + [i for i in range(len(entries)) if i not in PRIMARY_FONT_ENTRIES]
            for idx in ordered:
                if idx >= len(entries) or not entries[idx] or not _is_bsprite(entries[idx]):
                    continue
                role = FONT_ROLE_NAMES.get(idx, f"d1 Sprite #{idx:02d}")
                self.font_combo.addItem(f"[{idx:02d}] {role}", (self._d1_name, idx))

        self.font_combo.blockSignals(False)
        self.bank_combo.blockSignals(False)

        if self.font_combo.count() > 0:
            self._on_font_changed(0)
        else:
            self.btn_edit_font.setEnabled(False)
            self._update_info_label()
            self._populate_table()
            self.glyph_picker.set_font(None, 0, "modules")
            self._refresh_text_preview()

    def _current_palette_idx(self) -> int:
        return int(self.palette_combo.currentData()) if self.palette_combo.count() > 0 else 0

    def _current_src_mode(self) -> str:
        return str(self.source_combo.currentData()) if self.source_combo.count() > 0 else "modules"

    def _current_bank_idx(self) -> int:
        return int(self.bank_combo.currentData()) if self.bank_combo.count() > 0 else 0

    def _update_info_label(self) -> None:
        if not self._glyph_map:
            self.lbl_info.setText("No /d1 glyph map found.")
            return
        if self._font_sprite is None:
            self.lbl_info.setText(f"{self._d1_name}[{self._glyph_map_entry}] ({len(self._glyph_map)}B)")
            return
        sp = self._font_sprite
        self.lbl_info.setText(
            f"d1[{self._glyph_map_entry}]: {len(self._glyph_map)}B | M:{sp.num_modules} F:{sp.num_frames}"
        )

    def _on_font_changed(self, _: int) -> None:
        if self.font_combo.count() == 0:
            self._font_sprite = None
            self.btn_edit_font.setEnabled(False)
            return

        arch_name, entry_idx = self.font_combo.currentData()
        entries = self._archive_buffers.get(arch_name, [])
        try:
            sp = BBD1Sprite(entries[entry_idx])
        except Exception as exc:
            self.btn_edit_font.setEnabled(False)
            self.status_message.emit(f"Could not parse {arch_name}[{entry_idx}]: {exc}")
            return

        self._font_sprite = sp
        self.btn_edit_font.setEnabled(True)

        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        for p_idx in range(max(1, sp.num_palettes)):
            self.palette_combo.addItem(f"{p_idx}", p_idx)
        self.palette_combo.blockSignals(False)

        self.source_combo.blockSignals(True)
        if sp.num_frames <= 2 and _fmod_count(sp) > 1:
            self.source_combo.setCurrentIndex(0)  # FMods (Font)
        elif sp.num_modules >= sp.num_frames:
            self.source_combo.setCurrentIndex(1)  # Modules
        else:
            self.source_combo.setCurrentIndex(2)  # Frames
        self.source_combo.blockSignals(False)

        self._update_info_label()
        self._on_display_options_changed(0)

    def _on_edit_font_clicked(self) -> None:
        if self.font_combo.count() == 0 or self._font_sprite is None:
            return
        arch_name, entry_idx = self.font_combo.currentData()
        src_mode = self._current_src_mode()
        view_mode = "Frames" if src_mode == "frames" else "Modules"

        item_idx = 0
        row = self.table.currentRow()
        abs_idx = self._current_bank_idx() * 256 + row
        if row >= 0 and 0 <= abs_idx < len(self._glyph_map):
            g_idx = int(self._glyph_map[abs_idx])
            if 0 <= g_idx < 255:
                item_idx = g_idx

        self.open_sprite_requested.emit(arch_name, int(entry_idx), view_mode, item_idx)

    def _on_display_options_changed(self, _: int) -> None:
        self._icon_cache.clear()
        pal_idx = self._current_palette_idx()
        src_mode = self._current_src_mode()
        self.glyph_picker.set_font(self._font_sprite, pal_idx, src_mode)
        self._populate_table()
        self._refresh_text_preview()

    def _on_bank_changed(self, _: int) -> None:
        self._populate_table()
        self._refresh_text_preview()

    def _icon_for_glyph(self, glyph_idx: int) -> QtGui.QIcon:
        cached = self._icon_cache.get(glyph_idx)
        if cached is not None:
            return cached
        img = _render_glyph(self._font_sprite, glyph_idx, self._current_palette_idx(), self._current_src_mode())
        if not img.isNull():
            pm = QtGui.QPixmap.fromImage(img)
            if pm.width() > 22 or pm.height() > 22:
                pm = pm.scaled(22, 22, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation)
            icon = QtGui.QIcon(pm)
        else:
            icon = QtGui.QIcon()
        self._icon_cache[glyph_idx] = icon
        return icon

    def _make_preview_item(self, glyph_idx: int) -> QtWidgets.QTableWidgetItem:
        item = QtWidgets.QTableWidgetItem()
        item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
        icon = self._icon_for_glyph(glyph_idx)
        if not icon.isNull():
            item.setIcon(icon)
        else:
            item.setText("—")
            item.setTextAlignment(QtCore.Qt.AlignCenter)
        return item

    def _populate_table(self) -> None:
        prev_row = self.table.currentRow()
        bank_idx = self._current_bank_idx()
        bank_offset = bank_idx * 256
        bank_end = min(len(self._glyph_map), bank_offset + 256)
        row_count = max(0, bank_end - bank_offset)

        self.table.setUpdatesEnabled(False)
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(row_count)
            for row in range(row_count):
                abs_idx = bank_offset + row
                glyph_idx = self._glyph_map[abs_idx]

                code_item = QtWidgets.QTableWidgetItem(f"0x{abs_idx:02X} ({abs_idx:03d})")
                code_item.setFlags(code_item.flags() & ~QtCore.Qt.ItemIsEditable)

                char_item = QtWidgets.QTableWidgetItem(_format_char_label(row, bank_idx))
                char_item.setFlags(char_item.flags() & ~QtCore.Qt.ItemIsEditable)

                glyph_item = QtWidgets.QTableWidgetItem(str(glyph_idx))
                glyph_item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)

                self.table.setItem(row, 0, code_item)
                self.table.setItem(row, 1, char_item)
                self.table.setItem(row, 2, glyph_item)
                self.table.setItem(row, 3, self._make_preview_item(glyph_idx))

            if self.filter_edit.text().strip():
                self._apply_filter(self.filter_edit.text())

            if 0 <= prev_row < row_count:
                self.table.selectRow(prev_row)
                self.glyph_picker.set_selected_glyph(self._glyph_map[bank_offset + prev_row])
        finally:
            self.table.blockSignals(False)
            self.table.setUpdatesEnabled(True)

    def _apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        self.table.setUpdatesEnabled(False)
        try:
            for row in range(self.table.rowCount()):
                if not needle:
                    self.table.setRowHidden(row, False)
                    continue
                matched = False
                for col in (0, 1, 2):
                    it = self.table.item(row, col)
                    if it is not None and needle in it.text().lower():
                        matched = True
                        break
                self.table.setRowHidden(row, not matched)
        finally:
            self.table.setUpdatesEnabled(True)

    def _on_row_selected(self, row: int, _: int, __: int, ___: int) -> None:
        abs_idx = self._current_bank_idx() * 256 + row
        if 0 <= row and 0 <= abs_idx < len(self._glyph_map):
            self.glyph_picker.set_selected_glyph(self._glyph_map[abs_idx])
        else:
            self.glyph_picker.set_selected_glyph(-1)

    def _commit_glyph_map(self, reason: str) -> None:
        if not self._d1_name or self._glyph_map_entry < 0 or not self._glyph_map:
            return
        new_bytes = bytes(self._glyph_map)
        self._archive_buffers[self._d1_name][self._glyph_map_entry] = new_bytes
        self.glyph_map_modified.emit(self._d1_name, self._glyph_map_entry, new_bytes)
        self.status_message.emit(reason)

    def _set_row_glyph(self, row: int, new_glyph: int) -> None:
        abs_idx = self._current_bank_idx() * 256 + row
        if row < 0 or not (0 <= abs_idx < len(self._glyph_map)):
            return
        new_glyph = max(0, min(255, new_glyph))
        if self._glyph_map[abs_idx] == new_glyph:
            return

        self._glyph_map[abs_idx] = new_glyph
        self.table.blockSignals(True)
        self.table.item(row, 2).setText(str(new_glyph))
        self.table.setItem(row, 3, self._make_preview_item(new_glyph))
        self.table.blockSignals(False)

        self.glyph_picker.set_selected_glyph(new_glyph)
        self._refresh_text_preview()
        self._commit_glyph_map(
            f"Mapped 0x{abs_idx:02X} ({abs_idx}) -> glyph #{new_glyph} in /{self._d1_name.lstrip('/')}[{self._glyph_map_entry}]."
        )

    def _on_table_item_changed(self, item: QtWidgets.QTableWidgetItem) -> None:
        if item.column() != 2:
            return
        row = item.row()
        abs_idx = self._current_bank_idx() * 256 + row
        if not (0 <= abs_idx < len(self._glyph_map)):
            return
        old_val = self._glyph_map[abs_idx]
        try:
            new_val = int(item.text().strip())
            if not (0 <= new_val <= 255):
                raise ValueError("Out of byte range")
        except ValueError:
            self.table.blockSignals(True)
            item.setText(str(old_val))
            self.table.blockSignals(False)
            self.status_message.emit("Glyph index must be an integer between 0 and 255.")
            return

        self._set_row_glyph(row, new_val)

    def _on_glyph_picked(self, glyph_idx: int) -> None:
        row = self.table.currentRow()
        if row < 0:
            self.status_message.emit("Select a character row on the left first.")
            return
        self._set_row_glyph(row, glyph_idx)

    def _on_unmap_selected(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self._set_row_glyph(row, 255)

    def _refresh_text_preview(self) -> None:
        self.text_preview.update_preview(
            self.sample_edit.text(),
            self._font_sprite,
            self._glyph_map,
            self._current_bank_idx() * 256,
            self._current_palette_idx(),
            self._current_src_mode(),
            scale=2,
        )

    def action_export_json(self) -> None:
        if not self._glyph_map:
            QtWidgets.QMessageBox.information(self, "No Glyph Map", "Open a modern BBD1 JAR with a /d1 font glyph map first.")
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Font Glyph Map JSON",
            f"bbd1_font_glyph_map_d1_{self._glyph_map_entry}.json",
            "JSON Files (*.json)",
        )
        if not out_path:
            return
        try:
            payload = {
                "archive": self._d1_name or "/d1",
                "entry": self._glyph_map_entry,
                "length": len(self._glyph_map),
                "map": list(self._glyph_map),
            }
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            self.status_message.emit(f"Exported glyph map to '{out_path}'.")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Export Glyph Map Error", str(exc))

    def action_import_json(self) -> None:
        if not self._glyph_map:
            QtWidgets.QMessageBox.information(self, "No Glyph Map", "Open a modern BBD1 JAR with a /d1 font glyph map first.")
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import Font Glyph Map JSON", "", "JSON Files (*.json);;All Files (*)"
        )
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            raw_list = loaded["map"] if isinstance(loaded, dict) and "map" in loaded else loaded
            if not isinstance(raw_list, list) or len(raw_list) != len(self._glyph_map):
                raise ValueError(f"Expected a list of {len(self._glyph_map)} integers (0..255).")
            vals = [int(v) for v in raw_list]
            if any(v < 0 or v > 255 for v in vals):
                raise ValueError("All glyph map entries must be integers in 0..255.")

            self._glyph_map = bytearray(vals)
            self._populate_table()
            self._refresh_text_preview()
            self._commit_glyph_map(f"Imported glyph map from '{os.path.basename(in_path)}'.")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Glyph Map Error", str(exc))
