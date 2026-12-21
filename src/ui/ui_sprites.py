from __future__ import annotations

from Qt import QtCore, QtGui, QtWidgets

from src.bbd1_codec import BBD1_KNOWN_ALPHA_PAIRS
from src.bbd1_legacy_codec import C380_SPRITE_META_MAP
from src.sprite_loader import BBD1FileCSprite, BBD1Sprite, load_legacy_sprite
from src.ui.ui_archive import describe_archive_entry
from src.ui.ui_images import ImagePreviewWidget


SPRITE_ARCHIVES = ("/d1", "/si", "/sm", "/smg", "/sb", "/sl")


class SpriteViewerTab(QtWidgets.QWidget):
    """BSprite viewer & PNG exporter for Block Breaker Deluxe 1 archives."""

    sprite_modified = QtCore.Signal(str, int, bytes)  # (archive, entry_idx, raw_bytes)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._archive_buffers: dict[str, list[bytes]] = {}
        self._is_legacy: bool = False
        self._legacy_names: list[str] = []
        self._sprite: BBD1Sprite | None = None
        self._anim_step: int = 0
        self._anim_timer = QtCore.QTimer(self)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)

        bar.addWidget(QtWidgets.QLabel("Archive:"))
        self.archive_combo = QtWidgets.QComboBox()
        self.archive_combo.currentTextChanged.connect(self._populate_entries)
        bar.addWidget(self.archive_combo)

        bar.addWidget(QtWidgets.QLabel("Entry:"))
        self.entry_combo = QtWidgets.QComboBox()
        self.entry_combo.setMinimumWidth(200)
        self.entry_combo.currentIndexChanged.connect(self._load_selected_sprite)
        bar.addWidget(self.entry_combo, 1)

        bar.addWidget(QtWidgets.QLabel("Mode:"))
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(["Frames", "Modules", "Animations"])
        self.mode_combo.currentIndexChanged.connect(self._populate_items)
        bar.addWidget(self.mode_combo)

        bar.addWidget(QtWidgets.QLabel("Pal:"))
        self.pal_spin = QtWidgets.QSpinBox()
        self.pal_spin.setRange(0, 0)
        self.pal_spin.valueChanged.connect(self._refresh_preview)
        bar.addWidget(self.pal_spin)

        bar.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4, 5, 6):
            self.scale_combo.addItem(f"{f}x", f)
        self.scale_combo.setCurrentIndex(1)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        bar.addWidget(self.scale_combo)

        self.chk_alpha = QtWidgets.QCheckBox("Alpha Map")
        self.chk_alpha.setChecked(True)
        self.chk_alpha.toggled.connect(self._refresh_preview)
        bar.addWidget(self.chk_alpha)

        self.btn_import = QtWidgets.QPushButton("Import PNG...")
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self.action_import_png)
        bar.addWidget(self.btn_import)

        self.btn_export = QtWidgets.QPushButton("Export PNG...")
        self.btn_export.clicked.connect(self.action_export_png)
        bar.addWidget(self.btn_export)

        layout.addLayout(bar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        left_box = QtWidgets.QWidget()
        left_lay = QtWidgets.QVBoxLayout(left_box)
        left_lay.setContentsMargins(0, 0, 0, 0)
        self.item_list = QtWidgets.QListWidget()
        self.item_list.currentRowChanged.connect(self._on_item_changed)
        left_lay.addWidget(self.item_list, 1)

        self.lbl_info = QtWidgets.QLabel("No sprite loaded")
        self.lbl_info.setWordWrap(True)
        left_lay.addWidget(self.lbl_info)
        splitter.addWidget(left_box)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.preview = ImagePreviewWidget()
        self.preview.set_scale(2)
        scroll.setWidget(self.preview)
        splitter.addWidget(scroll)

        splitter.setSizes([230, 550])
        layout.addWidget(splitter, 1)

    def load_archives(
        self,
        buffers: dict[str, list[bytes]],
        is_legacy: bool = False,
        legacy_names: list[str] | None = None,
    ) -> None:
        self._anim_timer.stop()
        self._archive_buffers = buffers
        self._is_legacy = is_legacy
        self._legacy_names = list(legacy_names or [])
        self.archive_combo.blockSignals(True)
        self.archive_combo.clear()
        for name in buffers.keys():
            low = name.lower()
            if (
                is_legacy
                and low
                in ("/bsprite", "/r2", "/r6", "/s.pak", "/f.pak", "/l0", "/l1", "/l2", "/l3", "/l4", "/s", "/ss",
                    "/gm", "/d", "/mn", "/g", "/b", "/b1", "/b2", "/cs", "/spl", "/file.c")
            ) or (
                not is_legacy and low in SPRITE_ARCHIVES
            ):
                self.archive_combo.addItem(name)
        self.archive_combo.blockSignals(False)

        if self.archive_combo.count() > 0:
            self._populate_entries(self.archive_combo.currentText())
        else:
            self.entry_combo.clear()
            self.item_list.clear()
            self.preview.set_image(QtGui.QImage())
        self._update_import_state()

    def _populate_entries(self, archive_name: str) -> None:
        self._anim_timer.stop()
        payloads = self._archive_buffers.get(archive_name, [])
        logical = archive_name.lstrip("/").lower()
        alpha_targets = set(BBD1_KNOWN_ALPHA_PAIRS.get(logical, {}).values())

        self.entry_combo.blockSignals(True)
        self.entry_combo.clear()
        for idx, blob in enumerate(payloads):
            if not blob or idx in alpha_targets:
                continue
            if logical == "file.c" and idx >= 52:
                continue
            if logical != "file.c" and blob.startswith(b"\x89PNG\r\n\x1a\n"):
                continue
            if not self._is_legacy and logical == "d1" and idx in (7, 8):
                continue
            if self._is_legacy and logical == "bsprite" and idx < len(self._legacy_names):
                desc = self._legacy_names[idx]
            else:
                desc = describe_archive_entry(archive_name, idx, blob, ".bin")
            self.entry_combo.addItem(f"[{idx:02d}] {desc}", idx)
        self.entry_combo.blockSignals(False)

        if self.entry_combo.count() > 0:
            self.entry_combo.setCurrentIndex(0)
            self._load_selected_sprite(0)

    def _load_selected_sprite(self, combo_idx: int) -> None:
        self._anim_timer.stop()
        self._sprite = None
        if combo_idx < 0:
            return

        arch = self.archive_combo.currentText()
        entry_idx = int(self.entry_combo.itemData(combo_idx))
        payloads = self._archive_buffers.get(arch, [])
        if not (0 <= entry_idx < len(payloads)):
            return

        logical = arch.lstrip("/").lower()
        alpha_idx = BBD1_KNOWN_ALPHA_PAIRS.get(logical, {}).get(entry_idx)
        alpha_blob = (
            payloads[alpha_idx]
            if (alpha_idx is not None and 0 <= alpha_idx < len(payloads))
            else None
        )

        try:
            if self._is_legacy and archive_name.lower() == "/file.c":
                meta_idx = C380_SPRITE_META_MAP.get(entry_idx, -1)
                meta_blob = payloads[meta_idx] if 0 <= meta_idx < len(payloads) else b""
                sp = BBD1FileCSprite(payloads[entry_idx], meta_blob)
            elif self._is_legacy:
                sp = load_legacy_sprite(payloads[entry_idx])
            else:
                sp = BBD1Sprite(payloads[entry_idx], alpha_map=alpha_blob)
        except Exception as exc:
            self.lbl_info.setText(f"Decode error: {exc}")
            self.item_list.clear()
            self.preview.set_image(QtGui.QImage())
            return

        self._sprite = sp
        self.pal_spin.blockSignals(True)
        self.pal_spin.setRange(0, max(0, sp.num_palettes - 1))
        self.pal_spin.setValue(0)
        self.pal_spin.blockSignals(False)
        self.chk_alpha.setEnabled(alpha_blob is not None)

        mode_str = "PNG Atlas" if (sp.bs_flags & 0x20000000) else f"Indexed fmt={sp.data_format}"
        self.lbl_info.setText(
            f"{mode_str}\n"
            f"Modules: {sp.num_modules} | Frames: {sp.num_frames} | Anims: {sp.num_anims}\n"
            f"Palettes: {sp.num_palettes} ({sp.num_colors} colors)"
        )
        self._populate_items()

    def _populate_items(self, *_) -> None:
        self._anim_timer.stop()
        self.item_list.blockSignals(True)
        self.item_list.clear()

        sp = self._sprite
        if sp is None:
            self.item_list.blockSignals(False)
            self.preview.set_image(QtGui.QImage())
            return

        mode = self.mode_combo.currentText()
        if mode == "Frames":
            for i in range(sp.num_frames):
                nmods = sp.frame_nmod[i] if i < len(sp.frame_nmod) else 1
                self.item_list.addItem(f"Frame {i:03d} ({nmods} mods)")
        elif mode == "Modules":
            for i in range(sp.num_modules):
                self.item_list.addItem(f"Module {i:03d} ({sp.mod_w[i]}x{sp.mod_h[i]})")
        else:
            for i in range(sp.num_anims):
                self.item_list.addItem(f"Anim {i:02d} ({sp.anim_nframes[i]} steps)")

        self.item_list.blockSignals(False)
        if self.item_list.count() > 0:
            self.item_list.setCurrentRow(0)
            self._on_item_changed(0)
        else:
            self.preview.set_image(QtGui.QImage())

    def _on_item_changed(self, row: int) -> None:
        self._anim_timer.stop()
        self._anim_step = 0
        self._refresh_preview()
        self._update_import_state()
        if self._sprite is not None and self.mode_combo.currentText() == "Animations" and row >= 0:
            self._anim_timer.start(120)

    def _on_anim_tick(self) -> None:
        self._anim_step += 1
        self._refresh_preview()

    def _update_import_state(self) -> None:
        sp = self._sprite
        is_mod = self.mode_combo.currentText() == "Modules"
        can_edit = bool(
            sp is not None
            and is_mod
            and (sp.bs_flags & 0x1000000) != 0
            and self.item_list.currentRow() >= 0
        )
        self.btn_import.setEnabled(can_edit)

    def _on_scale_changed(self, _: int) -> None:
        self.preview.set_scale(int(self.scale_combo.currentData()))

    def _current_image(self) -> QtGui.QImage:
        sp = self._sprite
        row = self.item_list.currentRow()
        if sp is None or row < 0:
            return QtGui.QImage()

        pal = self.pal_spin.value()
        use_al = self.chk_alpha.isChecked()
        mode = self.mode_combo.currentText()

        if mode == "Modules":
            return sp.render_module(row, pal_idx=pal, use_alpha_map=use_al)
        if mode == "Frames":
            img, _, _ = sp.render_frame(row, pal_idx=pal, use_alpha_map=use_al)
            return img
        info = sp.get_anim_frame_info(row, self._anim_step)
        if info is None:
            return QtGui.QImage()
        img, _, _ = sp.render_frame(info[0], pal_idx=pal, use_alpha_map=use_al)
        return img

    def _refresh_preview(self, *_) -> None:
        self.preview.set_image(self._current_image())

    def action_import_png(self) -> None:
        sp = self._sprite
        row = self.item_list.currentRow()
        if sp is None or self.mode_combo.currentText() != "Modules" or row < 0:
            return
        if (sp.bs_flags & 0x1000000) == 0:
            QtWidgets.QMessageBox.warning(self, "Unsupported Format", "Only indexed BSprite modules can be imported.")
            return

        mw, mh = sp.mod_w[row], sp.mod_h[row]
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, f"Import {mw}x{mh} Module PNG", "", "PNG Images (*.png);;All Files (*)"
        )
        if not in_path:
            return

        try:
            img = QtGui.QImage(in_path)
            if img.isNull():
                raise ValueError("Could not decode PNG image.")
            sp.replace_module_image(row, img, pal_idx=self.pal_spin.value())
            new_bytes = sp.to_bytes()
            arch = self.archive_combo.currentText()
            entry_idx = int(self.entry_combo.currentData())
            self._archive_buffers[arch][entry_idx] = new_bytes
            self._refresh_preview()
            self.sprite_modified.emit(arch, entry_idx, new_bytes)
            self.status_message.emit(f"Imported PNG into {arch}[{entry_idx:02d}] module {row:03d} ({mw}x{mh}).")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import PNG Error", str(exc))

    def action_export_png(self) -> None:
        img = self._current_image()
        if img.isNull():
            return
        arch = self.archive_combo.currentText().lstrip("/")
        entry_idx = int(self.entry_combo.currentData())
        row = self.item_list.currentRow()
        default_name = f"{arch}_{entry_idx:02d}_{self.mode_combo.currentText().lower()}_{row:03d}.png"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export PNG", default_name, "PNG Images (*.png)")
        if not out_path:
            return
        img.save(out_path, "PNG")
        self.status_message.emit(f"Exported '{out_path}'.")
