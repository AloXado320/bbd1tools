from __future__ import annotations

import json
import re

from Qt import QtCore, QtGui, QtWidgets

from src.bbd1_codec import (
    BBD1_LANGUAGE_NAMES,
    build_string_table,
    parse_string_table,
)
from src.bbd1_legacy_codec import (
    build_motol6_text_bin,
    build_str_file,
    parse_3220_t_file,
    parse_motol6_text_bin,
    parse_str_file,
)
from src.bbd1_midnight_codec import (
    build_midnight_strings,
    decode_midnight_string_text,
    encode_midnight_string_text,
    parse_midnight_strings,
)
from src.sprite_loader import BBD1Sprite
from src.ui.ui_images import ImagePreviewWidget


_TAG_RE = re.compile(r"\{(PAL:(?:RST|\d+)|G:\d+)\}")


def bytes_to_editable(raw: bytes) -> str:
    """Convert BBD1 string bytes into editable text preserving 0x01/0x02 control codes."""
    if b"\x01" not in raw and b"\x02" not in raw:
        return raw.decode("latin-1")

    parts: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        i += 1
        if b == 1 and i < n:
            p = raw[i]
            i += 1
            parts.append("{PAL:RST}" if p == 255 else f"{{PAL:{p}}}")
        elif b == 2 and i < n:
            g = raw[i]
            i += 1
            parts.append(f"{{G:{g}}}")
        else:
            parts.append(chr(b))
    return "".join(parts)


def editable_to_bytes(text: str) -> bytes:
    """Convert editable text with {PAL:x}/{G:x} tags back into raw BBD1 bytes."""
    if "{" not in text:
        return text.encode("latin-1", errors="replace")

    out = bytearray()
    pos = 0
    for m in _TAG_RE.finditer(text):
        if m.start() > pos:
            out.extend(text[pos : m.start()].encode("latin-1", errors="replace"))
        tag = m.group(1)
        if tag == "PAL:RST":
            out.extend(b"\x01\xff")
        elif tag.startswith("PAL:"):
            out.append(1)
            out.append(int(tag[4:]) & 0xFF)
        elif tag.startswith("G:"):
            out.append(2)
            out.append(int(tag[2:]) & 0xFF)
        pos = m.end()
    if pos < len(text):
        out.extend(text[pos:].encode("latin-1", errors="replace"))
    return bytes(out)


class _StringsTableModel(QtCore.QAbstractTableModel):
    """Virtual table model so switching languages or filtering is instant (O(1) UI cost)."""

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._strings: list[bytes] = []
        self._visible_indices: list[int] = []
        self._preview_cache: dict[int, str] = {}
        self._filter_needle: str = ""
        self._preview_decoder = bytes_to_editable

    def set_preview_decoder(self, decoder) -> None:
        self._preview_decoder = decoder
        self._preview_cache.clear()

    def set_strings(self, strings: list[bytes], filter_text: str = "") -> None:
        self.beginResetModel()
        self._strings = strings
        self._preview_cache.clear()
        self._filter_needle = filter_text.strip().lower()
        self._rebuild_visible()
        self.endResetModel()

    def set_filter(self, filter_text: str) -> None:
        needle = filter_text.strip().lower()
        if needle == self._filter_needle:
            return
        self.beginResetModel()
        self._filter_needle = needle
        self._rebuild_visible()
        self.endResetModel()

    def _get_preview(self, real_idx: int) -> str:
        txt = self._preview_cache.get(real_idx)
        if txt is None:
            txt = self._preview_decoder(self._strings[real_idx]).replace("\n", " / ")
            self._preview_cache[real_idx] = txt
        return txt

    def _rebuild_visible(self) -> None:
        needle = self._filter_needle
        if not needle:
            self._visible_indices = list(range(len(self._strings)))
            return
        out: list[int] = []
        for idx in range(len(self._strings)):
            if needle in f"{idx:03d}" or needle in self._get_preview(idx).lower():
                out.append(idx)
        self._visible_indices = out

    def real_index(self, view_row: int) -> int:
        if 0 <= view_row < len(self._visible_indices):
            return self._visible_indices[view_row]
        return -1

    def notify_string_updated(self, view_row: int, real_idx: int) -> None:
        self._preview_cache.pop(real_idx, None)
        if 0 <= view_row < len(self._visible_indices):
            idx = self.index(view_row, 1)
            self.dataChanged.emit(idx, idx, [QtCore.Qt.DisplayRole])

    def rowCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._visible_indices)

    def columnCount(self, parent: QtCore.QModelIndex = QtCore.QModelIndex()) -> int:
        return 0 if parent.isValid() else 2

    def headerData(self, section: int, orientation, role=QtCore.Qt.DisplayRole):
        if role == QtCore.Qt.DisplayRole and orientation == QtCore.Qt.Horizontal:
            return "ID" if section == 0 else "Text"
        return None

    def data(self, index: QtCore.QModelIndex, role=QtCore.Qt.DisplayRole):
        if not index.isValid() or role != QtCore.Qt.DisplayRole:
            return None
        real_idx = self._visible_indices[index.row()]
        if index.column() == 0:
            return f"{real_idx:03d}"
        return self._get_preview(real_idx)


