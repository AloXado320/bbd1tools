from __future__ import annotations

import os
import traceback
from Qt import QtCore, QtGui, QtWidgets

from parser import read_archive_bytes, write_archive_bytes
from src.bbd1_codec import BBD1_ARCHIVE_CANDIDATES
from src.bbd1_legacy_codec import (
    MOTOL6_BRICK_MERGE_TABLE,
    compose_3220_bg,
    compose_legacy_bg,
    pair_motol6_sprites,
    read_e310_brick_merge_table,
    read_e370_brick_merge_table,
    read_e310_i_archive,
    read_levels_dat,
    read_motol6_i_archive,
    read_pak_bytes,
    split_c380_file_c,
    split_concatenated_legacy_sprites,
    write_levels_dat,
    write_pak_bytes,
)
from src.bbd1_midnight_codec import (
    GlpkArchive,
    IMAGE_RES_FILENAME,
    LEVELS_FILENAME,
    STRINGS_FILENAME,
    build_midnight_brick_sprite,
    build_midnight_fonts,
    discover_midnight_resource_names,
    read_midnight_levels,
    write_midnight_levels,
)
from src.jar_io import JarSession
from src.sprite_loader import BBD1FileCSprite, BBD1Sprite, load_legacy_sprite
from src.ui.ui_archive import ArchiveManagerTab
from src.ui.ui_blocks import BlocksBrowserTab
from src.ui.ui_font import FontGlyphMapDialog
from src.ui.ui_images import RootImagesTab, bbm_to_qimage
from src.ui.ui_level import LevelEditorTab
from src.ui.ui_sprites import SpriteViewerTab
from src.ui.ui_strings import StringsEditorTab

QAction = getattr(QtGui, "QAction", None) or QtWidgets.QAction


