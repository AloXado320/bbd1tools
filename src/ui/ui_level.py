from __future__ import annotations

import json

from Qt import QtCore, QtGui, QtWidgets

from src.bbd1_codec import (
    BG_DRAW_X,
    BG_DRAW_Y,
    BOARD_ORIGIN_X,
    BOARD_ORIGIN_Y,
    BONUS_CATEGORIES,
    BONUS_LABELS,
    BRICK_H,
    BRICK_LABELS,
    BRICK_W,
    BBD1Level,
    decode_switch_action,
    describe_bonus_id,
    describe_level_index,
    list_level_bonuses,
    location_for_level,
    switch_palette_entries,
)
from src.bbd1_legacy_codec import (
    BBD1LegacyLevel,
    LEGACY_BONUS_LABELS,
    LEGACY_BRICK_LABELS,
    decode_legacy_switch_action,
    describe_legacy_bonus_id,
    legacy_brick_frame_index,
    legacy_switch_palette_entries,
    list_legacy_level_bonuses,
)
from src.sprite_loader import BBD1Sprite


def _event_pos(event) -> QtCore.QPoint:
    return event.position().toPoint() if hasattr(event, "position") else event.pos()


BRICK_FALLBACK_COLORS: dict[int, str] = {
    1: "#E94E77",
    2: "#95A5A6",
    3: "#FF6B35",
    4: "#525B66",
    5: "#2EC4B6",
    6: "#BDC3C7",
    7: "#F4D35E",
    8: "#4EA8DE",
    9: "#B5179E",
    11: "#4895EF",
    12: "#4895EF",
    13: "#4895EF",
    14: "#4895EF",
    15: "#7209B7",
    16: "#3A86FF",
    17: "#80ED99",
    18: "#C7F9CC",
    22: "#E63946",
    23: "#FFB703",
    24: "#F8F9FA",
    27: "#00BBF9",
    28: "#9B5DE5",
}