class StringsEditorTab(QtWidgets.QWidget):
    """Editor for /s string tables with live BBD1 bitmap font preview."""

    modified = QtCore.Signal()
    status_message = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._s_entries: list[bytes] = []
        self._is_legacy: bool = False
        self._is_midnight: bool = False
        self._legacy_str_files: dict[str, bytes] = {}
        self._cur_str_name: str = ""
        self._fonts: dict[int, BBD1Sprite] = {}
        self._glyph_map: bytes | None = None

        self._cur_lang: int = -1
        self._strings: list[bytes] = []
        self._cur_view_row: int = -1
        self._cur_real_idx: int = -1
        self._updating_editor: bool = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Top toolbar
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)

        bar.addWidget(QtWidgets.QLabel("Language:"))
        self.lang_combo = QtWidgets.QComboBox()
        self.lang_combo.setMinimumWidth(130)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_changed)
        bar.addWidget(self.lang_combo)

        bar.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Search index or text...")
        self.filter_edit.textChanged.connect(self._filter_table)
        bar.addWidget(self.filter_edit, 1)

        btn_import = QtWidgets.QPushButton("Import JSON...")
        btn_import.clicked.connect(self.action_import_json)
        bar.addWidget(btn_import)

        btn_export = QtWidgets.QPushButton("Export JSON...")
        btn_export.clicked.connect(self.action_export_json)
        bar.addWidget(btn_export)

        layout.addLayout(bar)

        # Main horizontal splitter: virtual table on left, editor + font preview on right
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self._model = _StringsTableModel(self)
        self.table = QtWidgets.QTableView()
        self.table.setModel(self._model)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Fixed)
        self.table.setColumnWidth(0, 46)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.selectionModel().currentRowChanged.connect(self._on_row_changed)
        splitter.addWidget(self.table)

        right = QtWidgets.QWidget()
        r_lay = QtWidgets.QVBoxLayout(right)
        r_lay.setContentsMargins(2, 0, 0, 0)
        r_lay.setSpacing(4)

        self.lbl_entry = QtWidgets.QLabel("Entry: None")
        r_lay.addWidget(self.lbl_entry)

        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.setMaximumHeight(140)
        self.text_edit.setPlaceholderText("Select a string row to edit. Control tags: {PAL:0}, {PAL:RST}, {G:12}")
        self.text_edit.textChanged.connect(self._on_text_edited)
        r_lay.addWidget(self.text_edit)

        # Font preview controls
        pbar = QtWidgets.QHBoxLayout()
        pbar.setSpacing(4)

        pbar.addWidget(QtWidgets.QLabel("Font:"))
        self.font_combo = QtWidgets.QComboBox()
        self.font_combo.addItem("d1[1] Small / Body", 1)
        self.font_combo.addItem("d1[2] Large / Title", 2)
        self.font_combo.addItem("d1[0] HUD / Digits", 0)
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        pbar.addWidget(self.font_combo)

        pbar.addWidget(QtWidgets.QLabel("Pal:"))
        self.pal_spin = QtWidgets.QSpinBox()
        self.pal_spin.setRange(0, 0)
        self.pal_spin.valueChanged.connect(self._refresh_preview)
        pbar.addWidget(self.pal_spin)

        pbar.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4):
            self.scale_combo.addItem(f"{f}x", f)
        self.scale_combo.setCurrentIndex(1)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        pbar.addWidget(self.scale_combo)

        pbar.addWidget(QtWidgets.QLabel("Wrap:"))
        self.wrap_spin = QtWidgets.QSpinBox()
        self.wrap_spin.setRange(0, 400)
        self.wrap_spin.setValue(216)
        self.wrap_spin.setSuffix(" px")
        self.wrap_spin.setSpecialValueText("Off")
        self.wrap_spin.valueChanged.connect(self._refresh_preview)
        pbar.addWidget(self.wrap_spin)

        r_lay.addLayout(pbar)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.preview = ImagePreviewWidget()
        self.preview.set_scale(2)
        scroll.setWidget(self.preview)
        r_lay.addWidget(scroll, 1)

        splitter.addWidget(right)
        splitter.setSizes([340, 480])
        layout.addWidget(splitter, 1)

    def load_data(
        self,
        s_entries: list[bytes],
        fonts: dict[int, BBD1Sprite],
        glyph_map: bytes | None,
        is_legacy: bool = False,
        legacy_str_files: dict[str, bytes] | None = None,
        is_midnight: bool = False,
    ) -> None:
        self._s_entries = s_entries
        self._is_legacy = is_legacy
        self._is_midnight = is_midnight
        self._legacy_str_files = legacy_str_files if legacy_str_files is not None else {}
        self._cur_str_name = ""
        self._fonts = fonts
        self._glyph_map = glyph_map
        self._model.set_preview_decoder(
            (lambda b: decode_midnight_string_text(b)) if is_midnight else bytes_to_editable
        )

        self.lang_combo.blockSignals(True)
        self.lang_combo.clear()
        if is_midnight:
            self.lang_combo.addItem("strings.str (UTF-16LE)", "/strings.str")
        elif is_legacy:
            for fname in sorted(self._legacy_str_files.keys()):
                self.lang_combo.addItem(fname, fname)
        else:
            num_langs = (len(s_entries) + 1) // 2
            for lang in range(num_langs):
                if s_entries[lang * 2]:
                    name = BBD1_LANGUAGE_NAMES.get(lang, f"Language {lang}")
                    self.lang_combo.addItem(f"{lang}: {name}", lang)
        self.lang_combo.blockSignals(False)

        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        if is_midnight:
            for fid in sorted(fonts.keys()):
                sp = fonts[fid]
                self.font_combo.addItem(getattr(sp, "name", f"PC bitmap font {fid}"), fid)
        elif is_legacy:
            self.font_combo.addItem("font1.bsprite (Small)", 1)
            self.font_combo.addItem("font5.bsprite (Large)", 2)
            self.font_combo.addItem("font_i.bsprite (HUD)", 0)
        else:
            self.font_combo.addItem("d1[1] Small / Body", 1)
            self.font_combo.addItem("d1[2] Large / Title", 2)
            self.font_combo.addItem("d1[0] HUD / Digits", 0)
        self.font_combo.blockSignals(False)

        self._on_font_changed()
        if self.lang_combo.count() > 0:
            self.lang_combo.setCurrentIndex(0)
            self._on_lang_changed(0)
        else:
            self._cur_lang = -1
            self._strings = []
            self._model.set_strings([])
            self._show_row(-1)

    def _on_lang_changed(self, combo_idx: int) -> None:
        if combo_idx < 0:
            self._cur_lang = -1
            self._strings = []
            self._model.set_strings([])
            self._show_row(-1)
            return

        if self._is_midnight:
            self._cur_str_name = str(self.lang_combo.itemData(combo_idx))
            self._cur_lang = combo_idx
            raw = self._legacy_str_files.get(self._cur_str_name, b"")
            self._strings = parse_midnight_strings(raw)
        elif self._is_legacy:
            self._cur_str_name = str(self.lang_combo.itemData(combo_idx))
            self._cur_lang = combo_idx
            raw = self._legacy_str_files.get(self._cur_str_name, b"")
            if self._cur_str_name.lower() == "/t":
                self._strings = parse_3220_t_file(raw)
            elif self._cur_str_name.lower().endswith(".bin"):
                self._strings = parse_motol6_text_bin(raw)
            else:
                self._strings = parse_str_file(raw)
        else:
            lang = int(self.lang_combo.itemData(combo_idx))
            self._cur_lang = lang
            text_blob = self._s_entries[lang * 2]
            off_blob = self._s_entries[lang * 2 + 1] if (lang * 2 + 1) < len(self._s_entries) else None
            self._strings = parse_string_table(text_blob, off_blob)

        self._model.set_strings(self._strings, self.filter_edit.text())
        if self._model.rowCount() > 0:
            self.table.selectRow(0)
            self._show_row(0)
        else:
            self._show_row(-1)

    def _filter_table(self, query: str) -> None:
        self._model.set_filter(query)
        if self._model.rowCount() > 0:
            self.table.selectRow(0)
            self._show_row(0)
        else:
            self._show_row(-1)

    def _on_row_changed(self, current: QtCore.QModelIndex, _prev: QtCore.QModelIndex) -> None:
        self._show_row(current.row() if current.isValid() else -1)

    def _show_row(self, view_row: int) -> None:
        self._updating_editor = True
        real_idx = self._model.real_index(view_row)
        self._cur_view_row = view_row
        self._cur_real_idx = real_idx

        if not (0 <= real_idx < len(self._strings)):
            self.lbl_entry.setText("Entry: None")
            self.text_edit.setPlainText("")
            self.preview.set_image(QtGui.QImage())
            self._updating_editor = False
            return

        raw = self._strings[real_idx]
        self.lbl_entry.setText(f"Entry #{real_idx:03d} ({len(raw)} bytes)")
        text = decode_midnight_string_text(raw) if self._is_midnight else bytes_to_editable(raw)
        self.text_edit.setPlainText(text)
        self._updating_editor = False
        self._refresh_preview()

    def _on_text_edited(self) -> None:
        if self._updating_editor or self._cur_lang < 0:
            return
        real_idx = self._cur_real_idx
        if not (0 <= real_idx < len(self._strings)):
            return

        text = self.text_edit.toPlainText()
        raw = encode_midnight_string_text(text) if self._is_midnight else editable_to_bytes(text)
        self._strings[real_idx] = raw
        self.lbl_entry.setText(f"Entry #{real_idx:03d} ({len(raw)} bytes)")
        self._model.notify_string_updated(self._cur_view_row, real_idx)

        try:
            if self._is_midnight:
                self._legacy_str_files[self._cur_str_name] = build_midnight_strings(self._strings)
            elif self._is_legacy:
                if self._cur_str_name.lower().endswith(".bin"):
                    self._legacy_str_files[self._cur_str_name] = build_motol6_text_bin(self._strings)
                else:
                    self._legacy_str_files[self._cur_str_name] = build_str_file(self._strings)
            else:
                text_blob, off_blob = build_string_table(self._strings)
                self._s_entries[self._cur_lang * 2] = text_blob
                while len(self._s_entries) <= self._cur_lang * 2 + 1:
                    self._s_entries.append(b"")
                self._s_entries[self._cur_lang * 2 + 1] = off_blob
            self.modified.emit()
        except Exception as exc:
            self.status_message.emit(f"String table error: {exc}")

        self._refresh_preview()

    def _on_font_changed(self, *_) -> None:
        fid = int(self.font_combo.currentData()) if self.font_combo.currentIndex() >= 0 else 1
        sp = self._fonts.get(fid)
        max_pal = max(0, sp.num_palettes - 1) if sp is not None else 0
        self.pal_spin.blockSignals(True)
        self.pal_spin.setRange(0, max_pal)
        if self.pal_spin.value() > max_pal:
            self.pal_spin.setValue(0)
        self.pal_spin.blockSignals(False)
        self._refresh_preview()

    def _on_scale_changed(self, _: int) -> None:
        self.preview.set_scale(int(self.scale_combo.currentData()))

    def _refresh_preview(self, *_) -> None:
        real_idx = self._cur_real_idx
        fid = int(self.font_combo.currentData()) if self.font_combo.currentIndex() >= 0 else 1
        sp = self._fonts.get(fid)
        if sp is None or not (0 <= real_idx < len(self._strings)):
            self.preview.set_image(QtGui.QImage())
            return

        img = sp.render_text(
            self._strings[real_idx],
            glyph_map=self._glyph_map,
            base_pal=self.pal_spin.value(),
            max_width=self.wrap_spin.value(),
        )
        self.preview.set_image(img)

    def action_export_json(self) -> None:
        if self._cur_lang < 0 or not self._strings:
            return
        default_name = f"bbd1_strings_lang{self._cur_lang}.json"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Strings JSON", default_name, "JSON Files (*.json)"
        )
        if not out_path:
            return
        if self._is_midnight:
            payload = [decode_midnight_string_text(b) for b in self._strings]
        else:
            payload = [bytes_to_editable(b) for b in self._strings]
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        self.status_message.emit(f"Exported {len(payload)} strings to '{out_path}'.")

    def action_import_json(self) -> None:
        if self._cur_lang < 0:
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import Strings JSON", "", "JSON Files (*.json)"
        )
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                items = json.load(f)
            if not isinstance(items, list):
                raise ValueError("JSON must be an array of strings.")
            if self._is_midnight:
                new_list = [encode_midnight_string_text(str(s)) for s in items]
                self._legacy_str_files[self._cur_str_name] = build_midnight_strings(new_list)
            else:
                new_list = [editable_to_bytes(str(s)) for s in items]
            if self._is_legacy and not self._is_midnight:
                if self._cur_str_name.lower().endswith(".bin"):
                    self._legacy_str_files[self._cur_str_name] = build_motol6_text_bin(new_list)
                else:
                    self._legacy_str_files[self._cur_str_name] = build_str_file(new_list)
            elif not self._is_midnight:
                text_blob, off_blob = build_string_table(new_list)
                self._s_entries[self._cur_lang * 2] = text_blob
                while len(self._s_entries) <= self._cur_lang * 2 + 1:
                    self._s_entries.append(b"")
                self._s_entries[self._cur_lang * 2 + 1] = off_blob
            self._on_lang_changed(self.lang_combo.currentIndex())
            self.modified.emit()
            self.status_message.emit(f"Imported {len(new_list)} strings into language {self._cur_lang}.")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Strings Error", str(exc))