class MainWindow(QtWidgets.QMainWindow):
    """Block Breaker Deluxe 1 - Modding Studio (bbd1tools)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Block Breaker Deluxe - Modding Studio (bbd1tools)")
        self.setMinimumSize(800, 600)
        self.resize(900, 640)
        self.setAcceptDrops(True)

        self.jar_session: JarSession | None = None
        self.archive_buffers: dict[str, list[bytes]] = {}
        self._is_midnight: bool = False
        self._midnight_dir: str | None = None
        self._midnight_image_res: GlpkArchive | None = None
        self._midnight_res_names: dict[int, str] = {}
        self._midnight_res_hashes: list[int] = []
        self._is_legacy: bool = False
        self._is_legacy_packed: bool = False
        self._is_legacy_pak: bool = False
        self._is_legacy_concat: bool = False
        self._is_legacy_motol6: bool = False
        self._is_legacy_3220: bool = False
        self._is_legacy_c380: bool = False
        self._is_legacy_e310: bool = False
        self._packed_levels: list[bytes] = []
        self._legacy_bsprite_names: list[str] = []
        self._legacy_str_files: dict[str, bytes] = {}
        self.dirty: bool = False
        self._font_dialog: FontGlyphMapDialog | None = None

        self._build_menu()
        self._build_ui()

    def _build_menu(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("&File")
        open_act = QAction("&Open JAR...", self)
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.action_open_jar)
        file_menu.addAction(open_act)

        open_mc_act = QAction("Open Midnight (&PC)...", self)
        open_mc_act.triggered.connect(self.action_open_midnight)
        file_menu.addAction(open_mc_act)

        save_act = QAction("&Save JAR As...", self)
        save_act.setShortcut("Ctrl+S")
        save_act.triggered.connect(self.action_save_jar)
        file_menu.addAction(save_act)

        save_mc_act = QAction("Save Midnight (&PC)...", self)
        save_mc_act.triggered.connect(self.action_save_midnight)
        file_menu.addAction(save_mc_act)

        file_menu.addSeparator()
        exit_act = QAction("E&xit", self)
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        edit_menu = menu_bar.addMenu("&Edit")
        self.undo_act = QAction("&Undo", self)
        self.undo_act.setShortcut("Ctrl+Z")
        self.undo_act.setEnabled(False)
        edit_menu.addAction(self.undo_act)

        self.redo_act = QAction("&Redo", self)
        self.redo_act.setShortcuts([
            QtGui.QKeySequence("Ctrl+Y"),
            QtGui.QKeySequence("Ctrl+Shift+Z"),
        ])
        self.redo_act.setEnabled(False)
        edit_menu.addAction(self.redo_act)

        self.tools_menu = menu_bar.addMenu("&Tools")
        font_map_act = QAction("&Font Glyph Map...", self)
        font_map_act.triggered.connect(self.action_open_font_glyph_map)
        self.tools_menu.addAction(font_map_act)

    def _build_ui(self) -> None:
        self.tabs = QtWidgets.QTabWidget()
        self.setCentralWidget(self.tabs)

        self.level_tab = LevelEditorTab()
        self.level_tab.modified.connect(self._on_modified)
        self.level_tab.status_message.connect(self.statusBar().showMessage)
        self.level_tab.undo_state_changed.connect(self._sync_undo_actions)
        self.undo_act.triggered.connect(self.level_tab.action_undo)
        self.redo_act.triggered.connect(self.level_tab.action_redo)
        self.tabs.addTab(self.level_tab, "Levels")

        self.blocks_tab = BlocksBrowserTab()
        self.blocks_tab.open_sprite_requested.connect(self._jump_to_sprite)
        self.blocks_tab.sprite_modified.connect(self._on_sprite_modified)
        self.blocks_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.blocks_tab, "Blocks")

        self.sprite_tab = SpriteViewerTab()
        self.sprite_tab.sprite_modified.connect(self._on_sprite_modified)
        self.sprite_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.sprite_tab, "Sprites")

        self.images_tab = RootImagesTab()
        self.images_tab.image_modified.connect(self._on_image_replaced)
        self.images_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.images_tab, "Images")

        self.string_tab = StringsEditorTab()
        self.string_tab.modified.connect(self._on_modified)
        self.string_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.string_tab, "Strings")

        self.archive_tab = ArchiveManagerTab()
        self.archive_tab.modified.connect(self._on_modified)
        self.archive_tab.archive_entry_replaced.connect(self._on_archive_replaced)
        self.archive_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.archive_tab, "Archives")

        self.statusBar().showMessage("Ready. Use File -> Open JAR... or drag & drop a .jar file here.")

    def _sync_undo_actions(self, can_undo: bool, can_redo: bool) -> None:
        self.undo_act.setEnabled(can_undo)
        self.redo_act.setEnabled(can_redo)

    def _on_modified(self, *_) -> None:
        self.dirty = True
        if self._is_midnight and self._midnight_dir:
            self.setWindowTitle(f"bbd1tools - {os.path.basename(self._midnight_dir)} *")
        elif self.jar_session is not None:
            self.setWindowTitle(f"bbd1tools - {os.path.basename(self.jar_session.jar_path)} *")

    def _on_image_replaced(self, jar_name: str) -> None:
        self._on_modified()
        if jar_name.lstrip("/").lower().startswith("bg0"):
            self._reload_level_visuals()

    def action_open_font_glyph_map(self) -> None:
        if self.jar_session is None:
            QtWidgets.QMessageBox.information(self, "No JAR Loaded", "Please open a .jar file first.")
            return
        if self._is_legacy or "/d1" not in self.archive_buffers:
            QtWidgets.QMessageBox.information(
                self,
                "Font Glyph Map",
                "This Legacy variant does not use an editable /d1 glyph map (character mapping is hardcoded in Java).",
            )
            return
        if self._font_dialog is None:
            self._font_dialog = FontGlyphMapDialog(self)
            self._font_dialog.glyph_map_modified.connect(self._on_glyph_map_modified)
            self._font_dialog.open_sprite_requested.connect(self._jump_to_sprite)
            self._font_dialog.status_message.connect(self.statusBar().showMessage)
        self._font_dialog.load_archives(self.archive_buffers)
        self._font_dialog.show()
        self._font_dialog.raise_()
        self._font_dialog.activateWindow()

    def _on_glyph_map_modified(self, _archive: str, _entry_idx: int, _raw: bytes) -> None:
        self._on_modified()
        self._reload_strings()

    def _jump_to_sprite(self, archive: str, entry_idx: int, mode: str, item_idx: int) -> None:
        self.tabs.setCurrentWidget(self.sprite_tab)
        a_idx = self.sprite_tab.archive_combo.findText(archive)
        if a_idx >= 0:
            self.sprite_tab.archive_combo.setCurrentIndex(a_idx)
        if self._is_legacy and entry_idx < 0:
            for i, name in enumerate(self._legacy_bsprite_names):
                if name.lower().endswith("sprite_bricks.bsprite"):
                    entry_idx = i
                    break
        for i in range(self.sprite_tab.entry_combo.count()):
            if int(self.sprite_tab.entry_combo.itemData(i)) == entry_idx:
                self.sprite_tab.entry_combo.setCurrentIndex(i)
                break
        m_idx = self.sprite_tab.mode_combo.findText(mode)
        if m_idx >= 0:
            self.sprite_tab.mode_combo.setCurrentIndex(m_idx)
        if 0 <= item_idx < self.sprite_tab.item_list.count():
            self.sprite_tab.item_list.setCurrentRow(item_idx)

    def _on_sprite_modified(self, archive: str, entry_idx: int, raw_bytes: bytes) -> None:
        if self._is_legacy and archive == "/bsprite":
            if entry_idx < 0:
                for i, name in enumerate(self._legacy_bsprite_names):
                    if name.lower().endswith("sprite_bricks.bsprite"):
                        entry_idx = i
                        break
            payloads = self.archive_buffers.get("/bsprite")
            if payloads is not None and 0 <= entry_idx < len(payloads):
                payloads[entry_idx] = raw_bytes
                self._on_modified()
                self._reload_level_visuals()
            return
        payloads = self.archive_buffers.get(archive)
        if payloads is not None and 0 <= entry_idx < len(payloads):
            payloads[entry_idx] = raw_bytes
            self._on_modified()
            if archive.lower() in ("/si", "/smg", "/r2", "/l3", "/gm", "/d"):
                self._reload_level_visuals()
            if (self._is_legacy_packed and archive.lower() == "/r2") or (self._is_legacy_concat and archive.lower() == "/l1"):
                self._reload_strings()

    def _on_archive_replaced(self, archive_name: str, _entry_idx: int) -> None:
        low = archive_name.lower()
        if self._is_midnight:
            if low == "/levels.dat":
                self._reload_level_visuals()
            elif low == "/image.res":
                self.images_tab.load_midnight(
                    self.archive_buffers.get("/image.res", []),
                    self._midnight_res_hashes,
                    self._midnight_res_names,
                )
                self._reload_level_visuals()
            return
        if self._is_legacy_packed:
            if low == "/r0" and _entry_idx == 0 and self.archive_buffers.get("/r0"):
                self._packed_levels = read_levels_dat(self.archive_buffers["/r0"][0])
                self._reload_level_visuals()
            elif low in ("/r1", "/r2"):
                self._reload_level_visuals()
            if low == "/r7" and _entry_idx == 1 and len(self.archive_buffers.get("/r7", [])) > 1:
                self._legacy_str_files["/r7[1] Strings"] = self.archive_buffers["/r7"][1]
                self._reload_strings()
            elif low == "/r2":
                self._reload_strings()
            self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
            return
        if low in ("/l", "/si", "/smg", "/bg"):
            self._reload_level_visuals()
        if low in ("/s", "/d1"):
            self._reload_strings()
        self.sprite_tab.load_archives(self.archive_buffers)

    def _extract_dropped_jar(self, mime_data) -> str | None:
        if mime_data is None or not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            if url.isLocalFile():
                path = url.toLocalFile()
                if path.lower().endswith(".jar") and os.path.isfile(path):
                    return path
        return None

    def dragEnterEvent(self, event) -> None:
        if self._extract_dropped_jar(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        jar_path = self._extract_dropped_jar(event.mimeData())
        if jar_path is not None:
            event.acceptProposedAction()
            self.load_jar_path(jar_path)
        else:
            event.ignore()

    def action_open_jar(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open Block Breaker Deluxe JAR", "", "JAR Archives (*.jar);;All Files (*)"
        )
        if path:
            self.load_jar_path(path)

    def action_open_midnight(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Open Block Breaker Deluxe: Midnight Challenge (PC) Folder"
        )
        if path:
            self.load_midnight_path(path)

    def _discover_archives(self, session: JarSession) -> dict[str, list[bytes]]:
        buffers: dict[str, list[bytes]] = {}
        seen: set[str] = set()

        for logical in BBD1_ARCHIVE_CANDIDATES:
            actual = session.resolve_name(logical)
            if actual is None:
                continue
            try:
                buffers[logical] = read_archive_bytes(session.read_file(actual))
                seen.add(actual)
            except Exception:
                continue

        for name in session.list_files():
            if name in seen or name.lower().endswith((".class", ".png", ".mf", ".sf", ".rsa", ".dsa")):
                continue
            raw = session.read_file(name)
            if raw.startswith(b"\x89PNG"):
                continue
            try:
                entries = read_archive_bytes(raw)
                if entries:
                    buffers["/" + name.lstrip("/")] = entries
                    seen.add(name)
            except Exception:
                continue

        return buffers

    def _safe_load_sprite(self, archive: str, idx: int) -> BBD1Sprite | None:
        payloads = self.archive_buffers.get(archive, [])
        if 0 <= idx < len(payloads) and payloads[idx]:
            try:
                return BBD1Sprite(payloads[idx])
            except Exception:
                return None
        return None

    def _safe_load_legacy_sprite(self, filename: str):
        target = filename.lstrip("/").lower()
        payloads = self.archive_buffers.get("/bsprite", [])
        for i, name in enumerate(self._legacy_bsprite_names):
            if name.lstrip("/").lower() == target and i < len(payloads):
                try:
                    return load_legacy_sprite(payloads[i])
                except Exception:
                    return None
        return None

    def _safe_load_legacy_packed_sprite(self, archive: str, idx: int):
        payloads = self.archive_buffers.get(archive, [])
        if 0 <= idx < len(payloads) and payloads[idx]:
            try:
                return load_legacy_sprite(payloads[idx])
            except Exception:
                return None
        return None

    def _load_bg_images(self) -> dict[int, QtGui.QImage]:
        bgs: dict[int, QtGui.QImage] = {}
        if self._is_midnight:
            payloads = self.archive_buffers.get("/image.res", [])
            by_name: dict[str, bytes] = {}
            hashes = self._midnight_res_hashes
            for idx, blob in enumerate(payloads):
                if idx >= len(hashes):
                    continue
                name = self._midnight_res_names.get(hashes[idx], "").lstrip("\\/").lower()
                if name:
                    by_name[name] = blob
            names = [
                "background.png",
                "background2.png",
                "background3.png",
                "background4.png",
                "background5.png",
            ]
            for loc, name in enumerate(names):
                blob = by_name.get(name)
                if blob:
                    img = bbm_to_qimage(blob)
                    if not img.isNull():
                        bgs[loc] = img
            if 0 in bgs and 5 not in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self.jar_session is None:
            return bgs
        if self._is_legacy_e310:
            i_entries = self.archive_buffers.get("/i", [])
            if len(i_entries) > 1 and i_entries[1]:
                img = QtGui.QImage.fromData(i_entries[1], "PNG")
                if not img.isNull():
                    bg_img = img.convertToFormat(QtGui.QImage.Format_ARGB32)
                    for loc in range(6):
                        bgs[loc] = bg_img
            return bgs
        if self._is_legacy_c380:
            fc = self.archive_buffers.get("/file.c", [])
            for loc in range(5):
                if loc < len(fc) and fc[loc]:
                    img = QtGui.QImage.fromData(fc[loc], "PNG")
                    if not img.isNull():
                        bgs[loc] = img.convertToFormat(QtGui.QImage.Format_ARGB32)
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self._is_legacy_3220:
            bg_sp = self._safe_load_legacy_packed_sprite("/d", 1)
            if bg_sp is not None:
                for loc in range(5):
                    img = compose_3220_bg(bg_sp, loc)
                    if not img.isNull():
                        bgs[loc] = img
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self._is_legacy_motol6:
            i_entries = self.archive_buffers.get("/i", [])
            for loc in range(5):
                idx = 5 + loc
                if idx < len(i_entries) and i_entries[idx]:
                    img = QtGui.QImage.fromData(i_entries[idx], "PNG")
                    if not img.isNull():
                        bgs[loc] = img.convertToFormat(QtGui.QImage.Format_ARGB32)
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self._is_legacy_concat:
            for loc in range(5):
                sp = self._safe_load_legacy_packed_sprite("/l3", loc)
                if sp is not None and sp.num_modules > 0:
                    img = sp.render_module(0, 0)
                    if not img.isNull():
                        bgs[loc] = img
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self._is_legacy_pak:
            ipak = self.archive_buffers.get("/i.pak", [])
            for loc in range(5):
                idx = 10 + loc
                if idx < len(ipak) and ipak[idx]:
                    img = QtGui.QImage.fromData(ipak[idx], "PNG")
                    if not img.isNull():
                        bgs[loc] = img.convertToFormat(QtGui.QImage.Format_ARGB32)
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self._is_legacy_packed:
            r1 = self.archive_buffers.get("/r1", [])
            for loc in range(5):
                idx = 5 + loc
                if idx < len(r1) and r1[idx]:
                    img = QtGui.QImage.fromData(r1[idx], "PNG")
                    if not img.isNull():
                        bgs[loc] = img.convertToFormat(QtGui.QImage.Format_ARGB32)
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        if self._is_legacy:
            for loc in range(5):
                left = self._safe_load_legacy_sprite(f"bg0{loc + 1}.bsprite")
                right = self._safe_load_legacy_sprite(f"bg1{loc + 1}.bsprite")
                img = compose_legacy_bg(left, right)
                if not img.isNull():
                    bgs[loc] = img
            if 0 in bgs:
                bgs[5] = bgs[0]
            return bgs
        for loc in range(6):
            actual = self.jar_session.resolve_name(f"/bg0{loc + 1}")
            if actual is None:
                continue
            img = QtGui.QImage.fromData(self.jar_session.read_file(actual), "PNG")
            if not img.isNull():
                bgs[loc] = img.convertToFormat(QtGui.QImage.Format_ARGB32)

        if not bgs and "/bg" in self.archive_buffers:
            for loc, blob in enumerate(self.archive_buffers["/bg"][:6]):
                if blob:
                    img = QtGui.QImage.fromData(blob, "PNG")
                    if not img.isNull():
                        bgs[loc] = img.convertToFormat(QtGui.QImage.Format_ARGB32)

        if not bgs:
            for loc in range(6):
                strips: list[QtGui.QImage] = []
                for i in range(6):
                    strip_name = self.jar_session.resolve_name(f"/bg0{loc + 1}{i}")
                    if strip_name is None:
                        break
                    s_img = QtGui.QImage.fromData(self.jar_session.read_file(strip_name), "PNG")
                    if not s_img.isNull():
                        strips.append(s_img.convertToFormat(QtGui.QImage.Format_ARGB32))
                if len(strips) == 6:
                    w = max(s.width() for s in strips)
                    canvas = QtGui.QImage(w, 6 * 42, QtGui.QImage.Format_ARGB32)
                    canvas.fill(0)
                    p = QtGui.QPainter(canvas)
                    for i, s_img in enumerate(strips):
                        p.drawImage(0, i * 42, s_img)
                    p.end()
                    bgs[loc] = canvas

        return bgs

    def _reload_level_visuals(self) -> None:
        if self._is_midnight:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            payloads = self.archive_buffers.get("/image.res", [])
            brick_sp = build_midnight_brick_sprite(payloads)
            bw = brick_sp.tile_w if brick_sp is not None else 44
            bh = brick_sp.tile_h if brick_sp is not None else 22
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            return
        if self._is_legacy_e310:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            brick_sp = self._safe_load_legacy_packed_sprite("/s", 22)
            if brick_sp is not None and hasattr(brick_sp, "merge_subsprites") and self.jar_session is not None:
                d_name = self.jar_session.resolve_name("/d")
                if d_name is not None:
                    tbl = read_e310_brick_merge_table(self.jar_session.read_file(d_name))
                    others = [self._safe_load_legacy_packed_sprite("/s", 23 + i) for i in range(3)]
                    brick_sp.merge_subsprites(tbl, others)
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 10
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 5
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/s", 22))
            return
        if self._is_legacy_c380:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            fc = self.archive_buffers.get("/file.c", [])
            brick_sp = None
            if len(fc) > 56 and fc[15] and fc[56]:
                brick_sp = BBD1FileCSprite(fc[15], fc[56])
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 10
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 5
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/file.c", 15))
            return
        if self._is_legacy_3220:
            l_entries = self.archive_buffers.get("/l", [])
            brick_sp = self._safe_load_legacy_packed_sprite("/gm", 0)
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 10
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 5
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/gm", 0))
            return
        if self._is_legacy_motol6:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            brick_sp = self._safe_load_legacy_packed_sprite("/s", 18)
            if brick_sp is not None and hasattr(brick_sp, "merge_subsprites"):
                others = [self._safe_load_legacy_packed_sprite("/s", 19 + i) for i in range(3)]
                brick_sp.merge_subsprites(MOTOL6_BRICK_MERGE_TABLE, others)
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 10
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 5
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/s", 18))
            return
        if self._is_legacy_concat:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            brick_sp = self._safe_load_legacy_packed_sprite("/l3", 5)
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 10
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 5
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/l3", 5))
            return
        if self._is_legacy_pak:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            brick_sp = self._safe_load_legacy_packed_sprite("/s.pak", 35)
            if brick_sp is not None and hasattr(brick_sp, "merge_subsprites") and self.jar_session is not None:
                d_name = self.jar_session.resolve_name("/d")
                if d_name is not None:
                    tbl = read_e370_brick_merge_table(self.jar_session.read_file(d_name))
                    others = [self._safe_load_legacy_packed_sprite("/s.pak", 36 + i) for i in range(3)]
                    brick_sp.merge_subsprites(tbl, others)
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 10
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 5
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/s.pak", 35))
            return
        if self._is_legacy_packed:
            brick_sp = self._safe_load_legacy_packed_sprite("/r2", 16)
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 14
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 7
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                self._packed_levels, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/r2", 16))
            return

        if self._is_legacy:
            l_entries = self.archive_buffers.get("/levels.dat", [])
            brick_sp = self._safe_load_legacy_sprite("sprite_bricks.bsprite")
            bw = brick_sp.mod_w[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 28
            bh = brick_sp.mod_h[0] if (brick_sp is not None and brick_sp.num_modules > 0) else 14
            bgs = self._load_bg_images()
            self.level_tab.load_data(
                l_entries, brick_sp, None, None, None, bgs, is_legacy=True, brick_size=(bw, bh)
            )
            self.blocks_tab.load_data(brick_sp, None, None, is_legacy=True, legacy_source=("/bsprite", -1))
            return

        l_entries = self.archive_buffers.get("/l", [])
        brick_sp = self._safe_load_sprite("/si", 2)
        bonus_sp = self._safe_load_sprite("/si", 12)
        dice_sp = self._safe_load_sprite("/smg", 3)
        suit_sp = self._safe_load_sprite("/smg", 4)
        bgs = self._load_bg_images()
        bw, bh = 19, 10
        if brick_sp is not None and brick_sp.num_frames > 0:
            sample, _, _ = brick_sp.render_frame(0, 0)
            if not sample.isNull() and sample.width() > 0 and sample.height() > 0:
                bw, bh = sample.width(), sample.height()
        self.level_tab.load_data(
            l_entries, brick_sp, bonus_sp, dice_sp, suit_sp, bgs, is_legacy=False, brick_size=(bw, bh)
        )
        self.blocks_tab.load_data(brick_sp, dice_sp, suit_sp, is_legacy=False)

    def _reload_strings(self) -> None:
        if self._is_midnight:
            fonts = build_midnight_fonts(self.archive_buffers.get("/image.res", []))
            self.string_tab.load_data(
                [],
                fonts,
                None,
                is_legacy=True,
                legacy_str_files=self._legacy_str_files,
                is_midnight=True,
            )
            return
        if self._is_legacy_c380:
            fc = self.archive_buffers.get("/file.c", [])
            fonts = {}
            for fid, img_idx, meta_idx in ((1, 43, 72), (2, 44, 73), (0, 45, 74)):
                if meta_idx < len(fc) and fc[img_idx] and fc[meta_idx]:
                    fonts[fid] = BBD1FileCSprite(fc[img_idx], fc[meta_idx])
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return
        if self._is_legacy_3220:
            fonts = {}
            for fid, idx in ((1, 2), (2, 3), (0, 2)):
                sp = self._safe_load_legacy_packed_sprite("/d", idx)
                if sp is not None:
                    fonts[fid] = sp
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return
        if self._is_legacy_e310:
            fonts = {}
            for fid, idx in ((0, 30), (1, 32), (2, 33)):
                sp = self._safe_load_legacy_packed_sprite("/s", idx)
                if sp is not None:
                    fonts[fid] = sp
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return
        if self._is_legacy_concat:
            fonts = {}
            for fid, idx in ((1, 3), (2, 4), (0, 4)):
                sp = self._safe_load_legacy_packed_sprite("/l1", idx)
                if sp is not None:
                    fonts[fid] = sp
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return
        if self._is_legacy_pak:
            fonts = {}
            for fid, idx in ((0, 1), (1, 0), (2, 2)):
                sp = self._safe_load_legacy_packed_sprite("/f.pak", idx)
                if sp is not None:
                    fonts[fid] = sp
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return
        if self._is_legacy_packed:
            fonts: dict[int, BBD1LegacySprite] = {}
            for fid, idx in ((0, 21), (1, 22), (2, 23)):
                sp = self._safe_load_legacy_packed_sprite("/r2", idx)
                if sp is not None:
                    fonts[fid] = sp
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return

        if self._is_legacy:
            fonts: dict[int, BBD1LegacySprite] = {}
            for fid, fname in ((0, "font_i.bsprite"), (1, "font1.bsprite"), (2, "font5.bsprite")):
                sp = self._safe_load_legacy_sprite(fname)
                if sp is not None:
                    fonts[fid] = sp
            self.string_tab.load_data([], fonts, None, is_legacy=True, legacy_str_files=self._legacy_str_files)
            return

        s_entries = self.archive_buffers.get("/s", [])
        d1_entries = self.archive_buffers.get("/d1", [])
        fonts: dict[int, BBD1Sprite] = {}
        for fid in (0, 1, 2):
            sp = self._safe_load_sprite("/d1", fid)
            if sp is not None:
                fonts[fid] = sp
        glyph_map = None
        for blob in reversed(d1_entries):
            if blob and 128 <= len(blob) <= 260 and not blob.startswith(b"\xdf\x03"):
                glyph_map = blob
                break
        if glyph_map is None and len(d1_entries) > 7:
            glyph_map = d1_entries[7]
        self.string_tab.load_data(s_entries, fonts, glyph_map)

    def load_midnight_path(self, path: str) -> None:
        try:
            levels_path = os.path.join(path, LEVELS_FILENAME)
            strings_path = os.path.join(path, STRINGS_FILENAME)
            image_path = os.path.join(path, IMAGE_RES_FILENAME)
            for required in (levels_path, strings_path, image_path):
                if not os.path.isfile(required):
                    raise FileNotFoundError(f"Missing Midnight Challenge file: '{os.path.basename(required)}'")

            self.jar_session = None
            self._is_midnight = True
            self._midnight_dir = path
            self._is_legacy = False
            self._is_legacy_packed = False
            self._is_legacy_pak = False
            self._is_legacy_concat = False
            self._is_legacy_motol6 = False
            self._is_legacy_3220 = False
            self._is_legacy_c380 = False
            self._is_legacy_e310 = False
            self._packed_levels = []
            self._legacy_bsprite_names = []

            with open(levels_path, "rb") as f:
                level_entries = read_midnight_levels(f.read())
            with open(strings_path, "rb") as f:
                strings_raw = f.read()
            glpk = GlpkArchive.read_file(image_path)
            payloads = glpk.decoded_payloads()
            names = discover_midnight_resource_names(path)
            hashes = [entry.name_hash for entry in glpk.entries]

            self._midnight_image_res = glpk
            self._midnight_res_names = names
            self._midnight_res_hashes = hashes
            self._legacy_str_files = {"/strings.str": strings_raw}
            self.archive_buffers = {
                "/levels.dat": level_entries,
                "/image.res": payloads,
            }
            self.dirty = False

            self.archive_tab.load_archives(self.archive_buffers)
            self.images_tab.load_midnight(payloads, hashes, names)
            self.sprite_tab.load_archives({})
            self.tabs.setTabEnabled(self.tabs.indexOf(self.blocks_tab), False)
            self.tabs.setTabEnabled(self.tabs.indexOf(self.sprite_tab), False)
            self.tabs.setCurrentWidget(self.level_tab)
            self._reload_level_visuals()
            self._reload_strings()

            self.setWindowTitle(f"bbd1tools - {os.path.basename(path)}")
            self.statusBar().showMessage(
                f"Loaded [Midnight PC] '{os.path.basename(path)}' "
                f"({len(level_entries)} levels, {len(glpk.entries)} image.res entries)."
            )
        except Exception as exc:
            tb = traceback.format_exc()
            box = QtWidgets.QMessageBox(self)
            box.setIcon(QtWidgets.QMessageBox.Critical)
            box.setWindowTitle("Open Midnight Error")
            box.setText(str(exc))
            box.setDetailedText(tb)
            box.exec_() if hasattr(box, "exec_") else box.exec()

    def load_jar_path(self, path: str) -> None:
        try:
            self._is_midnight = False
            self._midnight_dir = None
            self._midnight_image_res = None
            self._midnight_res_names = {}
            self._midnight_res_hashes = []
            self.tabs.setTabEnabled(self.tabs.indexOf(self.blocks_tab), True)
            self.tabs.setTabEnabled(self.tabs.indexOf(self.sprite_tab), True)
            self.jar_session = JarSession(path)
            has_levels_dat = self.jar_session.resolve_name("/levels.dat") is not None
            self._is_legacy_pak = has_levels_dat and self.jar_session.resolve_name("/s.pak") is not None
            self._is_legacy_concat = (
                has_levels_dat
                and not self._is_legacy_pak
                and self.jar_session.resolve_name("/l1") is not None
                and self.jar_session.resolve_name("/l3") is not None
            )
            self._is_legacy_e310 = (
                has_levels_dat
                and not self._is_legacy_pak
                and not self._is_legacy_concat
                and self.jar_session.resolve_name("/s") is not None
                and self.jar_session.resolve_name("/i") is not None
                and self.jar_session.resolve_name("/d") is not None
            )
            self._is_legacy_motol6 = (
                has_levels_dat
                and not self._is_legacy_pak
                and not self._is_legacy_concat
                and not self._is_legacy_e310
                and self.jar_session.resolve_name("/s") is not None
                and self.jar_session.resolve_name("/i") is not None
            )
            self._is_legacy_3220 = (
                not has_levels_dat
                and self.jar_session.resolve_name("/l") is not None
                and self.jar_session.resolve_name("/gm") is not None
                and self.jar_session.resolve_name("/d") is not None
            )
            self._is_legacy_c380 = (
                has_levels_dat
                and self.jar_session.resolve_name("/file.c") is not None
            )
            self._is_legacy_packed = (
                not has_levels_dat
                and not self._is_legacy_3220
                and self.jar_session.resolve_name("/r0") is not None
                and self.jar_session.resolve_name("/r2") is not None
            )
            self._is_legacy = (
                has_levels_dat or self._is_legacy_packed or self._is_legacy_pak
                or self._is_legacy_concat or self._is_legacy_motol6 or self._is_legacy_3220
                or self._is_legacy_c380 or self._is_legacy_e310
            )
            self._packed_levels = []
            self._legacy_bsprite_names = []
            self._legacy_str_files = {}
            self.dirty = False

            if self._is_legacy_e310:
                self.archive_buffers = {}
                self.archive_buffers["/levels.dat"] = read_levels_dat(self.jar_session.read_file("/levels.dat"))
                self.archive_buffers["/s"] = pair_motol6_sprites(read_archive_bytes(self.jar_session.read_file("/s")))
                self.archive_buffers["/i"] = read_e310_i_archive(self.jar_session.read_file("/i"))
                for name in sorted(self.jar_session.list_files()):
                    if name.lower().endswith(".str"):
                        self._legacy_str_files[name] = self.jar_session.read_file(name)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self.archive_buffers.get("/levels.dat", []))
                tag = "Legacy E310"
            elif self._is_legacy_c380:
                self.archive_buffers = {}
                self.archive_buffers["/levels.dat"] = read_levels_dat(self.jar_session.read_file("/levels.dat"))
                self.archive_buffers["/file.c"] = split_c380_file_c(self.jar_session.read_file("/file.c"))
                for name in sorted(self.jar_session.list_files()):
                    if name.lower().endswith(".str"):
                        self._legacy_str_files[name] = self.jar_session.read_file(name)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self.archive_buffers.get("/levels.dat", []))
                tag = "Legacy C380"
            elif self._is_legacy_3220:
                self.archive_buffers = {}
                self.archive_buffers["/l"] = read_levels_dat(self.jar_session.read_file("/l"))
                d_raw = self.jar_session.read_file("/d")
                self.archive_buffers["/d"] = split_concatenated_legacy_sprites(d_raw)
                for sname in ("/gm", "/mn", "/g", "/b", "/b1", "/b2", "/cs", "/spl"):
                    actual = self.jar_session.resolve_name(sname)
                    if actual is not None:
                        self.archive_buffers[sname] = split_concatenated_legacy_sprites(
                            self.jar_session.read_file(actual)
                        )
                t_actual = self.jar_session.resolve_name("/t")
                if t_actual is not None:
                    self._legacy_str_files["/t"] = self.jar_session.read_file(t_actual)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self.archive_buffers.get("/l", []))
                tag = "Legacy 3220"
            elif self._is_legacy_motol6:
                self.archive_buffers = {}
                self.archive_buffers["/levels.dat"] = read_levels_dat(self.jar_session.read_file("/levels.dat"))
                for sname in ("/s", "/ss"):
                    actual = self.jar_session.resolve_name(sname)
                    if actual is not None:
                        self.archive_buffers[sname] = pair_motol6_sprites(read_archive_bytes(self.jar_session.read_file(actual)))
                for iname in ("/i", "/adds"):
                    actual = self.jar_session.resolve_name(iname)
                    if actual is not None:
                        self.archive_buffers[iname] = read_motol6_i_archive(self.jar_session.read_file(actual))
                for name in sorted(self.jar_session.list_files()):
                    if name.lower().startswith("text") and name.lower().endswith(".bin"):
                        self._legacy_str_files[name] = self.jar_session.read_file(name)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self.archive_buffers.get("/levels.dat", []))
                tag = "Legacy MotoL6"
            elif self._is_legacy_concat:
                self.archive_buffers = {}
                self.archive_buffers["/levels.dat"] = read_levels_dat(self.jar_session.read_file("/levels.dat"))
                for lname in ("/l0", "/l1", "/l2", "/l3", "/l4"):
                    actual = self.jar_session.resolve_name(lname)
                    if actual is not None:
                        self.archive_buffers[lname] = split_concatenated_legacy_sprites(self.jar_session.read_file(actual))
                for name in sorted(self.jar_session.list_files()):
                    if name.lower().endswith(".str"):
                        self._legacy_str_files[name] = self.jar_session.read_file(name)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self.archive_buffers.get("/levels.dat", []))
                tag = "Legacy Concat"
            elif self._is_legacy_pak:
                self.archive_buffers = {}
                self.archive_buffers["/levels.dat"] = read_levels_dat(self.jar_session.read_file("/levels.dat"))
                for pak_name in ("/s.pak", "/f.pak", "/i.pak"):
                    actual = self.jar_session.resolve_name(pak_name)
                    if actual is not None:
                        self.archive_buffers[pak_name] = read_pak_bytes(self.jar_session.read_file(actual))
                for name in sorted(self.jar_session.list_files()):
                    if name.lower().endswith(".str"):
                        self._legacy_str_files[name] = self.jar_session.read_file(name)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self.archive_buffers.get("/levels.dat", []))
                tag = "Legacy PAK"
            elif self._is_legacy_packed:
                self.archive_buffers = self._discover_archives(self.jar_session)
                r0 = self.archive_buffers.get("/r0", [])
                if r0 and r0[0]:
                    self._packed_levels = read_levels_dat(r0[0])
                r7 = self.archive_buffers.get("/r7", [])
                if len(r7) > 1 and r7[1]:
                    self._legacy_str_files["/r7[1] Strings"] = r7[1]
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=True)
                l_count = len(self._packed_levels)
                tag = "Legacy Packed"
            elif self._is_legacy:
                self.archive_buffers = {}
                lvl_raw = self.jar_session.read_file("/levels.dat")
                self.archive_buffers["/levels.dat"] = read_levels_dat(lvl_raw)
                bs_blobs: list[bytes] = []
                for name in sorted(self.jar_session.list_files()):
                    low = name.lower()
                    if low.endswith(".bsprite"):
                        self._legacy_bsprite_names.append(name)
                        bs_blobs.append(self.jar_session.read_file(name))
                    elif low.endswith(".str"):
                        self._legacy_str_files[name] = self.jar_session.read_file(name)
                if bs_blobs:
                    self.archive_buffers["/bsprite"] = bs_blobs
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(
                    self.archive_buffers, is_legacy=True, legacy_names=self._legacy_bsprite_names
                )
                l_count = len(self.archive_buffers.get("/levels.dat", []))
                tag = "Legacy v1"
            else:
                self.archive_buffers = self._discover_archives(self.jar_session)
                self.archive_tab.load_archives(self.archive_buffers)
                self.images_tab.load_jar(self.jar_session)
                self.sprite_tab.load_archives(self.archive_buffers, is_legacy=False)
                l_count = len(self.archive_buffers.get("/l", []))
                tag = "BBD1"

            self._reload_level_visuals()
            self._reload_strings()
            if self._font_dialog is not None and self._font_dialog.isVisible():
                self._font_dialog.load_archives(self.archive_buffers)

            self.setWindowTitle(f"bbd1tools - {os.path.basename(path)}")
            self.statusBar().showMessage(
                f"Loaded [{tag}] '{os.path.basename(path)}' ({len(self.archive_buffers)} archives, {l_count} levels)."
            )
        except Exception as exc:
            tb = traceback.format_exc()
            box = QtWidgets.QMessageBox(self)
            box.setIcon(QtWidgets.QMessageBox.Critical)
            box.setWindowTitle("Open JAR Error")
            box.setText(str(exc))
            box.setDetailedText(tb)
            box.exec_() if hasattr(box, "exec_") else box.exec()

    def action_save_midnight(self) -> None:
        if not self._is_midnight or self._midnight_dir is None:
            QtWidgets.QMessageBox.information(
                self, "No Midnight Folder Loaded", "Please open a Midnight Challenge (PC) folder first."
            )
            return
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Save Midnight Challenge Files To Folder", self._midnight_dir
        )
        if not out_dir:
            return
        try:
            level_blob = write_midnight_levels(self.archive_buffers.get("/levels.dat", []))
            strings_blob = self._legacy_str_files.get("/strings.str", b"")
            if self._midnight_image_res is not None:
                image_blob = self._midnight_image_res.build_bytes(
                    self.archive_buffers.get("/image.res", [])
                )
            else:
                image_blob = b""
            with open(os.path.join(out_dir, LEVELS_FILENAME), "wb") as f:
                f.write(level_blob)
            with open(os.path.join(out_dir, STRINGS_FILENAME), "wb") as f:
                f.write(strings_blob)
            with open(os.path.join(out_dir, IMAGE_RES_FILENAME), "wb") as f:
                f.write(image_blob)
            self.dirty = False
            self.setWindowTitle(f"bbd1tools - {os.path.basename(out_dir)}")
            self.statusBar().showMessage(f"Saved Midnight files to '{out_dir}'.")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Save Midnight Error", str(exc))

    def action_save_jar(self) -> None:
        if self._is_midnight:
            self.action_save_midnight()
            return
        if self.jar_session is None:
            QtWidgets.QMessageBox.information(self, "No JAR Loaded", "Please open a .jar file first.")
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Modified JAR", self.jar_session.jar_path, "JAR Archives (*.jar)"
        )
        if not out_path:
            return

        if self._is_legacy_c380 or self._is_legacy_e310:
            if "/levels.dat" in self.archive_buffers:
                self.jar_session.write_file("/levels.dat", write_levels_dat(self.archive_buffers["/levels.dat"]))
            for name, raw in self._legacy_str_files.items():
                self.jar_session.write_file(name, raw)
        elif self._is_legacy_3220:
            if "/l" in self.archive_buffers:
                self.jar_session.write_file("/l", write_levels_dat(self.archive_buffers["/l"]))
        elif self._is_legacy_motol6:
            if "/levels.dat" in self.archive_buffers:
                self.jar_session.write_file("/levels.dat", write_levels_dat(self.archive_buffers["/levels.dat"]))
            for name, raw in self._legacy_str_files.items():
                self.jar_session.write_file(name, raw)
        elif self._is_legacy_concat:
            if "/levels.dat" in self.archive_buffers:
                self.jar_session.write_file("/levels.dat", write_levels_dat(self.archive_buffers["/levels.dat"]))
            for lname in ("/l0", "/l1", "/l2", "/l3", "/l4"):
                if lname in self.archive_buffers:
                    self.jar_session.write_file(lname, b"".join(self.archive_buffers[lname]))
            for name, raw in self._legacy_str_files.items():
                self.jar_session.write_file(name, raw)
        elif self._is_legacy_pak:
            if "/levels.dat" in self.archive_buffers:
                self.jar_session.write_file("/levels.dat", write_levels_dat(self.archive_buffers["/levels.dat"]))
            for pak_name in ("/s.pak", "/f.pak", "/i.pak"):
                if pak_name in self.archive_buffers:
                    self.jar_session.write_file(pak_name, write_pak_bytes(self.archive_buffers[pak_name]))
            for name, raw in self._legacy_str_files.items():
                self.jar_session.write_file(name, raw)
        elif self._is_legacy_packed:
            if "/r0" in self.archive_buffers and self.archive_buffers["/r0"] and self._packed_levels:
                self.archive_buffers["/r0"][0] = write_levels_dat(self._packed_levels)
            if "/r7" in self.archive_buffers and len(self.archive_buffers["/r7"]) > 1:
                if "/r7[1] Strings" in self._legacy_str_files:
                    self.archive_buffers["/r7"][1] = self._legacy_str_files["/r7[1] Strings"]
            for logical, payloads in self.archive_buffers.items():
                self.jar_session.write_file(logical, write_archive_bytes(payloads))
        elif self._is_legacy:
            if "/levels.dat" in self.archive_buffers:
                self.jar_session.write_file("/levels.dat", write_levels_dat(self.archive_buffers["/levels.dat"]))
            bs_blobs = self.archive_buffers.get("/bsprite", [])
            for name, blob in zip(self._legacy_bsprite_names, bs_blobs):
                self.jar_session.write_file(name, blob)
            for name, raw in self._legacy_str_files.items():
                self.jar_session.write_file(name, raw)
        else:
            for logical, payloads in self.archive_buffers.items():
                self.jar_session.write_file(logical, write_archive_bytes(payloads))

        self.jar_session.save_jar(out_path, strip_signatures=True)
        self.dirty = False
        self.setWindowTitle(f"bbd1tools - {os.path.basename(out_path)}")
        self.statusBar().showMessage(f"Saved JAR to '{out_path}'.")