class BonusEditorDialog(QtWidgets.QDialog):
    """Add/Edit dialog for a BBD1 bonus/trigger cell (col, row, bonus_id)."""

    def __init__(
        self,
        width: int,
        height: int,
        col: int = 0,
        row: int = 0,
        bonus_id: int = 1,
        is_new: bool = True,
        is_legacy: bool = False,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._is_legacy = is_legacy
        self.setWindowTitle("Add Bonus / Trigger" if is_new else "Edit Bonus / Trigger")
        self.setModal(True)
        self.setMinimumWidth(300)

        lay = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        form.setSpacing(6)

        self.col_spin = QtWidgets.QSpinBox()
        self.col_spin.setRange(0, max(0, width - 1))
        self.col_spin.setValue(max(0, min(col, max(0, width - 1))))
        form.addRow("Column (X):", self.col_spin)

        self.row_spin = QtWidgets.QSpinBox()
        self.row_spin.setRange(0, max(0, height - 1))
        self.row_spin.setValue(max(0, min(row, max(0, height - 1))))
        form.addRow("Row (Y):", self.row_spin)

        labels = LEGACY_BONUS_LABELS if is_legacy else BONUS_LABELS
        self.preset_combo = QtWidgets.QComboBox()
        for bid, label in labels.items():
            if bid > 0:
                self.preset_combo.addItem(f"{bid:02d} - {label}", bid)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        form.addRow("Preset:", self.preset_combo)

        self.id_spin = QtWidgets.QSpinBox()
        self.id_spin.setRange(1, 255)
        self.id_spin.setValue(max(1, min(255, bonus_id)))
        self.id_spin.valueChanged.connect(self._on_id_changed)
        form.addRow("Bonus ID:", self.id_spin)

        lay.addLayout(form)

        desc_fn = describe_legacy_bonus_id if is_legacy else describe_bonus_id
        self.lbl_desc = QtWidgets.QLabel(desc_fn(self.id_spin.value()))
        self.lbl_desc.setWordWrap(True)
        lay.addWidget(self.lbl_desc)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self._sync_preset(self.id_spin.value())

    def _sync_preset(self, val: int) -> None:
        self.preset_combo.blockSignals(True)
        idx = self.preset_combo.findData(val)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

    def _on_preset_changed(self, idx: int) -> None:
        if idx >= 0:
            self.id_spin.setValue(int(self.preset_combo.itemData(idx)))

    def _on_id_changed(self, val: int) -> None:
        self._sync_preset(val)
        desc_fn = describe_legacy_bonus_id if self._is_legacy else describe_bonus_id
        self.lbl_desc.setText(desc_fn(val))

    def get_values(self) -> tuple[int, int, int]:
        return (self.col_spin.value(), self.row_spin.value(), self.id_spin.value())


class BBD1LevelCanvas(QtWidgets.QWidget):
    """Interactive grid canvas for editing Block Breaker Deluxe 1 levels."""

    cell_selected = QtCore.Signal(int, int)
    cell_painted = QtCore.Signal(int, int, int)        # col, row, new_brick_id
    cell_bonus_painted = QtCore.Signal(int, int, int)  # col, row, new_bonus_id
    brush_picked = QtCore.Signal(int)                  # middle-click eyedropper
    stroke_started = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.level: BBD1Level | None = None
        self.is_legacy: bool = False
        self.brick_sprite: BBD1Sprite | None = None
        self.bonus_sprite: BBD1Sprite | None = None
        self.dice_sprite: BBD1Sprite | None = None
        self.suit_sprite: BBD1Sprite | None = None
        self.bg_image: QtGui.QImage = QtGui.QImage()

        self.brick_w: int = BRICK_W
        self.brick_h: int = BRICK_H
        self.scale_factor: int = 2
        self.show_bg: bool = True
        self.show_guides: bool = True
        self.show_ids: bool = False
        self.show_bonuses: bool = True

        self.selected_cell: tuple[int, int] | None = None
        self.hover_cell: tuple[int, int] | None = None
        self.edit_layer: str = "bricks"  # "bricks", "switch1", "switch2", "switch3"
        self.active_brush: int = 1
        self.active_bonus_brush: int = 19

        self._painting_button: int = 0
        self._last_painted: tuple[int, int] | None = None

        self.setMouseTracking(True)
        self._update_size()

    def set_level(self, level: BBD1Level | None) -> None:
        self.level = level
        self.selected_cell = None
        self.hover_cell = None
        self._update_size()
        self.update()

    def set_scale(self, factor: int) -> None:
        self.scale_factor = max(1, min(6, factor))
        self._update_size()
        self.update()

    def _board_px(self) -> tuple[int, int]:
        if self.level is None:
            return (11 * self.brick_w, 13 * self.brick_h)
        return (self.level.width * self.brick_w, self.level.height * self.brick_h)

    def _update_size(self) -> None:
        bw, bh = self._board_px()
        w = bw * self.scale_factor + 2
        h = bh * self.scale_factor + 2
        self.setMinimumSize(w, h)
        self.resize(w, h)

    def _pos_to_cell(self, pt: QtCore.QPoint) -> tuple[int, int] | None:
        if self.level is None:
            return None
        col = (pt.x() - 1) // (self.brick_w * self.scale_factor)
        row = (pt.y() - 1) // (self.brick_h * self.scale_factor)
        if 0 <= col < self.level.width and 0 <= row < self.level.height:
            return (col, row)
        return None

    def _switch_idx(self) -> int:
        if self.edit_layer.startswith("switch"):
            return int(self.edit_layer[-1]) - 1
        return -1

    def leaveEvent(self, event) -> None:
        self.hover_cell = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        cell = self._pos_to_cell(_event_pos(event))
        if cell is None or self.level is None:
            return
        col, row = cell
        self.selected_cell = cell
        self.hover_cell = cell
        self.cell_selected.emit(col, row)

        btn = event.button()
        if btn == QtCore.Qt.MiddleButton:
            # Eyedropper: pick brick or switch action under cursor
            sw_idx = self._switch_idx()
            if sw_idx >= 0:
                p_id = self.level.bonuses[row][col]
                dec = decode_legacy_switch_action if self.is_legacy else decode_switch_action
                picked = p_id if dec(p_id, sw_idx) is not None else 0
            else:
                picked = self.level.bricks[row][col]
            self.brush_picked.emit(picked)
            self.update()
            return

        if btn == QtCore.Qt.LeftButton:
            self._painting_button = 1
            self._last_painted = None
            self.stroke_started.emit()
            erase = bool(event.modifiers() & QtCore.Qt.ShiftModifier)
            self._emit_paint(col, row, erase)
        elif btn == QtCore.Qt.RightButton:
            self._painting_button = 2
            self._last_painted = None
            self.stroke_started.emit()
            self._emit_paint(col, row, True)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        cell = self._pos_to_cell(_event_pos(event))
        if cell != self.hover_cell:
            self.hover_cell = cell
            self.update()

        if self._painting_button in (1, 2) and self.level is not None and cell is not None:
            if cell != self._last_painted:
                col, row = cell
                self.selected_cell = cell
                self.cell_selected.emit(col, row)
                erase = (self._painting_button == 2) or bool(event.modifiers() & QtCore.Qt.ShiftModifier)
                self._emit_paint(col, row, erase)
                self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._painting_button = 0
        self._last_painted = None

    def _emit_paint(self, col: int, row: int, erase: bool) -> None:
        self._last_painted = (col, row)
        if self.edit_layer.startswith("switch"):
            val = 0 if erase else self.active_bonus_brush
            self.cell_bonus_painted.emit(col, row, val)
        else:
            val = 0 if erase else self.active_brush
            self.cell_painted.emit(col, row, val)

    def render_bonus_icon(self, bonus_id: int) -> QtGui.QImage:
        """Return the /si[12] BSprite frame for power-up IDs 1..15 if available."""
        if self.bonus_sprite is None or bonus_id <= 0 or bonus_id > 15:
            return QtGui.QImage()
        if bonus_id < self.bonus_sprite.num_frames:
            img, _, _ = self.bonus_sprite.render_frame(bonus_id, 0)
            return img
        return QtGui.QImage()

    def _draw_brick_1x(self, painter: QtGui.QPainter, brick_id: int, x: int, y: int) -> None:
        if brick_id <= 0:
            return

        if hasattr(self.brick_sprite, "render_brick"):
            img = self.brick_sprite.render_brick(brick_id)
            if not img.isNull():
                painter.drawImage(x, y, img)
                return

        if self.is_legacy:
            f_idx = legacy_brick_frame_index(brick_id)
            if self.brick_sprite is not None and 0 <= f_idx < self.brick_sprite.num_frames:
                img, ox, oy = self.brick_sprite.render_frame(f_idx, 0)
                if not img.isNull():
                    painter.drawImage(x + ox, y + oy, img)
                    return
            col = QtGui.QColor(BRICK_FALLBACK_COLORS.get(brick_id, "#8D99AE"))
            painter.fillRect(x, y, self.brick_w, self.brick_h, col)
            return

        if brick_id == 24 and self.dice_sprite is not None:
            self.dice_sprite.paint_frame_at(painter, 0, x, y)
            self.dice_sprite.paint_frame_at(painter, 5, x + (self.brick_w // 2), y)
            return

        if brick_id == 22 and self.suit_sprite is not None:
            self.suit_sprite.paint_frame_at(painter, 0, x, y)
            return

        frame_idx = (5 - 1) if brick_id in (27, 28) else (brick_id - 1)
        if self.brick_sprite is not None and 0 <= frame_idx < self.brick_sprite.num_frames:
            img, ox, oy = self.brick_sprite.render_frame(frame_idx, 0)
            if not img.isNull():
                painter.drawImage(x + ox, y + oy, img)
                return

        col = QtGui.QColor(BRICK_FALLBACK_COLORS.get(brick_id, "#8D99AE"))
        painter.fillRect(x, y, self.brick_w, self.brick_h, col)
        painter.setPen(col.darker(150))
        painter.drawRect(x, y, self.brick_w - 1, self.brick_h - 1)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#181B22"))

        if self.level is None:
            painter.setPen(QtGui.QColor("#9AA4B2"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Open a BBD1 JAR to view levels")
            return

        bw, bh = self._board_px()
        s = self.scale_factor
        switch_idx = self._switch_idx()

        # Render board at native 1x resolution then blit crisp nearest-neighbor
        board = QtGui.QImage(bw, bh, QtGui.QImage.Format_ARGB32)
        board.fill(QtGui.QColor("#1E222B"))
        bp = QtGui.QPainter(board)

        if self.show_bg and not self.bg_image.isNull():
            if self.is_legacy:
                crop_x = getattr(self.level, "offset_x", 0) * self.brick_w
                crop_y = getattr(self.level, "offset_y", 0) * self.brick_h
            else:
                crop_x = BOARD_ORIGIN_X - BG_DRAW_X
                crop_y = BOARD_ORIGIN_Y - BG_DRAW_Y
            bp.drawImage(-crop_x, -crop_y, self.bg_image)

        for r in range(self.level.height):
            y = r * self.brick_h
            for c in range(self.level.width):
                b_id = self.level.bricks[r][c]
                if b_id > 0:
                    self._draw_brick_1x(bp, b_id, c * self.brick_w, y)

        if switch_idx >= 0:
            bp.fillRect(0, 0, bw, bh, QtGui.QColor(0, 0, 0, 110))
            sw_colors = ("#F4D35E", "#4EA8DE", "#E07BE0")
            border_col = QtGui.QColor(sw_colors[switch_idx])
            dec = decode_legacy_switch_action if self.is_legacy else decode_switch_action
            for r in range(self.level.height):
                y = r * self.brick_h
                for c in range(self.level.width):
                    act = dec(self.level.bonuses[r][c], switch_idx)
                    if act is None:
                        continue
                    target_brick, _ = act
                    x = c * self.brick_w
                    if target_brick > 0:
                        self._draw_brick_1x(bp, target_brick, x, y)
                        bp.setPen(border_col)
                        bp.drawRect(x, y, self.brick_w - 1, self.brick_h - 1)
                    else:
                        bp.fillRect(x, y, self.brick_w, self.brick_h, QtGui.QColor(220, 40, 40, 130))
                        bp.setPen(QtGui.QColor("#FF4D6D"))
                        bp.drawLine(x + 2, y + 2, x + self.brick_w - 3, y + self.brick_h - 3)
                        bp.drawLine(x + self.brick_w - 3, y + 2, x + 2, y + self.brick_h - 3)
        bp.end()

        painter.drawImage(QtCore.QRect(1, 1, bw * s, bh * s), board)

        # Grid guides
        if self.show_guides:
            painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 38), 1))
            for c in range(self.level.width + 1):
                gx = 1 + c * self.brick_w * s
                painter.drawLine(gx, 1, gx, 1 + bh * s)
            for r in range(self.level.height + 1):
                gy = 1 + r * self.brick_h * s
                painter.drawLine(1, gy, 1 + bw * s, gy)

        # Bonus outlines & optional sprite icons / cell IDs
        font = painter.font()
        font.setPointSize(max(6, min(9, 4 + s)))
        painter.setFont(font)

        for r in range(self.level.height):
            for c in range(self.level.width):
                b_id = self.level.bricks[r][c]
                p_id = self.level.bonuses[r][c]
                rx = 1 + c * self.brick_w * s
                ry = 1 + r * self.brick_h * s
                rw = self.brick_w * s
                rh = self.brick_h * s

                if switch_idx < 0 and self.show_bonuses and p_id > 0:
                    gift_id = 29 if self.is_legacy else 16
                    max_pw = 20 if self.is_legacy else 15
                    out_col = QtGui.QColor("#FF5CA8") if p_id == gift_id else (
                        QtGui.QColor("#FFD166") if p_id <= max_pw else QtGui.QColor("#06D6A0")
                    )
                    painter.setBrush(QtCore.Qt.NoBrush)
                    painter.setPen(QtGui.QPen(out_col, 1))
                    painter.drawRect(rx + 1, ry + 1, max(1, rw - 2), max(1, rh - 2))

                if self.show_ids and (b_id > 0 or p_id > 0):
                    label = f"{b_id}" if p_id == 0 else f"{b_id}/{p_id}"
                    painter.setPen(QtGui.QColor("#000000"))
                    painter.drawText(rx + 2, ry + 2, rw, rh, QtCore.Qt.AlignCenter, label)
                    painter.setPen(QtGui.QColor("#FFFFFF"))
                    painter.drawText(rx + 1, ry + 1, rw, rh, QtCore.Qt.AlignCenter, label)

        # Mouse hover preview
        if self.hover_cell is not None:
            hc, hr = self.hover_cell
            rx = 1 + hc * self.brick_w * s
            ry = 1 + hr * self.brick_h * s
            rw = self.brick_w * s
            rh = self.brick_h * s

            painter.save()
            painter.setOpacity(0.55)
            prev_tile = QtGui.QImage(self.brick_w, self.brick_h, QtGui.QImage.Format_ARGB32)
            prev_tile.fill(0)
            ptp = QtGui.QPainter(prev_tile)
            if switch_idx >= 0:
                dec = decode_legacy_switch_action if self.is_legacy else decode_switch_action
                act = dec(self.active_bonus_brush, switch_idx)
                if act is not None and act[0] > 0:
                    self._draw_brick_1x(ptp, act[0], 0, 0)
                elif act is not None and act[0] == 0:
                    ptp.fillRect(0, 0, self.brick_w, self.brick_h, QtGui.QColor(220, 40, 40, 180))
            elif self.active_brush > 0:
                self._draw_brick_1x(ptp, self.active_brush, 0, 0)
            ptp.end()
            painter.drawImage(QtCore.QRect(rx, ry, rw, rh), prev_tile)
            painter.restore()

            painter.setBrush(QtCore.Qt.NoBrush)
            painter.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), 1, QtCore.Qt.DashLine))
            painter.drawRect(rx, ry, rw, rh)

        # Selected cell highlight
        if self.selected_cell is not None:
            sc, sr = self.selected_cell
            rx = 1 + sc * self.brick_w * s
            ry = 1 + sr * self.brick_h * s
            painter.setBrush(QtCore.Qt.NoBrush)
            sel_col = "#00F5D4" if switch_idx < 0 else "#FFD166"
            painter.setPen(QtGui.QPen(QtGui.QColor(sel_col), 2))
            painter.drawRect(rx, ry, self.brick_w * s, self.brick_h * s)


