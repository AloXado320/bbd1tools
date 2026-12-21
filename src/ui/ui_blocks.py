from __future__ import annotations

from Qt import QtCore, QtGui, QtWidgets

from src.bbd1_codec import BRICK_H, BRICK_LABELS, BRICK_W
from src.bbd1_legacy_codec import LEGACY_BRICK_LABELS, legacy_brick_frame_index
from src.sprite_loader import BBD1Sprite


BLOCK_FILTER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("all", "All Blocks"),
    ("si2", "Standard (/si[2])"),
    ("minigame", "Minigame (/smg[3..4])"),
    ("special", "Special / Mapped"),
)


def _event_xy(event) -> tuple[int, int]:
    if hasattr(event, "position"):
        pt = event.position()
        return int(pt.x()), int(pt.y())
    return int(event.x()), int(event.y())


class BlockPalettePickerWidget(QtWidgets.QWidget):
    """Clickable palette swatch grid matching bbd2tools Blocks tab."""

    color_selected = QtCore.Signal(int)
    color_edit_requested = QtCore.Signal(int)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)

        self._colors: list[int] = []
        self._selected_idx: int = 0
        self._swatch_size: int = 22
        self._cols: int = 8
        self.setMouseTracking(True)

    def set_colors(self, colors: list[int], selected_idx: int | None = None) -> None:
        self._colors = list(colors)
        if selected_idx is not None:
            self._selected_idx = max(0, min(selected_idx, max(0, len(self._colors) - 1)))
        rows = max(1, (len(self._colors) + self._cols - 1) // self._cols)
        self.setMinimumSize(self._cols * self._swatch_size + 4, rows * self._swatch_size + 4)
        self.resize(self.minimumSize())
        self.update()

    def _index_at(self, x: int, y: int) -> int:
        col = (x - 2) // self._swatch_size
        row = (y - 2) // self._swatch_size
        if 0 <= col < self._cols and row >= 0:
            idx = row * self._cols + col
            if 0 <= idx < len(self._colors):
                return idx
        return -1

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        mx, my = _event_xy(event)
        idx = self._index_at(mx, my)
        if idx >= 0:
            self._selected_idx = idx
            self.update()
            self.color_selected.emit(idx)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        mx, my = _event_xy(event)
        idx = self._index_at(mx, my)
        if idx >= 0:
            self.color_edit_requested.emit(idx)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#181B22"))
        sz = self._swatch_size

        for idx, argb in enumerate(self._colors):
            col = idx % self._cols
            row = idx // self._cols
            rx = col * sz + 2
            ry = row * sz + 2

            half = (sz - 2) // 2
            painter.fillRect(rx, ry, sz - 2, sz - 2, QtGui.QColor("#444444"))
            painter.fillRect(rx, ry, half, half, QtGui.QColor("#777777"))
            painter.fillRect(rx + half, ry + half, half, half, QtGui.QColor("#777777"))

            a = (argb >> 24) & 0xFF
            r = (argb >> 16) & 0xFF
            g = (argb >> 8) & 0xFF
            b = argb & 0xFF
            painter.fillRect(rx, ry, sz - 2, sz - 2, QtGui.QColor(r, g, b, a))

            if idx == self._selected_idx:
                painter.setPen(QtGui.QPen(QtGui.QColor("#00FF99"), 2))
            else:
                painter.setPen(QtGui.QColor("#111318"))
            painter.drawRect(rx, ry, sz - 2, sz - 2)


class BlockPreviewCanvasWidget(QtWidgets.QWidget):
    """Zoomable checkerboard canvas showing a BBD1 block frame with pixel grid & hover."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._image: QtGui.QImage = QtGui.QImage()
        self._zoom: int = 8
        self._show_grid: bool = True
        self._hover_px: tuple[int, int] | None = None
        self.setMouseTracking(True)
        self.setMinimumSize(220, 200)

    def set_image(self, image: QtGui.QImage) -> None:
        self._image = image
        self._update_bounds()
        self.update()

    def set_zoom(self, zoom: int) -> None:
        self._zoom = max(2, min(16, zoom))
        self._update_bounds()
        self.update()

    def set_show_grid(self, show: bool) -> None:
        self._show_grid = show
        self.update()

    def _update_bounds(self) -> None:
        if self._image.isNull():
            self.setMinimumSize(220, 200)
            self.resize(220, 200)
            return
        w = max(220, self._image.width() * self._zoom + 32)
        h = max(200, self._image.height() * self._zoom + 32)
        self.setMinimumSize(w, h)
        self.resize(w, h)

    def _image_origin(self) -> tuple[int, int]:
        dw = self._image.width() * self._zoom
        dh = self._image.height() * self._zoom
        return (self.width() - dw) // 2, (self.height() - dh) // 2

    def mouseMoveEvent(self, event) -> None:
        if self._image.isNull():
            return
        mx, my = _event_xy(event)
        ox, oy = self._image_origin()
        px = (mx - ox) // self._zoom
        py = (my - oy) // self._zoom
        pt = (px, py) if (0 <= px < self._image.width() and 0 <= py < self._image.height()) else None
        if pt != self._hover_px:
            self._hover_px = pt
            self.update()

    def leaveEvent(self, event) -> None:
        self._hover_px = None
        self.update()

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        tile = 8
        c1 = QtGui.QColor("#232730")
        c2 = QtGui.QColor("#2D323E")
        for y in range(0, self.height(), tile):
            for x in range(0, self.width(), tile):
                painter.fillRect(x, y, tile, tile, c1 if ((x // tile + y // tile) % 2 == 0) else c2)

        if self._image.isNull():
            painter.setPen(QtGui.QColor("#9AA4B2"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Select a block to preview its sprite")
            return

        ox, oy = self._image_origin()
        z = self._zoom
        iw, ih = self._image.width(), self._image.height()
        dw, dh = iw * z, ih * z

        painter.drawPixmap(ox, oy, dw, dh, QtGui.QPixmap.fromImage(self._image))

        if self._show_grid and z >= 4:
            painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 32), 1))
            for x in range(iw + 1):
                painter.drawLine(ox + x * z, oy, ox + x * z, oy + dh)
            for y in range(ih + 1):
                painter.drawLine(ox, oy + y * z, ox + dw, oy + y * z)

        painter.setPen(QtGui.QPen(QtGui.QColor("#6E7B91"), 1))
        painter.drawRect(ox, oy, dw, dh)

        if self._hover_px is not None:
            hx, hy = self._hover_px
            painter.setPen(QtGui.QPen(QtGui.QColor("#00FF99"), 2))
            painter.drawRect(ox + hx * z, oy + hy * z, z, z)


class BlocksBrowserTab(QtWidgets.QWidget):
    """BBD1 Blocks tab modeled after bbd2tools ui_tileset_bbd2.py."""

    open_sprite_requested = QtCore.Signal(str, int, str, int)  # (archive, entry_idx, view_mode, item_idx)
    sprite_modified = QtCore.Signal(str, int, bytes)           # (archive, entry_idx, raw_bytes)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._is_legacy: bool = False
        self._legacy_source: tuple[str, int] = ("/bsprite", -1)
        self._brick_sprite: BBD1Sprite | None = None
        self._dice_sprite: BBD1Sprite | None = None
        self._suit_sprite: BBD1Sprite | None = None

        self._selected_block_id: int = -1
        self._current_sprite: BBD1Sprite | None = None
        self._current_target: tuple[str, int, str, int] | None = None
        self._active_color_idx: int = 0

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Toolbar
        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)

        bar.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.currentIndexChanged.connect(self._on_palette_changed)
        bar.addWidget(self.palette_combo)

        bar.addWidget(QtWidgets.QLabel("Zoom:"))
        self.zoom_combo = QtWidgets.QComboBox()
        for z in (2, 4, 6, 8, 10, 12):
            self.zoom_combo.addItem(f"{z}x", z)
        self.zoom_combo.setCurrentIndex(3)  # 8x default
        self.zoom_combo.currentIndexChanged.connect(self._on_zoom_changed)
        bar.addWidget(self.zoom_combo)

        self.chk_grid = QtWidgets.QCheckBox("Grid")
        self.chk_grid.setChecked(True)
        self.chk_grid.toggled.connect(self.preview_canvas.set_show_grid if hasattr(self, "preview_canvas") else (lambda _: None))
        bar.addWidget(self.chk_grid)

        bar.addStretch(1)

        self.btn_export_png = QtWidgets.QPushButton("Export PNG...")
        self.btn_export_png.setEnabled(False)
        self.btn_export_png.clicked.connect(self.action_export_png)
        bar.addWidget(self.btn_export_png)
        layout.addLayout(bar)

        self.lbl_info = QtWidgets.QLabel("Open a JAR file to inspect BBD1 block sprites.")
        layout.addWidget(self.lbl_info)

        # 3-pane splitter matching bbd2tools Blocks tab
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        # Left: Filter combo + Block list
        self.left_box = QtWidgets.QGroupBox("Blocks (/si[2] + /smg)")
        left_layout = QtWidgets.QVBoxLayout(self.left_box)
        left_layout.setContentsMargins(4, 6, 4, 4)
        left_layout.setSpacing(4)

        self.filter_combo = QtWidgets.QComboBox()
        for key, label in BLOCK_FILTER_OPTIONS:
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        left_layout.addWidget(self.filter_combo)

        self.block_list = QtWidgets.QListWidget()
        self.block_list.setIconSize(QtCore.QSize(38, 20))
        self.block_list.currentItemChanged.connect(self._on_block_selected)
        left_layout.addWidget(self.block_list, 1)
        splitter.addWidget(self.left_box)

        # Center: Preview canvas
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.preview_canvas = BlockPreviewCanvasWidget()
        self.chk_grid.toggled.connect(self.preview_canvas.set_show_grid)
        scroll.setWidget(self.preview_canvas)
        splitter.addWidget(scroll)

        # Right: Palette swatches + Block/Sprite info + Jump button
        right_widget = QtWidgets.QWidget()
        right_widget.setMinimumWidth(215)
        rl = QtWidgets.QVBoxLayout(right_widget)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)

        pal_box = QtWidgets.QGroupBox("Sprite Palette (Dbl-Click Edit)")
        pl = QtWidgets.QVBoxLayout(pal_box)
        pl.setContentsMargins(4, 6, 4, 4)
        pl.setSpacing(3)
        self.lbl_color = QtWidgets.QLabel("Color: -")
        pl.addWidget(self.lbl_color)

        pal_scroll = QtWidgets.QScrollArea()
        pal_scroll.setWidgetResizable(False)
        self.palette_picker = BlockPalettePickerWidget()
        self.palette_picker.color_selected.connect(self._on_color_selected)
        self.palette_picker.color_edit_requested.connect(self._on_edit_palette_color)
        pal_scroll.setWidget(self.palette_picker)
        pl.addWidget(pal_scroll, 1)
        rl.addWidget(pal_box, 1)

        meta_box = QtWidgets.QGroupBox("Block Mapping")
        mf = QtWidgets.QFormLayout(meta_box)
        mf.setContentsMargins(6, 6, 6, 6)
        mf.setSpacing(4)

        self.lbl_block_id = QtWidgets.QLabel("-")
        mf.addRow("Block ID:", self.lbl_block_id)

        self.lbl_source = QtWidgets.QLabel("-")
        mf.addRow("Source:", self.lbl_source)

        self.lbl_size = QtWidgets.QLabel("-")
        mf.addRow("Size:", self.lbl_size)

        self.lbl_note = QtWidgets.QLabel("-")
        self.lbl_note.setWordWrap(True)
        mf.addRow("Role:", self.lbl_note)

        self.btn_edit_sprite = QtWidgets.QPushButton("Open in Sprites ->")
        self.btn_edit_sprite.setEnabled(False)
        self.btn_edit_sprite.clicked.connect(self._on_jump_to_sprite)
        mf.addRow(self.btn_edit_sprite)

        rl.addWidget(meta_box)
        splitter.addWidget(right_widget)

        splitter.setSizes([215, 350, 215])
        layout.addWidget(splitter, 1)

    def load_data(
        self,
        brick_sprite: BBD1Sprite | None,
        dice_sprite: BBD1Sprite | None,
        suit_sprite: BBD1Sprite | None,
        is_legacy: bool = False,
        legacy_source: tuple[str, int] = ("/bsprite", -1),
    ) -> None:
        self._is_legacy = is_legacy
        self._legacy_source = legacy_source
        self._brick_sprite = brick_sprite
        self._dice_sprite = dice_sprite
        self._suit_sprite = suit_sprite
        if is_legacy:
            arch, ent = legacy_source
            self.left_box.setTitle(f"Blocks ({arch}[{ent}])" if ent >= 0 else "Blocks (/sprite_bricks.bsprite)")
        else:
            self.left_box.setTitle("Blocks (/si[2] + /smg)")
        self._populate_block_list(select_block_id=self._selected_block_id)

    def _classify_and_target(
        self, block_id: int
    ) -> tuple[str, BBD1Sprite | None, tuple[str, int, str, int] | None, str]:
        if self._is_legacy:
            f_idx = legacy_brick_frame_index(block_id)
            arch, ent = self._legacy_source
            mode = "Animations" if (self._brick_sprite is not None and self._brick_sprite.num_anims > 0) else "Modules"
            lbl = f"{arch}[{ent}] anim {f_idx}" if ent >= 0 else f"/sprite_bricks.bsprite anim {f_idx}"
            return "si2", self._brick_sprite, (arch, ent, mode, f_idx), lbl
        if block_id == 24:
            return "minigame", self._dice_sprite, ("/smg", 3, "Frames", 0), "Dice halves (frames 0..5)"
        if block_id == 22:
            return "minigame", self._suit_sprite, ("/smg", 4, "Frames", 0), "Poker suit faces (frames 0..3)"
        if block_id in (27, 28):
            return "special", self._brick_sprite, ("/si", 2, "Frames", 4), "Drawn as /si[2] frame 4 (Bonus brick)"
        frame_idx = block_id - 1
        return "si2", self._brick_sprite, ("/si", 2, "Frames", frame_idx), f"Drawn as /si[2] frame {frame_idx}"

    def _render_block_image(self, block_id: int, pal_idx: int = 0) -> QtGui.QImage:
        if block_id <= 0:
            return QtGui.QImage()
        if self._is_legacy:
            if self._brick_sprite is not None:
                f_idx = legacy_brick_frame_index(block_id)
                if 0 <= f_idx < self._brick_sprite.num_frames:
                    img, _, _ = self._brick_sprite.render_frame(f_idx, pal_idx=pal_idx)
                    return img
            return QtGui.QImage()
        if block_id == 24 and self._dice_sprite is not None:
            canvas = QtGui.QImage(BRICK_W, BRICK_H, QtGui.QImage.Format_ARGB32)
            canvas.fill(0)
            p = QtGui.QPainter(canvas)
            self._dice_sprite.paint_frame_at(p, 0, 0, 0, pal_idx=pal_idx)
            self._dice_sprite.paint_frame_at(p, 5, 9, 0, pal_idx=pal_idx)
            p.end()
            return canvas
        if block_id == 22 and self._suit_sprite is not None:
            img, _, _ = self._suit_sprite.render_frame(0, pal_idx=pal_idx)
            return img
        if self._brick_sprite is not None:
            frame_idx = 4 if block_id in (27, 28) else (block_id - 1)
            if 0 <= frame_idx < self._brick_sprite.num_frames:
                img, _, _ = self._brick_sprite.render_frame(frame_idx, pal_idx=pal_idx)
                return img
        return QtGui.QImage()

    def _populate_block_list(self, select_block_id: int = -1) -> None:
        self.block_list.blockSignals(True)
        self.block_list.clear()

        if self._brick_sprite is None and self._dice_sprite is None and self._suit_sprite is None:
            self.block_list.blockSignals(False)
            self._selected_block_id = -1
            self._current_sprite = None
            self._current_target = None
            self.preview_canvas.set_image(QtGui.QImage())
            self.palette_picker.set_colors([])
            self.btn_edit_sprite.setEnabled(False)
            self.btn_export_png.setEnabled(False)
            return

        f_mode = str(self.filter_combo.currentData())
        selected_item: QtWidgets.QListWidgetItem | None = None

        catalog = LEGACY_BRICK_LABELS if self._is_legacy else BRICK_LABELS
        for bid, label in catalog.items():
            if bid == 0:
                continue
            kind, _sp, target, _note = self._classify_and_target(bid)
            if f_mode != "all" and kind != f_mode:
                continue

            badge = f" [{target[0]}{target[1]:02d}]" if target is not None else ""
            item = QtWidgets.QListWidgetItem(f"{bid:02d} - {label}{badge}")
            item.setData(QtCore.Qt.UserRole, bid)

            img = self._render_block_image(bid, 0)
            if not img.isNull():
                pm = QtGui.QPixmap.fromImage(img).scaled(
                    38, 20, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation
                )
                item.setIcon(QtGui.QIcon(pm))
            self.block_list.addItem(item)

            if bid == select_block_id:
                selected_item = item

        if selected_item is None and self.block_list.count() > 0:
            selected_item = self.block_list.item(0)
        if selected_item is not None:
            self.block_list.setCurrentItem(selected_item)

        self.block_list.blockSignals(False)
        self._on_block_selected(selected_item, None)

    def _on_filter_changed(self, _: int) -> None:
        self._populate_block_list(select_block_id=self._selected_block_id)

    def _on_block_selected(
        self,
        current: QtWidgets.QListWidgetItem | None,
        _: QtWidgets.QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._selected_block_id = -1
            self._current_sprite = None
            self._current_target = None
            self.preview_canvas.set_image(QtGui.QImage())
            self.palette_picker.set_colors([])
            self.btn_edit_sprite.setEnabled(False)
            self.btn_export_png.setEnabled(False)
            return

        bid = int(current.data(QtCore.Qt.UserRole))
        self._selected_block_id = bid
        kind, sp, target, note = self._classify_and_target(bid)
        self._current_sprite = sp
        self._current_target = target

        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        if sp is not None and sp.num_palettes > 0:
            for p_idx in range(sp.num_palettes):
                self.palette_combo.addItem(f"{p_idx}", p_idx)
        self.palette_combo.blockSignals(False)

        self._refresh_view()

        self.lbl_block_id.setText(f"{bid:02d} ({kind})")
        if target is not None:
            arch, ent, mode, f_idx = target
            self.lbl_source.setText(f"{arch}[{ent}] #{f_idx}")
            self.btn_edit_sprite.setEnabled(sp is not None)
            self.btn_edit_sprite.setText(f"Open {arch}[{ent}] in Sprites ->")
        else:
            self.lbl_source.setText("-")
            self.btn_edit_sprite.setEnabled(False)
        self.lbl_note.setText(note)

    def _current_pal_idx(self) -> int:
        return int(self.palette_combo.currentData()) if self.palette_combo.count() > 0 else 0

    def _refresh_view(self) -> None:
        bid = self._selected_block_id
        sp = self._current_sprite
        pal_idx = self._current_pal_idx()

        img = self._render_block_image(bid, pal_idx)
        self.preview_canvas.set_image(img)
        self.btn_export_png.setEnabled(not img.isNull())

        if not img.isNull():
            self.lbl_size.setText(f"{img.width()} x {img.height()} px")
            self.lbl_info.setText(
                f"Block #{bid:02d} - {BRICK_LABELS.get(bid, '')} | {img.width()}x{img.height()} px"
            )
        else:
            self.lbl_size.setText("-")
            self.lbl_info.setText(f"Block #{bid:02d} - no sprite frame mapped.")

        if sp is not None and sp.palettes and 0 <= pal_idx < len(sp.palettes):
            self.palette_picker.set_colors(sp.palettes[pal_idx], selected_idx=0)
            self._on_color_selected(0)
        else:
            self.palette_picker.set_colors([])
            self.lbl_color.setText("Color: - (PNG atlas / none)")

    def _on_palette_changed(self, _: int) -> None:
        self._refresh_view()

    def _on_zoom_changed(self, _: int) -> None:
        self.preview_canvas.set_zoom(int(self.zoom_combo.currentData()))

    def _on_color_selected(self, idx: int) -> None:
        self._active_color_idx = idx
        sp = self._current_sprite
        pal_idx = self._current_pal_idx()
        if sp is not None and sp.palettes and 0 <= pal_idx < len(sp.palettes) and idx < len(sp.palettes[pal_idx]):
            argb = sp.palettes[pal_idx][idx]
            self.lbl_color.setText(f"Color #{idx}: #{argb:08X}")
        else:
            self.lbl_color.setText("Color: -")

    def _on_edit_palette_color(self, idx: int) -> None:
        sp = self._current_sprite
        target = self._current_target
        pal_idx = self._current_pal_idx()
        if sp is None or target is None or not sp.palettes or not (sp.bs_flags & 0x1000000):
            return
        argb = sp.palettes[pal_idx][idx]
        initial = QtGui.QColor((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF)
        chosen = QtWidgets.QColorDialog.getColor(
            initial, self, f"Edit {target[0]}[{target[1]}] Palette {pal_idx} Color #{idx}",
            QtWidgets.QColorDialog.ShowAlphaChannel,
        )
        if not chosen.isValid():
            return
        new_argb = (chosen.alpha() << 24) | (chosen.red() << 16) | (chosen.green() << 8) | chosen.blue()
        sp.set_palette_color(pal_idx, idx, new_argb)
        self._refresh_view()
        self.sprite_modified.emit(target[0], target[1], sp.to_bytes())
        self.status_message.emit(f"Updated {target[0]}[{target[1]}] pal {pal_idx} color #{idx}.")

    def _on_jump_to_sprite(self) -> None:
        if self._current_target is None:
            return
        arch, ent, mode, item_idx = self._current_target
        self.open_sprite_requested.emit(arch, ent, mode, item_idx)

    def action_export_png(self) -> None:
        img = self._render_block_image(self._selected_block_id, self._current_pal_idx())
        if img.isNull():
            return
        default_name = f"bbd1_block_{self._selected_block_id:02d}.png"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Block PNG", default_name, "PNG Images (*.png)")
        if not out_path:
            return
        img.save(out_path, "PNG")
        self.status_message.emit(f"Exported block #{self._selected_block_id:02d} to '{out_path}'.")