class LevelEditorTab(QtWidgets.QWidget):
    """Block Breaker Deluxe 1 Level Editor matching bbd2tools layout."""

    modified = QtCore.Signal()
    status_message = QtCore.Signal(str)
    undo_state_changed = QtCore.Signal(bool, bool)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._l_entries: list[bytes] = []
        self._is_legacy: bool = False
        self._levels: dict[int, BBD1Level] = {}
        self._bg_images: dict[int, QtGui.QImage] = {}
        self._current_idx: int = -1

        self._undo_stack: list[BBD1Level] = []
        self._redo_stack: list[BBD1Level] = []
        self._updating_inspector: bool = False
        self._updating_dims: bool = False

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # Row 1: Level, Scale, Import/Export JSON
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(4)
        row1.addWidget(QtWidgets.QLabel("Level:"))
        self.level_combo = QtWidgets.QComboBox()
        self.level_combo.setMinimumWidth(190)
        self.level_combo.currentIndexChanged.connect(self._on_level_changed)
        row1.addWidget(self.level_combo)

        row1.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for factor in (1, 2, 3, 4, 5, 6):
            self.scale_combo.addItem(f"{factor}x", factor)
        self.scale_combo.setCurrentIndex(1)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        row1.addWidget(self.scale_combo)

        # Legacy grid size & offset controls (hidden in modern BBD1 mode)
        self.legacy_dims_widget = QtWidgets.QWidget()
        dims_lay = QtWidgets.QHBoxLayout(self.legacy_dims_widget)
        dims_lay.setContentsMargins(6, 0, 0, 0)
        dims_lay.setSpacing(4)

        dims_lay.addWidget(QtWidgets.QLabel("W:"))
        self.spin_w = QtWidgets.QSpinBox()
        self.spin_w.setRange(1, 20)
        self.spin_w.valueChanged.connect(self._on_legacy_dims_changed)
        dims_lay.addWidget(self.spin_w)

        dims_lay.addWidget(QtWidgets.QLabel("H:"))
        self.spin_h = QtWidgets.QSpinBox()
        self.spin_h.setRange(1, 24)
        self.spin_h.valueChanged.connect(self._on_legacy_dims_changed)
        dims_lay.addWidget(self.spin_h)

        dims_lay.addWidget(QtWidgets.QLabel("Off X:"))
        self.spin_ox = QtWidgets.QSpinBox()
        self.spin_ox.setRange(0, 15)
        self.spin_ox.valueChanged.connect(self._on_legacy_dims_changed)
        dims_lay.addWidget(self.spin_ox)

        dims_lay.addWidget(QtWidgets.QLabel("Off Y:"))
        self.spin_oy = QtWidgets.QSpinBox()
        self.spin_oy.setRange(0, 20)
        self.spin_oy.valueChanged.connect(self._on_legacy_dims_changed)
        dims_lay.addWidget(self.spin_oy)

        self.legacy_dims_widget.setVisible(False)
        row1.addWidget(self.legacy_dims_widget)

        row1.addStretch(1)
        self.btn_import = QtWidgets.QPushButton("Import JSON...")
        self.btn_import.clicked.connect(self.action_import_json)
        self.btn_export = QtWidgets.QPushButton("Export JSON...")
        self.btn_export.clicked.connect(self.action_export_json)
        row1.addWidget(self.btn_import)
        row1.addWidget(self.btn_export)
        layout.addLayout(row1)

        # Row 2: Layer (Bricks / Switch 1..3), BG, display toggles, Undo/Redo
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(QtWidgets.QLabel("Layer:"))
        self.layer_combo = QtWidgets.QComboBox()
        self.layer_combo.addItem("Bricks", "bricks")
        self.layer_combo.addItem("Switch 1", "switch1")
        self.layer_combo.addItem("Switch 2", "switch2")
        self.layer_combo.addItem("Switch 3", "switch3")
        self.layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        row2.addWidget(self.layer_combo)

        row2.addWidget(QtWidgets.QLabel("BG:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.addItem("Auto (Location)", -1)
        for loc in range(6):
            self.palette_combo.addItem(f"bg0{loc + 1} (Loc {loc + 1})", loc)
        self.palette_combo.currentIndexChanged.connect(self._apply_bg_selection)
        row2.addWidget(self.palette_combo)

        self.chk_bg = QtWidgets.QCheckBox("BG")
        self.chk_bg.setChecked(True)
        self.chk_bg.toggled.connect(self._on_toggle_view)
        row2.addWidget(self.chk_bg)

        self.chk_guides = QtWidgets.QCheckBox("Guides")
        self.chk_guides.setChecked(True)
        self.chk_guides.toggled.connect(self._on_toggle_view)
        row2.addWidget(self.chk_guides)

        self.chk_ids = QtWidgets.QCheckBox("IDs")
        self.chk_ids.toggled.connect(self._on_toggle_view)
        row2.addWidget(self.chk_ids)

        self.chk_bonuses = QtWidgets.QCheckBox("Bonuses")
        self.chk_bonuses.setChecked(True)
        self.chk_bonuses.toggled.connect(self._on_toggle_view)
        row2.addWidget(self.chk_bonuses)

        row2.addStretch(1)
        self.btn_undo = QtWidgets.QPushButton("Undo")
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self.action_undo)
        self.btn_redo = QtWidgets.QPushButton("Redo")
        self.btn_redo.setEnabled(False)
        self.btn_redo.clicked.connect(self.action_redo)
        row2.addWidget(self.btn_undo)
        row2.addWidget(self.btn_redo)
        layout.addLayout(row2)

        # 3-pane splitter (205 / 370 / 205)
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.pal_box = QtWidgets.QGroupBox("Brick Palette")
        pal_layout = QtWidgets.QVBoxLayout(self.pal_box)
        pal_layout.setContentsMargins(4, 6, 4, 4)
        self.brick_list = QtWidgets.QListWidget()
        self.brick_list.setIconSize(QtCore.QSize(38, 20))
        self.brick_list.currentItemChanged.connect(self._on_brush_changed)
        pal_layout.addWidget(self.brick_list, 1)
        splitter.addWidget(self.pal_box)

        self.canvas_scroll = QtWidgets.QScrollArea()
        self.canvas_scroll.setWidgetResizable(False)
        self.canvas_scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.canvas_scroll.setMinimumWidth(250)
        self.canvas = BBD1LevelCanvas()
        self.canvas.cell_selected.connect(self._on_cell_selected)
        self.canvas.stroke_started.connect(self._push_undo_snapshot)
        self.canvas.cell_painted.connect(self._on_cell_painted)
        self.canvas.cell_bonus_painted.connect(self._on_cell_bonus_painted)
        self.canvas.brush_picked.connect(self._on_brush_picked)
        self.canvas_scroll.setWidget(self.canvas)
        splitter.addWidget(self.canvas_scroll)

        insp_box = QtWidgets.QGroupBox("Cell / Bonuses")
        insp_layout = QtWidgets.QVBoxLayout(insp_box)
        insp_layout.setContentsMargins(6, 6, 6, 6)
        insp_layout.setSpacing(6)

        self.lbl_cell = QtWidgets.QLabel("Cell: None")
        insp_layout.addWidget(self.lbl_cell)

        form = QtWidgets.QFormLayout()
        form.setSpacing(4)

        self.cell_brick_spin = QtWidgets.QSpinBox()
        self.cell_brick_spin.setRange(0, 32)
        self.cell_brick_spin.valueChanged.connect(self._on_inspector_brick_changed)
        form.addRow("Brick ID:", self.cell_brick_spin)

        self.cell_bonus_combo = QtWidgets.QComboBox()
        for bid, blabel in BONUS_LABELS.items():
            self.cell_bonus_combo.addItem(f"{bid:02d} - {blabel}", bid)
        self.cell_bonus_combo.currentIndexChanged.connect(self._on_inspector_bonus_combo)
        form.addRow("Preset:", self.cell_bonus_combo)

        self.cell_bonus_spin = QtWidgets.QSpinBox()
        self.cell_bonus_spin.setRange(0, 255)
        self.cell_bonus_spin.valueChanged.connect(self._on_inspector_bonus_spin)
        form.addRow("Bonus ID:", self.cell_bonus_spin)

        insp_layout.addLayout(form)

        self.lbl_bonus_desc = QtWidgets.QLabel("")
        self.lbl_bonus_desc.setWordWrap(True)
        insp_layout.addWidget(self.lbl_bonus_desc)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.HLine)
        insp_layout.addWidget(sep)

        self.lbl_dims = QtWidgets.QLabel("Grid: -")
        insp_layout.addWidget(self.lbl_dims)

        hdr_row = QtWidgets.QHBoxLayout()
        hdr_row.setSpacing(4)
        self.lbl_bonus_list = QtWidgets.QLabel("Bonuses (0):")
        hdr_row.addWidget(self.lbl_bonus_list)
        self.bonus_filter_combo = QtWidgets.QComboBox()
        self.bonus_filter_combo.addItems(BONUS_CATEGORIES)
        self.bonus_filter_combo.currentTextChanged.connect(self._refresh_bonus_list)
        hdr_row.addWidget(self.bonus_filter_combo, 1)
        insp_layout.addLayout(hdr_row)

        self.bonus_list = QtWidgets.QListWidget()
        self.bonus_list.currentItemChanged.connect(self._on_bonus_list_selected)
        self.bonus_list.itemDoubleClicked.connect(lambda _item: self._on_edit_bonus())
        insp_layout.addWidget(self.bonus_list, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(4)
        btn_add = QtWidgets.QPushButton("Add...")
        btn_add.clicked.connect(self._on_add_bonus)
        btn_edit = QtWidgets.QPushButton("Edit...")
        btn_edit.clicked.connect(self._on_edit_bonus)
        btn_del = QtWidgets.QPushButton("Delete")
        btn_del.clicked.connect(self._on_delete_bonus)
        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_edit)
        btn_row.addWidget(btn_del)
        insp_layout.addLayout(btn_row)

        splitter.addWidget(insp_box)
        splitter.setSizes([205, 370, 225])
        layout.addWidget(splitter, 1)

        self._populate_palette()

    def load_data(
        self,
        l_entries: list[bytes],
        brick_sprite: BBD1Sprite | None,
        bonus_sprite: BBD1Sprite | None,
        dice_sprite: BBD1Sprite | None,
        suit_sprite: BBD1Sprite | None,
        bg_images: dict[int, QtGui.QImage],
        is_legacy: bool = False,
        brick_size: tuple[int, int] = (BRICK_W, BRICK_H),
    ) -> None:
        self._l_entries = l_entries
        self._is_legacy = is_legacy
        self._levels.clear()
        self._bg_images = bg_images
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._sync_undo_buttons()
        self.legacy_dims_widget.setVisible(is_legacy)

        self.canvas.is_legacy = is_legacy
        self.canvas.brick_w, self.canvas.brick_h = brick_size
        self.canvas.brick_sprite = brick_sprite
        self.canvas.bonus_sprite = bonus_sprite
        self.canvas.dice_sprite = dice_sprite
        self.canvas.suit_sprite = suit_sprite

        self.cell_bonus_combo.blockSignals(True)
        self.cell_bonus_combo.clear()
        for bid, blabel in (LEGACY_BONUS_LABELS if is_legacy else BONUS_LABELS).items():
            self.cell_bonus_combo.addItem(f"{bid:02d} - {blabel}", bid)
        self.cell_bonus_combo.blockSignals(False)

        self._populate_palette()

        self.level_combo.blockSignals(True)
        self.level_combo.clear()
        min_len = 5 if is_legacy else 2
        for idx, blob in enumerate(l_entries):
            if len(blob) >= min_len:
                self.level_combo.addItem(describe_level_index(idx), idx)
        self.level_combo.blockSignals(False)

        if self.level_combo.count() > 0:
            self.level_combo.setCurrentIndex(0)
            self._on_level_changed(0)
        else:
            self._current_idx = -1
            self.canvas.set_level(None)

    def _on_layer_changed(self, _: int) -> None:
        self.canvas.edit_layer = str(self.layer_combo.currentData())
        self._populate_palette()
        self.canvas.update()

    def _populate_palette(self) -> None:
        self.brick_list.blockSignals(True)
        self.brick_list.clear()
        layer = self.canvas.edit_layer

        if layer.startswith("switch"):
            sw_idx = int(layer[-1]) - 1
            self.pal_box.setTitle(f"Switch #{sw_idx + 1} Actions")
            entries = (legacy_switch_palette_entries if self._is_legacy else switch_palette_entries)(sw_idx)
            prev_id = self.canvas.active_bonus_brush
            matched = False
            for bid, label, prev_brick, prev_bonus in entries:
                item = QtWidgets.QListWidgetItem(f"{bid:02d} - {label}")
                item.setData(QtCore.Qt.UserRole, bid)
                item.setIcon(self._make_switch_icon(prev_brick, prev_bonus))
                self.brick_list.addItem(item)
                if bid == prev_id:
                    self.brick_list.setCurrentItem(item)
                    matched = True
            if not matched and self.brick_list.count() > 1:
                self.brick_list.setCurrentRow(1)
                self.canvas.active_bonus_brush = int(self.brick_list.currentItem().data(QtCore.Qt.UserRole))
        else:
            self.pal_box.setTitle("Brick Palette")
            prev_id = self.canvas.active_brush
            catalog = LEGACY_BRICK_LABELS if self._is_legacy else BRICK_LABELS
            for bid, label in catalog.items():
                item = QtWidgets.QListWidgetItem(f"{bid:02d} - {label}")
                item.setData(QtCore.Qt.UserRole, bid)
                item.setIcon(self._make_brick_icon(bid))
                self.brick_list.addItem(item)
                if bid == prev_id:
                    self.brick_list.setCurrentItem(item)
            if self.brick_list.currentRow() < 0 and self.brick_list.count() > 1:
                self.brick_list.setCurrentRow(1)
                self.canvas.active_brush = int(self.brick_list.currentItem().data(QtCore.Qt.UserRole))

        self.brick_list.blockSignals(False)

    def _make_switch_icon(self, target_brick: int, drop_bonus: int) -> QtGui.QIcon:
        pm = QtGui.QPixmap(38, 20)
        pm.fill(QtGui.QColor("#20242E"))
        p = QtGui.QPainter(pm)
        if target_brick < 0:
            p.setPen(QtGui.QColor("#667085"))
            p.drawRect(1, 1, 35, 17)
            p.drawLine(1, 1, 36, 18)
        elif target_brick == 0:
            p.fillRect(1, 1, 36, 18, QtGui.QColor(220, 40, 40, 120))
            p.setPen(QtGui.QPen(QtGui.QColor("#FF4D6D"), 2))
            p.drawLine(6, 4, 31, 15)
            p.drawLine(31, 4, 6, 15)
        else:
            tile = QtGui.QImage(self.canvas.brick_w, self.canvas.brick_h, QtGui.QImage.Format_ARGB32)
            tile.fill(0)
            tp = QtGui.QPainter(tile)
            self.canvas._draw_brick_1x(tp, target_brick, 0, 0)
            tp.end()
            p.drawImage(QtCore.QRect(0, 0, 38, 20), tile)
            if drop_bonus > 0:
                img = self.canvas.render_bonus_icon(drop_bonus)
                if not img.isNull():
                    ratio = min(20 / max(1, img.width()), 16 / max(1, img.height()))
                    dw, dh = max(1, int(img.width() * ratio)), max(1, int(img.height() * ratio))
                    p.drawImage(QtCore.QRect((38 - dw) // 2, (20 - dh) // 2, dw, dh), img)
        p.end()
        return QtGui.QIcon(pm)

    def _make_brick_icon(self, brick_id: int) -> QtGui.QIcon:
        pm = QtGui.QPixmap(38, 20)
        pm.fill(QtGui.QColor("#20242E"))
        p = QtGui.QPainter(pm)
        if brick_id == 0:
            p.setPen(QtGui.QColor("#667085"))
            p.drawRect(1, 1, 35, 17)
            p.drawLine(1, 1, 36, 18)
        else:
            tile = QtGui.QImage(self.canvas.brick_w, self.canvas.brick_h, QtGui.QImage.Format_ARGB32)
            tile.fill(0)
            tp = QtGui.QPainter(tile)
            self.canvas._draw_brick_1x(tp, brick_id, 0, 0)
            tp.end()
            p.drawImage(QtCore.QRect(0, 0, 38, 20), tile)
        p.end()
        return QtGui.QIcon(pm)

    def _get_level(self, idx: int) -> BBD1Level | None:
        if not (0 <= idx < len(self._l_entries)):
            return None
        if idx not in self._levels:
            cls = BBD1LegacyLevel if self._is_legacy else BBD1Level
            self._levels[idx] = cls.from_bytes(self._l_entries[idx])
        return self._levels[idx]

    def _commit_current_level(self) -> None:
        if self._current_idx < 0 or self._current_idx not in self._levels:
            return
        self._l_entries[self._current_idx] = self._levels[self._current_idx].to_bytes()
        self.modified.emit()

    def _on_level_changed(self, combo_idx: int) -> None:
        if combo_idx < 0:
            self._current_idx = -1
            self.canvas.set_level(None)
            return
        lvl_idx = int(self.level_combo.itemData(combo_idx))
        try:
            lvl = self._get_level(lvl_idx)
        except Exception as exc:
            self.status_message.emit(f"Failed to decode /l[{lvl_idx}]: {exc}")
            self.canvas.set_level(None)
            return

        self._current_idx = lvl_idx
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._sync_undo_buttons()
        self.canvas.set_level(lvl)
        self._apply_bg_selection()
        self._sync_legacy_dims()
        self._refresh_inspector()
        self._refresh_bonus_list()

    def _apply_bg_selection(self, *_) -> None:
        choice = int(self.palette_combo.currentData()) if self.palette_combo.currentIndex() >= 0 else -1
        loc = location_for_level(self._current_idx) if choice < 0 else choice
        self.canvas.bg_image = self._bg_images.get(loc, QtGui.QImage())
        self.canvas.update()

    def _sync_legacy_dims(self) -> None:
        lvl = self.canvas.level
        self._updating_dims = True
        if lvl is None:
            self.lbl_dims.setText("Grid: -")
            self.legacy_dims_widget.setEnabled(False)
            self._updating_dims = False
            return
        size_b = len(self._l_entries[self._current_idx]) if 0 <= self._current_idx < len(self._l_entries) else 0
        if self._is_legacy:
            ox = getattr(lvl, "offset_x", 0)
            oy = getattr(lvl, "offset_y", 0)
            self.legacy_dims_widget.setEnabled(True)
            self.spin_w.setValue(lvl.width)
            self.spin_h.setValue(lvl.height)
            self.spin_ox.setValue(ox)
            self.spin_oy.setValue(oy)
            self.lbl_dims.setText(f"Grid: {lvl.width} x {lvl.height} | Off: ({ox}, {oy}) ({size_b} B)")
        else:
            self.lbl_dims.setText(f"Grid: {lvl.width} x {lvl.height} ({size_b} B)")
        self._updating_dims = False

    def _on_legacy_dims_changed(self, *_) -> None:
        if self._updating_dims or not self._is_legacy or self.canvas.level is None:
            return
        lvl = self.canvas.level
        nw, nh = self.spin_w.value(), self.spin_h.value()
        nox, noy = self.spin_ox.value(), self.spin_oy.value()
        if (nw, nh, nox, noy) == (lvl.width, lvl.height, lvl.offset_x, lvl.offset_y):
            return
        self._push_undo_snapshot()
        if (nw, nh) != (lvl.width, lvl.height):
            lvl.resize(nw, nh)
            if self.canvas.selected_cell is not None:
                sc, sr = self.canvas.selected_cell
                if sc >= nw or sr >= nh:
                    self.canvas.selected_cell = None
        lvl.offset_x = nox
        lvl.offset_y = noy
        self._commit_current_level()
        self.canvas._update_size()
        self._sync_legacy_dims()
        self._refresh_inspector()
        self._refresh_bonus_list()
        self.canvas.update()

    def _on_scale_changed(self, _: int) -> None:
        self.canvas.set_scale(int(self.scale_combo.currentData()))

    def _on_toggle_view(self, *_) -> None:
        self.canvas.show_bg = self.chk_bg.isChecked()
        self.canvas.show_guides = self.chk_guides.isChecked()
        self.canvas.show_ids = self.chk_ids.isChecked()
        self.canvas.show_bonuses = self.chk_bonuses.isChecked()
        self.canvas.update()

    def _on_brush_changed(self, current: QtWidgets.QListWidgetItem | None, _) -> None:
        if current is not None:
            val = int(current.data(QtCore.Qt.UserRole))
            if self.canvas.edit_layer.startswith("switch"):
                self.canvas.active_bonus_brush = val
            else:
                self.canvas.active_brush = val

    def _on_brush_picked(self, val: int) -> None:
        for i in range(self.brick_list.count()):
            item = self.brick_list.item(i)
            if int(item.data(QtCore.Qt.UserRole)) == val:
                self.brick_list.setCurrentRow(i)
                self.status_message.emit(f"Picked ID {val:02d}.")
                return

    def _on_cell_selected(self, col: int, row: int) -> None:
        self._refresh_inspector()

    def _push_undo_snapshot(self) -> None:
        if self.canvas.level is None:
            return
        self._undo_stack.append(self.canvas.level.clone())
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._sync_undo_buttons()

    def _sync_undo_buttons(self) -> None:
        can_u = len(self._undo_stack) > 0
        can_r = len(self._redo_stack) > 0
        self.btn_undo.setEnabled(can_u)
        self.btn_redo.setEnabled(can_r)
        self.undo_state_changed.emit(can_u, can_r)

    def action_undo(self) -> None:
        if not self._undo_stack or self.canvas.level is None:
            return
        self._redo_stack.append(self.canvas.level.clone())
        restored = self._undo_stack.pop()
        self._levels[self._current_idx] = restored
        self.canvas.level = restored
        self.canvas._update_size()
        self._commit_current_level()
        self._sync_undo_buttons()
        self._sync_legacy_dims()
        self._refresh_inspector()
        self._refresh_bonus_list()
        self.canvas.update()

    def action_redo(self) -> None:
        if not self._redo_stack or self.canvas.level is None:
            return
        self._undo_stack.append(self.canvas.level.clone())
        restored = self._redo_stack.pop()
        self._levels[self._current_idx] = restored
        self.canvas.level = restored
        self.canvas._update_size()
        self._commit_current_level()
        self._sync_undo_buttons()
        self._sync_legacy_dims()
        self._refresh_inspector()
        self._refresh_bonus_list()
        self.canvas.update()

    def _on_cell_painted(self, col: int, row: int, brick_id: int) -> None:
        lvl = self.canvas.level
        if lvl is None:
            return
        if lvl.bricks[row][col] != brick_id:
            lvl.bricks[row][col] = brick_id
            self._commit_current_level()
            self._refresh_inspector()
            self._refresh_bonus_list()

    def _on_cell_bonus_painted(self, col: int, row: int, bonus_id: int) -> None:
        lvl = self.canvas.level
        if lvl is None:
            return
        if lvl.bonuses[row][col] != bonus_id:
            lvl.bonuses[row][col] = bonus_id
            self._commit_current_level()
            self._refresh_inspector()
            self._refresh_bonus_list()

    def _refresh_inspector(self) -> None:
        lvl = self.canvas.level
        cell = self.canvas.selected_cell
        self._updating_inspector = True
        if lvl is None or cell is None:
            self.lbl_cell.setText("Cell: None")
            self.cell_brick_spin.setEnabled(False)
            self.cell_bonus_combo.setEnabled(False)
            self.cell_bonus_spin.setEnabled(False)
            self.lbl_bonus_desc.setText("")
            self._updating_inspector = False
            return

        col, row = cell
        b_id = lvl.bricks[row][col]
        p_id = lvl.bonuses[row][col]
        b_labels = LEGACY_BRICK_LABELS if self._is_legacy else BRICK_LABELS
        desc_fn = describe_legacy_bonus_id if self._is_legacy else describe_bonus_id
        self.lbl_cell.setText(f"Cell: ({col}, {row}) - {b_labels.get(b_id, f'Brick #{b_id}')}")
        self.cell_brick_spin.setEnabled(True)
        self.cell_bonus_combo.setEnabled(True)
        self.cell_bonus_spin.setEnabled(True)
        self.cell_brick_spin.setValue(b_id)
        self.cell_bonus_spin.setValue(p_id)
        c_idx = self.cell_bonus_combo.findData(p_id)
        if c_idx >= 0:
            self.cell_bonus_combo.setCurrentIndex(c_idx)
        self.lbl_bonus_desc.setText(desc_fn(p_id))
        self._updating_inspector = False

    def _on_inspector_brick_changed(self, val: int) -> None:
        if self._updating_inspector or self.canvas.level is None or self.canvas.selected_cell is None:
            return
        col, row = self.canvas.selected_cell
        if self.canvas.level.bricks[row][col] == val:
            return
        self._push_undo_snapshot()
        self.canvas.level.bricks[row][col] = val
        self._commit_current_level()
        self._refresh_inspector()
        self._refresh_bonus_list()
        self.canvas.update()

    def _on_inspector_bonus_combo(self, idx: int) -> None:
        if self._updating_inspector or idx < 0:
            return
        val = int(self.cell_bonus_combo.itemData(idx))
        self.cell_bonus_spin.setValue(val)

    def _on_inspector_bonus_spin(self, val: int) -> None:
        if self._updating_inspector or self.canvas.level is None or self.canvas.selected_cell is None:
            return
        col, row = self.canvas.selected_cell
        if self.canvas.level.bonuses[row][col] == val:
            return
        self._push_undo_snapshot()
        self.canvas.level.bonuses[row][col] = val
        self._commit_current_level()
        self._refresh_inspector()
        self._refresh_bonus_list()
        self.canvas.update()

    def _refresh_bonus_list(self, select_cell: tuple[int, int] | None = None) -> None:
        self.bonus_list.blockSignals(True)
        self.bonus_list.clear()
        lvl = self.canvas.level
        if lvl is None:
            self.lbl_bonus_list.setText("Bonuses (0):")
            self.bonus_list.blockSignals(False)
            return

        cat_filter = self.bonus_filter_combo.currentText()
        all_entries = (list_legacy_level_bonuses if self._is_legacy else list_level_bonuses)(lvl)
        shown = [e for e in all_entries if cat_filter == "All" or e.category == cat_filter]
        self.lbl_bonus_list.setText(f"Bonuses ({len(shown)}/{len(all_entries)}):")

        for ent in shown:
            text = f"({ent.col:02d},{ent.row:02d}) [{ent.bonus_id:02d}] {ent.description}"
            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.UserRole, (ent.col, ent.row))
            self.bonus_list.addItem(item)
            if select_cell is not None and (ent.col, ent.row) == select_cell:
                self.bonus_list.setCurrentItem(item)
        self.bonus_list.blockSignals(False)

    def _on_bonus_list_selected(self, current: QtWidgets.QListWidgetItem | None, _) -> None:
        if current is None or self.canvas.level is None:
            return
        col, row = current.data(QtCore.Qt.UserRole)
        self.canvas.selected_cell = (col, row)
        self._refresh_inspector()
        self.canvas.update()

    def _on_add_bonus(self) -> None:
        lvl = self.canvas.level
        if lvl is None:
            return
        sc, sr = self.canvas.selected_cell if self.canvas.selected_cell is not None else (0, 0)
        dlg = BonusEditorDialog(lvl.width, lvl.height, col=sc, row=sr, bonus_id=1, is_new=True, is_legacy=self._is_legacy, parent=self)
        res = dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()
        if res != QtWidgets.QDialog.Accepted:
            return
        col, row, bid = dlg.get_values()
        self._push_undo_snapshot()
        lvl.bonuses[row][col] = bid
        self.canvas.selected_cell = (col, row)
        self._commit_current_level()
        self._refresh_inspector()
        self._refresh_bonus_list(select_cell=(col, row))
        self.canvas.update()
        self.status_message.emit(f"Set bonus [{bid:02d}] at ({col}, {row}).")

    def _on_edit_bonus(self) -> None:
        lvl = self.canvas.level
        item = self.bonus_list.currentItem()
        if lvl is None or item is None:
            return
        old_c, old_r = item.data(QtCore.Qt.UserRole)
        old_bid = lvl.bonuses[old_r][old_c]
        dlg = BonusEditorDialog(
            lvl.width, lvl.height, col=old_c, row=old_r, bonus_id=max(1, old_bid), is_new=False, is_legacy=self._is_legacy, parent=self
        )
        res = dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()
        if res != QtWidgets.QDialog.Accepted:
            return
        new_c, new_r, new_bid = dlg.get_values()
        self._push_undo_snapshot()
        if (new_c, new_r) != (old_c, old_r):
            lvl.bonuses[old_r][old_c] = 0
        lvl.bonuses[new_r][new_c] = new_bid
        self.canvas.selected_cell = (new_c, new_r)
        self._commit_current_level()
        self._refresh_inspector()
        self._refresh_bonus_list(select_cell=(new_c, new_r))
        self.canvas.update()
        self.status_message.emit(f"Updated bonus [{new_bid:02d}] at ({new_c}, {new_r}).")

    def _on_delete_bonus(self) -> None:
        lvl = self.canvas.level
        item = self.bonus_list.currentItem()
        if lvl is None or item is None:
            return
        col, row = item.data(QtCore.Qt.UserRole)
        if lvl.bonuses[row][col] == 0:
            return
        self._push_undo_snapshot()
        lvl.bonuses[row][col] = 0
        self._commit_current_level()
        self._refresh_inspector()
        self._refresh_bonus_list()
        self.canvas.update()
        self.status_message.emit(f"Deleted bonus at ({col}, {row}).")

    def action_export_json(self) -> None:
        if self.canvas.level is None or self._current_idx < 0:
            return
        default_name = f"bbd1_level_{self._current_idx:02d}.json"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export BBD1 Level JSON", default_name, "JSON Files (*.json)"
        )
        if not out_path:
            return
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(self.canvas.level.to_dict(), f, indent=2)
        self.status_message.emit(f"Exported level {self._current_idx:02d} to '{out_path}'.")

    def action_import_json(self) -> None:
        if self._current_idx < 0:
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import BBD1 Level JSON", "", "JSON Files (*.json)"
        )
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            cls = BBD1LegacyLevel if self._is_legacy else BBD1Level
            lvl = cls.from_dict(data)
            self._push_undo_snapshot()
            self._levels[self._current_idx] = lvl
            self.canvas.set_level(lvl)
            self._commit_current_level()
            self._refresh_inspector()
            self._refresh_bonus_list()
            self._sync_legacy_dims()
            self.status_message.emit(f"Imported JSON into /l[{self._current_idx:02d}].")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import JSON Error", str(exc))
