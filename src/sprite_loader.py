from __future__ import annotations

import struct
from typing import Any

from Qt import QtCore, QtGui


FLAG_BS_INDEXED = 0x1000000
FLAG_BS_PNG_ATLAS = 0x20000000

FLAG_FLIP_X = 0x01
FLAG_FLIP_Y = 0x02
FLAG_ROT_90 = 0x04
FLAG_SUPER_MODULE = 0x10

# Palette pixel formats
ENCODE_ARGB4444 = 17476   # 0x4444
ENCODE_RGB565 = 25861     # 0x6505 (magenta 0xF81F = transparent)

# Module pixel compression formats
FMT_I64RLE = 25840        # packed-index RLE
FMT_I256RLE = 10225       # byte RLE (>127 = run)
FMT_4BPP = 5632           # 2 pixels/byte
FMT_2BPP = 1024           # 4 pixels/byte
FMT_1BPP = 512            # 8 pixels/byte
FMT_8BPP_RAW = 22018      # 1 byte/pixel
FMT_LEGACY_RLE = 9985     # Legacy v1 byte RLE (>127 = run of b-128)


def _apply_j2me_transform(img: QtGui.QImage, flags: int) -> QtGui.QImage:
    """Apply J2ME Sprite transform matching b.a = {0, 2, 1, 3, 5, 7, 4, 6}."""
    t = flags & 7
    if t == 0:
        return img
    tf = QtGui.QTransform()
    if t == 1:          # TRANS_MIRROR (flip H)
        tf.scale(-1.0, 1.0)
    elif t == 2:        # TRANS_MIRROR_ROT180 (flip V)
        tf.scale(1.0, -1.0)
    elif t == 3:        # TRANS_ROT180
        tf.scale(-1.0, -1.0)
    elif t == 4:        # TRANS_ROT90
        tf.rotate(90.0)
    elif t == 5:        # TRANS_MIRROR_ROT90
        tf.scale(-1.0, 1.0)
        tf.rotate(90.0)
    elif t == 6:        # TRANS_MIRROR_ROT270
        tf.scale(-1.0, 1.0)
        tf.rotate(270.0)
    elif t == 7:        # TRANS_ROT270
        tf.rotate(270.0)
    return img.transformed(tf)


class BBD1Sprite:
    """Block Breaker Deluxe 1 BSprite parser & renderer (exact port of b.java)."""

    def __init__(self, data: bytes, alpha_map: bytes | None = None) -> None:
        self.raw_data = data
        self.alpha_map = alpha_map

        self.has_xy: bool = False
        self.num_modules: int = 0
        self.mod_x: list[int] = []
        self.mod_y: list[int] = []
        self.mod_w: list[int] = []
        self.mod_h: list[int] = []
        self._flags_reserved: bytes = b"\x00\x00"

        self.fmod_id: list[int] = []
        self.fmod_ox: list[int] = []
        self.fmod_oy: list[int] = []
        self.fmod_flags: list[int] = []

        self.frame_nmod: list[int] = []
        self.frame_first: list[int] = []

        self.aframe_frame: list[int] = []
        self.aframe_time: list[int] = []
        self.aframe_ox: list[int] = []
        self.aframe_oy: list[int] = []
        self.aframe_flags: list[int] = []

        self.anim_nframes: list[int] = []
        self.anim_first: list[int] = []

        self.bs_flags: int = 0
        self.pixel_format: int = 0
        self.data_format: int = 0
        self.num_palettes: int = 0
        self.num_colors: int = 0
        self.palettes: list[list[int]] = []

        # Indexed mode data
        self.rle_mask: int = 0
        self.rle_shift: int = 0
        self.mod_blobs: list[bytes] = []
        self._alpha_offsets: list[int] = []

        # PNG atlas mode data
        self.atlas_images: list[QtGui.QImage] = []

        # Render caches
        self._mod_cache: dict[tuple[int, int, bool], QtGui.QImage] = {}
        self._frame_cache: dict[tuple[int, int, bool], tuple[QtGui.QImage, int, int]] = {}

        self._parse(data)

    def _parse(self, data: bytes) -> None:
        n = len(data)
        if n < 17:
            raise ValueError(f"BSprite buffer too small ({n} bytes).")

        pos = 0
        mode_flag = data[pos]
        pos += 1
        self.has_xy = mode_flag == 1

        # 1. Modules
        self.num_modules = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        f = self.num_modules
        if f > 0:
            if self.has_xy:
                self.mod_x = list(data[pos : pos + f])
                pos += f
                self.mod_y = list(data[pos : pos + f])
                pos += f
            self.mod_w = list(data[pos : pos + f])
            pos += f
            self.mod_h = list(data[pos : pos + f])
            pos += f

            off = 0
            for i in range(f):
                self._alpha_offsets.append(off)
                off += self.mod_w[i] * self.mod_h[i]

        # 2. FModules (planar SoA)
        n_fmod = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        if n_fmod > 0:
            self.fmod_id = list(data[pos : pos + n_fmod])
            pos += n_fmod
            self.fmod_ox = list(struct.unpack_from(f"<{n_fmod}b", data, pos))
            pos += n_fmod
            self.fmod_oy = list(struct.unpack_from(f"<{n_fmod}b", data, pos))
            pos += n_fmod
            self.fmod_flags = list(data[pos : pos + n_fmod])
            pos += n_fmod

        # 3. Frames
        n_frames = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        if n_frames > 0:
            self.frame_nmod = list(data[pos : pos + n_frames])
            pos += n_frames
            acc = 0
            for cnt in self.frame_nmod:
                self.frame_first.append(acc)
                acc += cnt

        # 4. AFrames (planar SoA)
        n_aframes = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        if n_aframes > 0:
            self.aframe_frame = list(data[pos : pos + n_aframes])
            pos += n_aframes
            self.aframe_time = list(data[pos : pos + n_aframes])
            pos += n_aframes
            self.aframe_ox = list(struct.unpack_from(f"<{n_aframes}b", data, pos))
            pos += n_aframes
            self.aframe_oy = list(struct.unpack_from(f"<{n_aframes}b", data, pos))
            pos += n_aframes
            self.aframe_flags = list(data[pos : pos + n_aframes])
            pos += n_aframes

        # 5. Animations
        n_anims = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        if n_anims > 0:
            self.anim_nframes = list(data[pos : pos + n_anims])
            pos += n_anims
            acc = 0
            for cnt in self.anim_nframes:
                self.anim_first.append(acc)
                acc += cnt

        # 6. 2-byte version/reserved + 4-byte bs_flags
        if pos + 6 > n:
            raise ValueError("Unexpected EOF reading BSprite flags.")
        self._flags_reserved = data[pos : pos + 2]
        self.bs_flags = struct.unpack_from("<I", data, pos + 2)[0]
        pos += 6

        # 7A. Indexed modules (0x1000000)
        if (self.bs_flags & FLAG_BS_INDEXED) != 0:
            self.pixel_format = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            self.num_palettes = data[pos]
            pos += 1
            c_cnt = data[pos]
            pos += 1
            self.num_colors = 256 if c_cnt == 0 else c_cnt

            self.palettes = []
            for _ in range(self.num_palettes):
                pal: list[int] = []
                if self.pixel_format == ENCODE_ARGB4444:
                    for _c in range(self.num_colors):
                        v = struct.unpack_from("<H", data, pos)[0]
                        pos += 2
                        a = ((v >> 12) & 0xF) * 17
                        r = ((v >> 8) & 0xF) * 17
                        g = ((v >> 4) & 0xF) * 17
                        b = (v & 0xF) * 17
                        pal.append((a << 24) | (r << 16) | (g << 8) | b)
                elif self.pixel_format == ENCODE_RGB565:
                    for _c in range(self.num_colors):
                        v = struct.unpack_from("<H", data, pos)[0]
                        pos += 2
                        if v == 63519:  # 0xF81F magenta key
                            pal.append(0x00000000)
                        else:
                            r = ((v >> 11) & 0x1F) << 3
                            g = ((v >> 5) & 0x3F) << 2
                            b = (v & 0x1F) << 3
                            pal.append(0xFF000000 | (r << 16) | (g << 8) | b)
                else:
                    pos += self.num_colors * 2
                    pal = [0xFFFF00FF] * self.num_colors
                self.palettes.append(pal)

            self.data_format = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            if self.data_format == FMT_I64RLE:
                tmp = self.num_colors - 1
                mask = 1
                shift = 0
                while tmp != 0:
                    tmp >>= 1
                    mask <<= 1
                    shift += 1
                self.rle_mask = mask - 1
                self.rle_shift = shift

            self.mod_blobs = []
            for _ in range(self.num_modules):
                mlen = struct.unpack_from("<H", data, pos)[0]
                pos += 2
                self.mod_blobs.append(data[pos : pos + mlen])
                pos += mlen

        # 7B. PNG atlas with swappable PLTE/tRNS chunks (0x20000000)
        if (self.bs_flags & FLAG_BS_PNG_ATLAS) != 0:
            self.num_palettes = data[pos]
            pos += 1
            c_cnt = data[pos]
            pos += 1
            self.num_colors = 256 if c_cnt == 0 else c_cnt
            idat_len = struct.unpack_from("<H", data, pos)[0]
            pos += 2

            plte_offset = 41
            trns_offset = 33 + self.num_colors * 3 + 12
            idat_offset = trns_offset + self.num_colors + 12
            total_png = idat_offset + idat_len

            png_buf = bytearray(total_png)
            png_buf[0:41] = data[pos : pos + 41]
            pos += 41
            png_buf[trns_offset : trns_offset + 8] = data[pos : pos + 8]
            pos += 8
            png_buf[idat_offset : idat_offset + idat_len] = data[pos : pos + idat_len]
            pos += idat_len

            plte_block_len = self.num_colors * 3 + 4  # PLTE data + CRC
            pal_blobs: list[bytes] = []
            for _ in range(self.num_palettes):
                trns_len = data[pos]
                pos += 1
                blob_len = plte_block_len + trns_len + 4
                pal_blobs.append(data[pos : pos + blob_len])
                pos += blob_len

            self.atlas_images = []
            for blob in pal_blobs:
                png_buf[plte_offset : plte_offset + plte_block_len] = blob[0:plte_block_len]
                trns_len = len(blob) - plte_block_len - 4
                t_start = trns_offset + 8
                png_buf[t_start : t_start + trns_len] = blob[plte_block_len : plte_block_len + trns_len]
                for i in range(trns_len, self.num_colors):
                    png_buf[t_start + i] = 0xFF
                crc_pos = t_start + self.num_colors
                png_buf[crc_pos : crc_pos + 4] = blob[plte_block_len + trns_len : plte_block_len + trns_len + 4]

                img = QtGui.QImage.fromData(bytes(png_buf), "PNG")
                if not img.isNull():
                    img = img.convertToFormat(QtGui.QImage.Format_ARGB32)
                self.atlas_images.append(img)

    @property
    def num_frames(self) -> int:
        return len(self.frame_nmod)

    @property
    def num_anims(self) -> int:
        return len(self.anim_nframes)

    def clear_cache(self) -> None:
        self._mod_cache.clear()
        self._frame_cache.clear()

    def set_palette_color(self, pal_idx: int, color_idx: int, argb: int) -> None:
        """Update one palette entry (0xAARRGGBB) and invalidate render caches."""
        if 0 <= pal_idx < len(self.palettes) and 0 <= color_idx < len(self.palettes[pal_idx]):
            self.palettes[pal_idx][color_idx] = argb & 0xFFFFFFFF
            self.clear_cache()

    def _encode_indexed_pixels(self, indices: list[int]) -> bytes:
        """Encode flat palette indices back into this sprite's module format."""
        fmt = self.data_format
        if fmt == FMT_8BPP_RAW:
            return bytes(i & 0xFF for i in indices)
        if fmt == FMT_I256RLE:
            out = bytearray()
            n = len(indices)
            i = 0
            while i < n:
                col = indices[i] & 0xFF
                run = 1
                while i + run < n and run < 127 and (indices[i + run] & 0xFF) == col:
                    run += 1
                if run >= 2 or col > 127:
                    out.append(128 + run)
                    out.append(col)
                else:
                    out.append(col)
                i += run
            return bytes(out)
        if fmt == FMT_I64RLE:
            out = bytearray()
            mask = self.rle_mask
            shift = self.rle_shift
            max_run = (0xFF >> shift) + 1
            n = len(indices)
            i = 0
            while i < n:
                col = indices[i] & mask
                run = 1
                while i + run < n and run < max_run and (indices[i + run] & mask) == col:
                    run += 1
                out.append(((run - 1) << shift) | col)
                i += run
            return bytes(out)
        if fmt == FMT_4BPP:
            out = bytearray()
            for i in range(0, len(indices), 2):
                a = indices[i] & 0xF
                b = indices[i + 1] & 0xF if i + 1 < len(indices) else 0
                out.append((a << 4) | b)
            return bytes(out)
        if fmt == FMT_2BPP:
            out = bytearray()
            for i in range(0, len(indices), 4):
                val = 0
                for k in range(4):
                    c = indices[i + k] & 3 if i + k < len(indices) else 0
                    val |= c << (6 - k * 2)
                out.append(val)
            return bytes(out)
        if fmt == FMT_1BPP:
            out = bytearray()
            for i in range(0, len(indices), 8):
                val = 0
                for k in range(8):
                    c = indices[i + k] & 1 if i + k < len(indices) else 0
                    val |= c << (7 - k)
                out.append(val)
            return bytes(out)
        # Fallback to raw 8bpp
        return bytes(i & 0xFF for i in indices)

    def replace_module_image(self, mod_idx: int, image: QtGui.QImage, pal_idx: int = 0) -> None:
        """Quantize an ARGB32 QImage to the closest colors in pal_idx and replace module pixels."""
        if (self.bs_flags & FLAG_BS_INDEXED) == 0 or not (0 <= mod_idx < self.num_modules):
            raise ValueError("Only indexed BSprite modules can be replaced in-place.")
        w, h = self.mod_w[mod_idx], self.mod_h[mod_idx]
        img = image.convertToFormat(QtGui.QImage.Format_ARGB32)
        if img.width() != w or img.height() != h:
            raise ValueError(f"PNG size ({img.width()}x{img.height()}) must match module ({w}x{h}).")
        pal = self.palettes[pal_idx]
        pal_rgb = [(((c >> 24) & 0xFF), ((c >> 16) & 0xFF), ((c >> 8) & 0xFF), (c & 0xFF)) for c in pal]
        indices: list[int] = []
        for y in range(h):
            for x in range(w):
                p = img.pixel(x, y)
                pa, pr, pg, pb = (p >> 24) & 0xFF, (p >> 16) & 0xFF, (p >> 8) & 0xFF, p & 0xFF
                best_i = 0
                best_d = 10**12
                for i, (ca, cr, cg, cb) in enumerate(pal_rgb):
                    if pa < 64 and ca < 64:
                        best_i = i
                        break
                    d = (pr - cr) ** 2 + (pg - cg) ** 2 + (pb - cb) ** 2 + (pa - ca) ** 2 * 2
                    if d < best_d:
                        best_d = d
                        best_i = i
                indices.append(best_i)
        self.mod_blobs[mod_idx] = self._encode_indexed_pixels(indices)
        self.clear_cache()

    def to_bytes(self) -> bytes:
        """Serialize an indexed BSprite back to binary bytes matching b.java."""
        if (self.bs_flags & FLAG_BS_INDEXED) == 0:
            return self.raw_data

        out = bytearray([1 if self.has_xy else 0])
        out.extend(struct.pack("<H", self.num_modules))
        if self.num_modules > 0:
            if self.has_xy:
                out.extend(bytes(self.mod_x))
                out.extend(bytes(self.mod_y))
            out.extend(bytes(self.mod_w))
            out.extend(bytes(self.mod_h))

        n_fmod = len(self.fmod_id)
        out.extend(struct.pack("<H", n_fmod))
        if n_fmod > 0:
            out.extend(bytes(self.fmod_id))
            out.extend(struct.pack(f"<{n_fmod}b", *self.fmod_ox))
            out.extend(struct.pack(f"<{n_fmod}b", *self.fmod_oy))
            out.extend(bytes(self.fmod_flags))

        out.extend(struct.pack("<H", len(self.frame_nmod)))
        out.extend(bytes(self.frame_nmod))

        n_af = len(self.aframe_frame)
        out.extend(struct.pack("<H", n_af))
        if n_af > 0:
            out.extend(bytes(self.aframe_frame))
            out.extend(bytes(self.aframe_time))
            out.extend(struct.pack(f"<{n_af}b", *self.aframe_ox))
            out.extend(struct.pack(f"<{n_af}b", *self.aframe_oy))
            out.extend(bytes(self.aframe_flags))

        out.extend(struct.pack("<H", len(self.anim_nframes)))
        out.extend(bytes(self.anim_nframes))

        out.extend(self._flags_reserved)
        out.extend(struct.pack("<I", self.bs_flags))
        out.extend(struct.pack("<HBB", self.pixel_format, self.num_palettes, self.num_colors & 0xFF))
        for pal in self.palettes:
            if self.pixel_format == ENCODE_ARGB4444:
                for argb in pal:
                    v = (((argb >> 28) & 0xF) << 12) | (((argb >> 20) & 0xF) << 8) | (((argb >> 12) & 0xF) << 4) | ((argb >> 4) & 0xF)
                    out.extend(struct.pack("<H", v))
            else:  # ENCODE_RGB565
                for argb in pal:
                    if ((argb >> 24) & 0xFF) < 128:
                        v = 63519  # 0xF81F transparent key
                    else:
                        v = (((argb >> 19) & 0x1F) << 11) | (((argb >> 10) & 0x3F) << 5) | ((argb >> 3) & 0x1F)
                    out.extend(struct.pack("<H", v))
        out.extend(struct.pack("<H", self.data_format))
        for blob in self.mod_blobs:
            out.extend(struct.pack("<H", len(blob)))
            out.extend(blob)
        return bytes(out)

    def _decode_indexed_pixels(self, mod_idx: int, pal_idx: int) -> list[int]:
        w = self.mod_w[mod_idx]
        h = self.mod_h[mod_idx]
        n_pix = w * h
        pal = self.palettes[pal_idx]
        blob = self.mod_blobs[mod_idx]
        out: list[int] = []
        fmt = self.data_format

        if fmt == FMT_I64RLE:
            mask = self.rle_mask
            shift = self.rle_shift
            p = 0
            blen = len(blob)
            while len(out) < n_pix and p < blen:
                b = blob[p]
                p += 1
                col = pal[b & mask]
                run = (b >> shift) + 1
                out.extend([col] * run)
        elif fmt == FMT_I256RLE:
            p = 0
            blen = len(blob)
            while len(out) < n_pix and p < blen:
                b = blob[p]
                p += 1
                if b > 127:
                    if p >= blen:
                        break
                    col = pal[blob[p]]
                    p += 1
                    out.extend([col] * (b - 128))
                else:
                    out.append(pal[b])
        elif fmt == FMT_4BPP:
            for b in blob:
                out.append(pal[(b >> 4) & 0xF])
                out.append(pal[b & 0xF])
                if len(out) >= n_pix:
                    break
        elif fmt == FMT_2BPP:
            for b in blob:
                out.append(pal[(b >> 6) & 3])
                out.append(pal[(b >> 4) & 3])
                out.append(pal[(b >> 2) & 3])
                out.append(pal[b & 3])
                if len(out) >= n_pix:
                    break
        elif fmt == FMT_1BPP:
            for b in blob:
                for bit in (7, 6, 5, 4, 3, 2, 1, 0):
                    out.append(pal[(b >> bit) & 1])
                if len(out) >= n_pix:
                    break
        elif fmt == FMT_8BPP_RAW:
            for b in blob[:n_pix]:
                out.append(pal[b])

        if len(out) < n_pix:
            out.extend([0] * (n_pix - len(out)))
        elif len(out) > n_pix:
            del out[n_pix:]
        return out

    def render_module(
        self,
        mod_idx: int,
        pal_idx: int = 0,
        use_alpha_map: bool = True,
    ) -> QtGui.QImage:
        """Render a single module to an ARGB32 QImage."""
        if not (0 <= mod_idx < self.num_modules):
            return QtGui.QImage()

        pal_idx = max(0, min(pal_idx, max(0, self.num_palettes - 1)))
        use_al = bool(use_alpha_map and self.alpha_map)
        key = (mod_idx, pal_idx, use_al)
        if key in self._mod_cache:
            return self._mod_cache[key]

        w = self.mod_w[mod_idx]
        h = self.mod_h[mod_idx]
        if w <= 0 or h <= 0:
            return QtGui.QImage()

        if (self.bs_flags & FLAG_BS_PNG_ATLAS) != 0:
            if pal_idx >= len(self.atlas_images) or self.atlas_images[pal_idx].isNull():
                return QtGui.QImage()
            mx = self.mod_x[mod_idx] if self.has_xy else 0
            my = self.mod_y[mod_idx] if self.has_xy else 0
            img = self.atlas_images[pal_idx].copy(mx, my, w, h)
            self._mod_cache[key] = img
            return img

        if (self.bs_flags & FLAG_BS_INDEXED) != 0 and pal_idx < len(self.palettes):
            pixels = self._decode_indexed_pixels(mod_idx, pal_idx)
            if use_al and self.alpha_map is not None:
                a_off = self._alpha_offsets[mod_idx]
                a_end = a_off + w * h
                if a_end <= len(self.alpha_map):
                    amap = self.alpha_map
                    pixels = [
                        (pixels[i] & 0x00FFFFFF) | (amap[a_off + i] << 24)
                        for i in range(w * h)
                    ]
            raw_bgra = struct.pack(f"<{w * h}I", *pixels)
            img = QtGui.QImage(raw_bgra, w, h, w * 4, QtGui.QImage.Format_ARGB32).copy()
            self._mod_cache[key] = img
            return img

        return QtGui.QImage()

    def _collect_frame_draws(
        self,
        frame_idx: int,
        ox: int,
        oy: int,
        flags: int,
        out: list[tuple[int, int, int, int]],
        depth: int = 0,
    ) -> None:
        if depth > 8 or not (0 <= frame_idx < self.num_frames):
            return
        start = self.frame_first[frame_idx]
        cnt = self.frame_nmod[frame_idx]
        for i in range(cnt):
            idx = start + i
            if idx >= len(self.fmod_id):
                break
            fm_flags = self.fmod_flags[idx]
            target_id = self.fmod_id[idx] | ((fm_flags & 0xC0) << 2)
            dx = self.fmod_ox[idx]
            dy = self.fmod_oy[idx]

            if (fm_flags & FLAG_SUPER_MODULE) != 0:
                nx = (ox - dx) if (flags & FLAG_FLIP_X) else (ox + dx)
                ny = (oy - dy) if (flags & FLAG_FLIP_Y) else (oy + dy)
                self._collect_frame_draws(
                    target_id, nx, ny, flags ^ (fm_flags & 0x0F), out, depth + 1
                )
            else:
                if not (0 <= target_id < self.num_modules):
                    continue
                mw = self.mod_w[target_id]
                mh = self.mod_h[target_id]
                nx = (ox - (dx + mw)) if (flags & FLAG_FLIP_X) else (ox + dx)
                ny = (oy - (dy + mh)) if (flags & FLAG_FLIP_Y) else (oy + dy)
                out.append((target_id, nx, ny, flags ^ (fm_flags & 0x0F)))

    def render_frame(
        self,
        frame_idx: int,
        pal_idx: int = 0,
        use_alpha_map: bool = True,
    ) -> tuple[QtGui.QImage, int, int]:
        """Render a composed frame, returning (QImage, origin_x, origin_y)."""
        if not (0 <= frame_idx < self.num_frames):
            return QtGui.QImage(), 0, 0

        pal_idx = max(0, min(pal_idx, max(0, self.num_palettes - 1)))
        use_al = bool(use_alpha_map and self.alpha_map)
        key = (frame_idx, pal_idx, use_al)
        if key in self._frame_cache:
            return self._frame_cache[key]

        draws: list[tuple[int, int, int, int]] = []
        self._collect_frame_draws(frame_idx, 0, 0, 0, draws)
        if not draws:
            return QtGui.QImage(), 0, 0

        min_x = 10**9
        min_y = 10**9
        max_x = -10**9
        max_y = -10**9

        rendered: list[tuple[QtGui.QImage, int, int]] = []
        for mid, x, y, fl in draws:
            m_img = self.render_module(mid, pal_idx, use_alpha_map=use_al)
            if m_img.isNull():
                continue
            t_img = _apply_j2me_transform(m_img, fl)
            rendered.append((t_img, x, y))
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x + t_img.width())
            max_y = max(max_y, y + t_img.height())

        if not rendered or max_x <= min_x or max_y <= min_y:
            return QtGui.QImage(), 0, 0

        canvas = QtGui.QImage(max_x - min_x, max_y - min_y, QtGui.QImage.Format_ARGB32)
        canvas.fill(0)
        painter = QtGui.QPainter(canvas)
        for t_img, x, y in rendered:
            painter.drawImage(x - min_x, y - min_y, t_img)
        painter.end()

        result = (canvas, min_x, min_y)
        self._frame_cache[key] = result
        return result

    def paint_frame_at(
        self,
        painter: QtGui.QPainter,
        frame_idx: int,
        x: int,
        y: int,
        pal_idx: int = 0,
        use_alpha_map: bool = True,
    ) -> None:
        """Draw a frame with its exact anchor offset at (x, y)."""
        img, ox, oy = self.render_frame(frame_idx, pal_idx=pal_idx, use_alpha_map=use_alpha_map)
        if not img.isNull():
            painter.drawImage(x + ox, y + oy, img)

    def get_anim_frame_info(self, anim_idx: int, step_idx: int) -> tuple[int, int, int, int, int] | None:
        """Return (frame_id, duration, ox, oy, flags) for an animation step."""
        if not (0 <= anim_idx < self.num_anims):
            return None
        cnt = self.anim_nframes[anim_idx]
        if cnt <= 0:
            return None
        idx = self.anim_first[anim_idx] + (step_idx % cnt)
        if idx >= len(self.aframe_frame):
            return None
        fl = self.aframe_flags[idx]
        fid = self.aframe_frame[idx] | ((fl & 0xC0) << 2)
        return (fid, self.aframe_time[idx], self.aframe_ox[idx], self.aframe_oy[idx], fl)

    def render_text(
        self,
        text_bytes: bytes,
        glyph_map: bytes | None,
        base_pal: int = 0,
        line_spacing: int | None = None,
        char_spacing: int = 0,
        max_width: int = 0,
    ) -> QtGui.QImage:
        """Render BBD1 byte string using this font BSprite (exact port of b.java)."""
        if self.num_modules == 0 or self.num_frames == 0 or not self.fmod_id:
            return QtGui.QImage()

        space_w = self.mod_w[0] + (self.fmod_ox[0] if self.fmod_ox else 0)
        line_h = self.mod_h[0] if self.mod_h else 10
        l_sp = (line_h >> 1) if line_spacing is None else line_spacing
        step_y = max(1, line_h + l_sp)
        base_ox0 = self.fmod_ox[0] if self.fmod_ox else 0
        base_oy0 = self.fmod_oy[0] if self.fmod_oy else 0
        f0_count = self.frame_nmod[0] if self.frame_nmod else len(self.fmod_id)

        cur_pal = max(0, min(base_pal, max(0, self.num_palettes - 1)))
        saved_pal = cur_pal

        # Pass 1: layout glyphs & compute bounding box
        draws: list[tuple[int, int, int, int, int]] = []  # (mod_id, x, y, flags, pal)
        x = 0
        y = -base_oy0
        i = 0
        n = len(text_bytes)
        while i < n:
            ch = text_bytes[i]
            i += 1
            if ch == 32:  # Space
                x += space_w
                if max_width > 0 and x >= max_width:
                    x = 0
                    y += step_y
                continue
            if ch == 10:  # Newline
                x = 0
                y += step_y
                continue
            if ch == 1:  # Control: palette switch
                if i < n:
                    p = text_bytes[i]
                    i += 1
                    if p == 255:
                        cur_pal = saved_pal
                    elif p < self.num_palettes:
                        cur_pal = p
                continue
            if ch == 2:  # Control: raw glyph index
                if i >= n:
                    break
                glyph = text_bytes[i]
                i += 1
            elif ch > 32:
                if glyph_map and ch < len(glyph_map):
                    glyph = glyph_map[ch]
                else:
                    glyph = 0
            else:
                continue

            if glyph >= f0_count or glyph >= len(self.fmod_id):
                glyph = 0

            fm_flags = self.fmod_flags[glyph]
            mod_id = self.fmod_id[glyph] | ((fm_flags & 0xC0) << 2)
            dx = self.fmod_ox[glyph]
            dy = self.fmod_oy[glyph]

            adv = (
                space_w + char_spacing
                if mod_id == 0 or mod_id >= self.num_modules
                else self.mod_w[mod_id] + dx + base_ox0 + char_spacing
            )
            if max_width > 0 and x > 0 and x + adv > max_width:
                x = 0
                y += step_y

            if 0 < mod_id < self.num_modules:
                draws.append((mod_id, x + dx, y + dy, fm_flags & 0x0F, cur_pal))
            x += adv

        if not draws:
            return QtGui.QImage()

        min_x = min(d[1] for d in draws)
        min_y = min(d[2] for d in draws)
        max_x = max(d[1] + self.mod_w[d[0]] for d in draws)
        max_y = max(d[2] + self.mod_h[d[0]] for d in draws)

        w = max(1, max_x - min_x + 4)
        h = max(1, max_y - min_y + 4)
        canvas = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32)
        canvas.fill(0)
        painter = QtGui.QPainter(canvas)
        for mod_id, gx, gy, fl, pal in draws:
            m_img = self.render_module(mod_id, pal_idx=pal)
            if m_img.isNull():
                continue
            if fl:
                m_img = _apply_j2me_transform(m_img, fl)
            painter.drawImage(gx - min_x + 2, gy - min_y + 2, m_img)
        painter.end()
        return canvas


# ---------------------------------------------------------------------------
# BBD1 Legacy (v1 / N80) .bsprite parser & renderer (exact port of a_n80.java)
# ---------------------------------------------------------------------------

_LEGACY_FONT_ACCENTS: dict[int, int] = {
    193: 59, 225: 59, 211: 60, 243: 60, 205: 61, 237: 61, 201: 62, 233: 62,
    218: 63, 250: 63, 209: 64, 241: 64, 161: 65, 191: 66, 223: 67,
    196: 68, 228: 68, 214: 69, 246: 69, 220: 70, 252: 70, 231: 71, 199: 71,
    192: 72, 224: 72, 210: 73, 242: 73, 204: 74, 236: 74, 200: 75, 232: 75,
    217: 76, 249: 76, 194: 77, 226: 77, 212: 78, 244: 78, 206: 79, 238: 79,
    202: 80, 234: 80, 219: 81, 251: 81,
}

_LEGACY_TEXT_COLORS: dict[int, int] = {
    1: 0xFFFFFFFF,
    2: 0xFFFF7700,
    3: 0xFF780000,
    4: 0xFF77CEFF,
    5: 0xFF00AA00,
    6: 0xFF000000,
    7: 0xFF777777,
}


class BBD1LegacySprite:
    """Parser & renderer for BBD1 Legacy v1 .bsprite files (a_n80.java)."""

    def __init__(self, data: bytes) -> None:
        self.raw_data = data
        self.alpha_map = None
        self.bs_flags: int = FLAG_BS_INDEXED
        self.pixel_format: int = ENCODE_ARGB4444
        self.data_format: int = 0
        self._unk_header: int = 0

        self.num_palettes: int = 0
        self.num_colors: int = 0
        self.palettes: list[list[int]] = []

        self.num_modules: int = 0
        self.mod_w: list[int] = []
        self.mod_h: list[int] = []
        self.mod_ox: list[int] = []
        self.mod_oy: list[int] = []
        self.mod_blobs: list[bytes] = []

        self.aframes_raw: bytes = b""
        self.num_aframes: int = 0
        self.anim_nframes: list[int] = []
        self.anim_first: list[int] = []
        self.frame_nmod: list[int] = []

        self._mod_cache: dict[tuple[int, int], QtGui.QImage] = {}
        self._parse(data)

    def _parse(self, data: bytes) -> None:
        n = len(data)
        if n < 8:
            raise ValueError(f"Legacy .bsprite too small ({n} bytes).")
        pos = 0
        self.data_format = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        self._unk_header = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        self.num_palettes = data[pos]
        pos += 1
        c_cnt = data[pos]
        pos += 1
        self.num_colors = 256 if c_cnt == 0 else c_cnt

        self.palettes = []
        for _ in range(self.num_palettes):
            pal: list[int] = []
            for _c in range(self.num_colors):
                v = struct.unpack_from("<H", data, pos)[0]
                pos += 2
                a = ((v >> 12) & 0xF) * 17
                r = ((v >> 8) & 0xF) * 17
                g = ((v >> 4) & 0xF) * 17
                b = (v & 0xF) * 17
                pal.append((a << 24) | (r << 16) | (g << 8) | b)
            self.palettes.append(pal)

        self.num_modules = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        for _ in range(self.num_modules):
            w, h, ox, oy = struct.unpack_from("<BBbb", data, pos)
            pos += 4
            self.mod_w.append(w)
            self.mod_h.append(h)
            self.mod_ox.append(ox)
            self.mod_oy.append(oy)

        self.mod_blobs = []
        for _ in range(self.num_modules):
            blen = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            self.mod_blobs.append(data[pos : pos + blen])
            pos += blen

        if pos + 2 <= n:
            self.num_aframes = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            if self.num_aframes > 0:
                end = pos + self.num_aframes * 4
                self.aframes_raw = data[pos:end]
                pos = end

        if pos + 2 <= n:
            n_anims = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            for _ in range(n_anims):
                if pos + 4 > n:
                    break
                cnt, first = struct.unpack_from("<HH", data, pos)
                pos += 4
                self.anim_nframes.append(cnt)
                self.anim_first.append(first)

        self.frame_nmod = [1] * self.num_modules

    @property
    def num_frames(self) -> int:
        return self.num_anims if self.num_anims > 0 else self.num_modules

    @property
    def num_anims(self) -> int:
        return len(self.anim_nframes)

    def clear_cache(self) -> None:
        self._mod_cache.clear()

    def _decode_pixels(self, mod_idx: int, pal_idx: int) -> list[int]:
        w = self.mod_w[mod_idx]
        h = self.mod_h[mod_idx]
        n_pix = w * h
        pal = self.palettes[pal_idx]
        blob = self.mod_blobs[mod_idx]
        out: list[int] = []
        fmt = self.data_format

        if fmt == FMT_LEGACY_RLE:
            p = 0
            blen = len(blob)
            while len(out) < n_pix and p < blen:
                b = blob[p]
                p += 1
                if b > 127:
                    if p >= blen:
                        break
                    col = pal[blob[p] % len(pal)]
                    p += 1
                    out.extend([col] * (b - 128))
                else:
                    out.append(pal[b % len(pal)])
        elif fmt == FMT_4BPP:
            for b in blob:
                out.append(pal[(b >> 4) & 0xF])
                out.append(pal[b & 0xF])
                if len(out) >= n_pix:
                    break
        elif fmt == FMT_2BPP:
            for b in blob:
                out.append(pal[(b >> 6) & 3])
                out.append(pal[(b >> 4) & 3])
                out.append(pal[(b >> 2) & 3])
                out.append(pal[b & 3])
                if len(out) >= n_pix:
                    break
        elif fmt == FMT_1BPP:
            for b in blob:
                for bit in (7, 6, 5, 4, 3, 2, 1, 0):
                    out.append(pal[(b >> bit) & 1])
                if len(out) >= n_pix:
                    break
        elif fmt == FMT_8BPP_RAW:
            for b in blob[:n_pix]:
                out.append(pal[b % len(pal)])

        if len(out) < n_pix:
            out.extend([0] * (n_pix - len(out)))
        elif len(out) > n_pix:
            del out[n_pix:]
        return out

    def render_module(self, mod_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> QtGui.QImage:
        if not (0 <= mod_idx < self.num_modules) or not self.palettes:
            return QtGui.QImage()
        pal_idx = max(0, min(pal_idx, len(self.palettes) - 1))
        key = (mod_idx, pal_idx)
        if key in self._mod_cache:
            return self._mod_cache[key]
        w, h = self.mod_w[mod_idx], self.mod_h[mod_idx]
        if w <= 0 or h <= 0:
            return QtGui.QImage()
        pixels = self._decode_pixels(mod_idx, pal_idx)
        raw_bgra = struct.pack(f"<{w * h}I", *pixels)
        img = QtGui.QImage(raw_bgra, w, h, w * 4, QtGui.QImage.Format_ARGB32).copy()
        self._mod_cache[key] = img
        return img

    def render_frame(self, frame_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> tuple[QtGui.QImage, int, int]:
        if self.num_anims > 0 and 0 <= frame_idx < self.num_anims:
            info = self.get_anim_frame_info(frame_idx, 0)
            if info is not None:
                mod_id, _dur, _ox, _oy, fl = info
                img = self.render_module(mod_id, pal_idx)
                if not img.isNull() and fl:
                    # Legacy transform mapping from a_n80.java: 192->1, 128->2, 64->3
                    t_map = {192: 1, 128: 2, 64: 3}
                    t = t_map.get(fl & 0xFF, 0)
                    if t:
                        img = _apply_j2me_transform(img, t)
                return img, 0, 0
        if 0 <= frame_idx < self.num_modules:
            return self.render_module(frame_idx, pal_idx), 0, 0
        return QtGui.QImage(), 0, 0

    def paint_frame_at(self, painter: QtGui.QPainter, frame_idx: int, x: int, y: int, pal_idx: int = 0, use_alpha_map: bool = True) -> None:
        img, ox, oy = self.render_frame(frame_idx, pal_idx=pal_idx)
        if not img.isNull():
            painter.drawImage(x + ox, y + oy, img)

    def get_anim_frame_info(self, anim_idx: int, step_idx: int) -> tuple[int, int, int, int, int] | None:
        if not (0 <= anim_idx < len(self.anim_nframes)):
            return None
        cnt = self.anim_nframes[anim_idx]
        if cnt <= 0:
            return None
        af_idx = self.anim_first[anim_idx] + (step_idx % cnt)
        off = af_idx * 4
        if off + 4 > len(self.aframes_raw):
            return None
        mod_id = self.aframes_raw[off]
        dur = self.aframes_raw[off + 1]
        fl = self.aframes_raw[off + 2]
        return (mod_id, dur, 0, 0, fl)

    def set_palette_color(self, pal_idx: int, color_idx: int, argb: int) -> None:
        if 0 <= pal_idx < len(self.palettes) and 0 <= color_idx < len(self.palettes[pal_idx]):
            self.palettes[pal_idx][color_idx] = argb & 0xFFFFFFFF
            self.clear_cache()

    def replace_module_image(self, mod_idx: int, image: QtGui.QImage, pal_idx: int = 0) -> None:
        if not (0 <= mod_idx < self.num_modules):
            raise ValueError("Invalid module index.")
        w, h = self.mod_w[mod_idx], self.mod_h[mod_idx]
        img = image.convertToFormat(QtGui.QImage.Format_ARGB32)
        if img.width() != w or img.height() != h:
            raise ValueError(f"PNG size ({img.width()}x{img.height()}) must match module ({w}x{h}).")
        pal = self.palettes[pal_idx]
        pal_rgb = [(((c >> 24) & 0xFF), ((c >> 16) & 0xFF), ((c >> 8) & 0xFF), (c & 0xFF)) for c in pal]
        indices: list[int] = []
        for y in range(h):
            for x in range(w):
                p = img.pixel(x, y)
                pa, pr, pg, pb = (p >> 24) & 0xFF, (p >> 16) & 0xFF, (p >> 8) & 0xFF, p & 0xFF
                best_i, best_d = 0, 10**12
                for i, (ca, cr, cg, cb) in enumerate(pal_rgb):
                    if pa < 64 and ca < 64:
                        best_i = i
                        break
                    d = (pr - cr) ** 2 + (pg - cg) ** 2 + (pb - cb) ** 2 + (pa - ca) ** 2 * 2
                    if d < best_d:
                        best_d, best_i = d, i
                indices.append(best_i)
        # Reuse BBD1Sprite encoder logic
        tmp_fmt = FMT_I256RLE if self.data_format == FMT_LEGACY_RLE else self.data_format
        out = bytearray()
        if tmp_fmt == FMT_I256RLE:
            i, n = 0, len(indices)
            while i < n:
                col, run = indices[i] & 0xFF, 1
                while i + run < n and run < 127 and (indices[i + run] & 0xFF) == col:
                    run += 1
                if run >= 2 or col > 127:
                    out.extend((128 + run, col))
                else:
                    out.append(col)
                i += run
        elif tmp_fmt == FMT_4BPP:
            for i in range(0, len(indices), 2):
                out.append(((indices[i] & 0xF) << 4) | (indices[i + 1] & 0xF if i + 1 < len(indices) else 0))
        elif tmp_fmt == FMT_2BPP:
            for i in range(0, len(indices), 4):
                val = 0
                for k in range(4):
                    val |= (indices[i + k] & 3 if i + k < len(indices) else 0) << (6 - k * 2)
                out.append(val)
        elif tmp_fmt == FMT_1BPP:
            for i in range(0, len(indices), 8):
                val = 0
                for k in range(8):
                    val |= (indices[i + k] & 1 if i + k < len(indices) else 0) << (7 - k)
                out.append(val)
        else:
            out.extend(c & 0xFF for c in indices)
        self.mod_blobs[mod_idx] = bytes(out)
        self.clear_cache()

    def to_bytes(self) -> bytes:
        out = bytearray(struct.pack("<HHBB", self.data_format, self._unk_header, self.num_palettes, self.num_colors & 0xFF))
        for pal in self.palettes:
            for argb in pal:
                v = (((argb >> 28) & 0xF) << 12) | (((argb >> 20) & 0xF) << 8) | (((argb >> 12) & 0xF) << 4) | ((argb >> 4) & 0xF)
                out.extend(struct.pack("<H", v))
        out.extend(struct.pack("<H", self.num_modules))
        for i in range(self.num_modules):
            out.extend(struct.pack("<BBbb", self.mod_w[i], self.mod_h[i], self.mod_ox[i], self.mod_oy[i]))
        for blob in self.mod_blobs:
            out.extend(struct.pack("<H", len(blob)))
            out.extend(blob)
        out.extend(struct.pack("<H", self.num_aframes))
        if self.num_aframes > 0:
            out.extend(self.aframes_raw)
        out.extend(struct.pack("<H", len(self.anim_nframes)))
        for cnt, first in zip(self.anim_nframes, self.anim_first):
            out.extend(struct.pack("<HH", cnt, first))
        return bytes(out)

    def render_text(
        self,
        text_bytes: bytes,
        glyph_map: bytes | None = None,
        base_pal: int = 0,
        line_spacing: int | None = None,
        char_spacing: int = 0,
        max_width: int = 0,
    ) -> QtGui.QImage:
        """Render BBD1 Legacy string using a_n80.java font mapping."""
        if self.num_modules == 0 or not self.palettes:
            return QtGui.QImage()
        space_w = self.mod_w[0] + self.mod_ox[0]
        line_h = max(1, self.mod_h[0])
        step_y = line_h + (2 if line_spacing is None else line_spacing)
        base_ox0 = self.mod_ox[0]
        pal_idx = max(0, min(base_pal, len(self.palettes) - 1))

        draws: list[tuple[int, int, int]] = []
        x, y = 0, 0
        for ch in text_bytes:
            if ch == 32:
                x += space_w
                if max_width > 0 and x >= max_width:
                    x, y = 0, y + step_y
                continue
            if ch in (10, 42):  # '\n' or '*' line break
                x, y = 0, y + step_y
                continue
            if ch < 32:
                continue
            if 97 <= ch <= 122:
                ch = ch - 97 + 65
            glyph = _LEGACY_FONT_ACCENTS.get(ch, ch - 32)
            if not (0 <= glyph < self.num_modules):
                continue
            adv = max(1, self.mod_w[glyph] - self.mod_ox[glyph] + base_ox0 + char_spacing)
            if max_width > 0 and x > 0 and x + adv > max_width:
                x, y = 0, y + step_y
            draws.append((glyph, x - self.mod_ox[glyph], y - self.mod_oy[glyph]))
            x += adv

        if not draws:
            return QtGui.QImage()
        min_x = min(d[1] for d in draws)
        min_y = min(d[2] for d in draws)
        max_x = max(d[1] + self.mod_w[d[0]] for d in draws)
        max_y = max(d[2] + self.mod_h[d[0]] for d in draws)
        canvas = QtGui.QImage(max(1, max_x - min_x + 4), max(1, max_y - min_y + 4), QtGui.QImage.Format_ARGB32)
        canvas.fill(0)
        p = QtGui.QPainter(canvas)
        for gid, gx, gy in draws:
            m_img = self.render_module(gid, pal_idx)
            if not m_img.isNull():
                p.drawImage(gx - min_x + 2, gy - min_y + 2, m_img)
        p.end()
        return canvas


# ---------------------------------------------------------------------------
# BBD1 Legacy PNG-Strip Sprite (Nokia 6230i / j_6230i.java)
# ---------------------------------------------------------------------------

class BBD1PngStripSprite:
    """Parser & renderer for 6230i nested-container PNG-strip sprites (J.java)."""

    def __init__(self, data: bytes) -> None:
        self.raw_data = data
        self.alpha_map = None
        self.bs_flags: int = FLAG_BS_PNG_ATLAS
        self.data_format: int = 0
        self.num_colors: int = 0
        self.palettes: list[list[int]] = []

        self.num_modules: int = 0
        self.mod_x: list[int] = []
        self.mod_w: list[int] = []
        self.mod_h: list[int] = []
        self.mod_ox: list[int] = []
        self.mod_oy: list[int] = []

        self.aframe_mod: list[int] = []
        self.aframe_dur: list[int] = []
        self.aframe_flags: list[int] = []
        self.anim_nframes: list[int] = []
        self.anim_first: list[int] = []
        self.frame_nmod: list[int] = []

        self.atlas_images: list[QtGui.QImage] = []
        self._mod_cache: dict[tuple[int, int], QtGui.QImage] = {}
        self._parse(data)

    def _parse(self, data: bytes) -> None:
        if len(data) < 6:
            raise ValueError("PNG-strip sprite too small.")
        num_offsets = struct.unpack_from("<H", data, 0)[0]
        header_size = 2 + num_offsets * 4
        if num_offsets < 3 or len(data) < header_size:
            raise ValueError("Invalid PNG-strip sub-container header.")
        offsets = struct.unpack_from(f"<{num_offsets}I", data, 2)

        entries: list[bytes] = []
        for i in range(num_offsets - 1):
            s = header_size + offsets[i]
            e = header_size + offsets[i + 1]
            entries.append(data[s:e] if 0 <= s <= e <= len(data) else b"")

        # Entry 0: module & animation metadata
        meta = entries[0]
        pos = 0
        self.num_modules = struct.unpack_from("<H", meta, pos)[0]
        pos += 2
        cur_x = 0
        for _ in range(self.num_modules):
            w, h, ox, oy = struct.unpack_from("<BBbb", meta, pos)
            pos += 4
            self.mod_x.append(cur_x)
            self.mod_w.append(w)
            self.mod_h.append(h)
            self.mod_ox.append(ox)
            self.mod_oy.append(oy)
            cur_x += w

        if pos + 2 <= len(meta):
            n_anims = meta[pos]
            pos += 2  # n_anims + total_aframes
            for _ in range(n_anims):
                if pos >= len(meta):
                    break
                cnt = meta[pos]
                pos += 1
                self.anim_nframes.append(cnt)
                self.anim_first.append(len(self.aframe_mod))
                for _k in range(cnt):
                    if pos + 5 > len(meta):
                        break
                    mid = meta[pos]
                    dur = (meta[pos + 2] + 5) // 6
                    fl = meta[pos + 3]
                    pos += 5
                    self.aframe_mod.append(mid)
                    self.aframe_dur.append(dur)
                    self.aframe_flags.append(fl)

        # Entries 1..N: one horizontal PNG strip per palette
        for blob in entries[1:]:
            if blob:
                img = QtGui.QImage.fromData(blob, "PNG")
                if not img.isNull():
                    self.atlas_images.append(img.convertToFormat(QtGui.QImage.Format_ARGB32))

        self.frame_nmod = [1] * self.num_modules

    @property
    def num_palettes(self) -> int:
        return len(self.atlas_images)

    @property
    def num_frames(self) -> int:
        return self.num_anims if self.num_anims > 0 else self.num_modules

    @property
    def num_anims(self) -> int:
        return len(self.anim_nframes)

    def render_module(self, mod_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> QtGui.QImage:
        if not (0 <= mod_idx < self.num_modules) or not self.atlas_images:
            return QtGui.QImage()
        pal_idx = max(0, min(pal_idx, len(self.atlas_images) - 1))
        key = (mod_idx, pal_idx)
        if key in self._mod_cache:
            return self._mod_cache[key]
        w, h = self.mod_w[mod_idx], self.mod_h[mod_idx]
        if w <= 0 or h <= 0:
            return QtGui.QImage()
        img = self.atlas_images[pal_idx].copy(self.mod_x[mod_idx], 0, w, h)
        self._mod_cache[key] = img
        return img

    def render_frame(self, frame_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> tuple[QtGui.QImage, int, int]:
        if self.num_anims > 0 and 0 <= frame_idx < self.num_anims:
            info = self.get_anim_frame_info(frame_idx, 0)
            if info is not None:
                mod_id, _dur, _ox, _oy, fl = info
                img = self.render_module(mod_id, pal_idx)
                if not img.isNull() and fl:
                    t = {192: 1, 128: 2, 64: 3}.get(fl & 0xFF, 0)
                    if t:
                        img = _apply_j2me_transform(img, t)
                return img, 0, 0
        if 0 <= frame_idx < self.num_modules:
            return self.render_module(frame_idx, pal_idx), 0, 0
        return QtGui.QImage(), 0, 0

    def paint_frame_at(self, painter: QtGui.QPainter, frame_idx: int, x: int, y: int, pal_idx: int = 0, use_alpha_map: bool = True) -> None:
        img, ox, oy = self.render_frame(frame_idx, pal_idx=pal_idx)
        if not img.isNull():
            painter.drawImage(x + ox, y + oy, img)

    def get_anim_frame_info(self, anim_idx: int, step_idx: int) -> tuple[int, int, int, int, int] | None:
        if not (0 <= anim_idx < self.num_anims):
            return None
        cnt = self.anim_nframes[anim_idx]
        if cnt <= 0:
            return None
        idx = self.anim_first[anim_idx] + (step_idx % cnt)
        if idx >= len(self.aframe_mod):
            return None
        return (self.aframe_mod[idx], self.aframe_dur[idx], 0, 0, self.aframe_flags[idx])

    def render_text(
        self,
        text_bytes: bytes,
        glyph_map: bytes | None = None,
        base_pal: int = 0,
        line_spacing: int | None = None,
        char_spacing: int = 0,
        max_width: int = 0,
    ) -> QtGui.QImage:
        if self.num_modules == 0 or not self.atlas_images:
            return QtGui.QImage()
        space_w = self.mod_w[0] + self.mod_ox[0]
        line_h = max(1, self.mod_h[0])
        step_y = line_h + (2 if line_spacing is None else line_spacing)
        base_ox0 = self.mod_ox[0]
        pal_idx = max(0, min(base_pal, len(self.atlas_images) - 1))

        draws: list[tuple[int, int, int]] = []
        x, y = 0, 0
        for ch in text_bytes:
            if ch == 32:
                x += space_w
                if max_width > 0 and x >= max_width:
                    x, y = 0, y + step_y
                continue
            if ch in (10, 42):
                x, y = 0, y + step_y
                continue
            if ch < 32:
                continue
            if 97 <= ch <= 122:
                ch = ch - 97 + 65
            glyph = ch - 32
            if not (0 <= glyph < self.num_modules):
                continue
            adv = max(1, self.mod_w[glyph] - self.mod_ox[glyph] + base_ox0 + char_spacing)
            if max_width > 0 and x > 0 and x + adv > max_width:
                x, y = 0, y + step_y
            draws.append((glyph, x - self.mod_ox[glyph], y - self.mod_oy[glyph]))
            x += adv

        if not draws:
            return QtGui.QImage()
        min_x = min(d[1] for d in draws)
        min_y = min(d[2] for d in draws)
        max_x = max(d[1] + self.mod_w[d[0]] for d in draws)
        max_y = max(d[2] + self.mod_h[d[0]] for d in draws)
        canvas = QtGui.QImage(max(1, max_x - min_x + 4), max(1, max_y - min_y + 4), QtGui.QImage.Format_ARGB32)
        canvas.fill(0)
        p = QtGui.QPainter(canvas)
        for gid, gx, gy in draws:
            m_img = self.render_module(gid, pal_idx)
            if not m_img.isNull():
                p.drawImage(gx - min_x + 2, gy - min_y + 2, m_img)
        p.end()
        return canvas


# ---------------------------------------------------------------------------
# BBD1 Legacy PAK Sprite (Samsung SGH-E370 / a_sghe370.java)
# ---------------------------------------------------------------------------

_E370_IDAT_HDR = bytes([73, 68, 65, 84, 120, 156, 1])
_E370_IEND = bytes([0, 0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130])
_E370_FONT_MAP = (
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 1, 0, 3, 4, 0, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26,
    0, 0, 29, 0, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51,
    52, 53, 54, 55, 56, 57, 58, 0, 0, 0, 0, 0, 0, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45,
    46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 66, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 65, 72, 59, 0, 0, 68, 0, 0, 71, 75,
    62, 0, 0, 74, 61, 0, 0, 0, 64, 73, 60, 0, 0, 69, 0, 0, 76, 63, 0, 70, 0, 0, 67, 72, 59, 0, 0, 68,
    0, 0, 71, 75, 62, 0, 0, 74, 61, 0, 0, 0, 64, 73, 60, 0, 0, 69, 0, 0, 76, 60, 0, 70, 0, 0, 0,
)


class BBD1PakSprite:
    """Parser & renderer for SGH-E370 /s.pak & /f.pak sprites (a_sghe370.java)."""

    def __init__(self, data: bytes) -> None:
        self.raw_data = data
        self.alpha_map = None
        self.bs_flags: int = FLAG_BS_PNG_ATLAS
        self.data_format: int = 0
        self.num_colors: int = 0
        self.palettes: list[list[int]] = []

        self.num_modules: int = 0
        self.mod_w: list[int] = []
        self.mod_h: list[int] = []
        self.mod_ox: list[int] = []
        self.mod_oy: list[int] = []

        self.aframe_mod: list[int] = []
        self.aframe_dur: list[int] = []
        self.aframe_flags: list[int] = []
        self.anim_nframes: list[int] = []
        self.anim_first: list[int] = []
        self.frame_nmod: list[int] = []

        self.images: list[list[QtGui.QImage]] = []
        self._parse(data)

    def _parse(self, data: bytes) -> None:
        pos = 0
        self.num_modules = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        for _ in range(self.num_modules):
            w, h, ox, oy = struct.unpack_from("<BBbb", data, pos)
            pos += 4
            self.mod_w.append(w)
            self.mod_h.append(h)
            self.mod_ox.append(ox)
            self.mod_oy.append(oy)

        n_anims = data[pos]
        pos += 2  # n_anims + total_aframes
        for _ in range(n_anims):
            cnt = data[pos]
            pos += 1
            self.anim_nframes.append(cnt)
            self.anim_first.append(len(self.aframe_mod))
            for _k in range(cnt):
                mid = data[pos]
                dur = (data[pos + 2] + 5) // 6
                fl = data[pos + 3]
                pos += 5
                self.aframe_mod.append(mid)
                self.aframe_dur.append(dur)
                self.aframe_flags.append(fl)

        c = bytearray(data[pos:])
        plte_len = struct.unpack_from(">I", c, 33)[0]
        g_off = plte_len + 58
        num_pals = c[g_off] + 1
        mod_offs: list[int] = []
        cur = g_off + 1 + (num_pals - 1) * (plte_len + 4)
        for i in range(self.num_modules):
            mod_offs.append(cur)
            raw_len = (self.mod_w[i] + 1) * self.mod_h[i]
            if raw_len & 1:
                raw_len += 1
            cur += (raw_len >> 1) + 12

        self.images = []
        for p_idx in range(num_pals):
            if p_idx > 0:
                p_off = g_off + 1 + (p_idx - 1) * (plte_len + 4)
                c[41 : 41 + plte_len + 4] = c[p_off : p_off + plte_len + 4]
            pal_imgs: list[QtGui.QImage] = []
            for m_idx in range(self.num_modules):
                w, h = self.mod_w[m_idx], self.mod_h[m_idx]
                if w <= 0 or h <= 0:
                    pal_imgs.append(QtGui.QImage())
                    continue
                n4 = (w + 1) * h
                n5 = n4 + 11
                n6 = mod_offs[m_idx]
                png = bytearray(g_off + n5 + 24)
                png[0:g_off] = c[0:g_off]
                png[16:20] = struct.pack(">I", w)
                png[20:24] = struct.pack(">I", h)
                png[29:33] = c[n6 : n6 + 4]
                png[g_off : g_off + 4] = struct.pack(">I", n5)
                png[g_off + 4 : g_off + 11] = _E370_IDAT_HDR
                png[g_off + 11 : g_off + 15] = struct.pack("<HH", n4 & 0xFFFF, (~n4) & 0xFFFF)
                packed_len = (n4 + 1) >> 1
                dst = g_off + 15
                for b in c[n6 + 12 : n6 + 12 + packed_len]:
                    png[dst] = (b >> 4) & 0xF
                    png[dst + 1] = b & 0xF
                    dst += 2
                png[g_off + n5 + 4 : g_off + n5 + 12] = c[n6 + 4 : n6 + 12]
                png[g_off + n5 + 12 : g_off + n5 + 24] = _E370_IEND
                img = QtGui.QImage.fromData(bytes(png), "PNG")
                pal_imgs.append(img.convertToFormat(QtGui.QImage.Format_ARGB32) if not img.isNull() else QtGui.QImage())
            self.images.append(pal_imgs)
        self.frame_nmod = [1] * self.num_modules

    def merge_subsprites(self, merge_table: bytes, others: list[BBD1PakSprite | None]) -> None:
        """Replicate g_sghe370.a(n, b, base_idx) to merge split sub-sprites into palette 0."""
        if not self.images or not merge_table:
            return
        counters = [0] * (len(others) + 1)
        for i, src_id in enumerate(merge_table):
            if src_id > 0 and src_id <= len(others):
                sp = others[src_id - 1]
                k = counters[src_id]
                if sp is not None and sp.images and k < len(sp.images[0]) and i < len(self.images[0]):
                    self.images[0][i] = sp.images[0][k]
                counters[src_id] = k + 1

    @property
    def num_palettes(self) -> int:
        return len(self.images)

    @property
    def num_frames(self) -> int:
        return self.num_anims if self.num_anims > 0 else self.num_modules

    @property
    def num_anims(self) -> int:
        return len(self.anim_nframes)

    def render_module(self, mod_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> QtGui.QImage:
        if not self.images or not (0 <= mod_idx < self.num_modules):
            return QtGui.QImage()
        pal_idx = max(0, min(pal_idx, len(self.images) - 1))
        return self.images[pal_idx][mod_idx]

    def render_frame(self, frame_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> tuple[QtGui.QImage, int, int]:
        if self.num_anims > 0 and 0 <= frame_idx < self.num_anims:
            info = self.get_anim_frame_info(frame_idx, 0)
            if info is not None:
                return self.render_module(info[0], pal_idx), 0, 0
        if 0 <= frame_idx < self.num_modules:
            return self.render_module(frame_idx, pal_idx), 0, 0
        return QtGui.QImage(), 0, 0

    def paint_frame_at(self, painter: QtGui.QPainter, frame_idx: int, x: int, y: int, pal_idx: int = 0, use_alpha_map: bool = True) -> None:
        img, ox, oy = self.render_frame(frame_idx, pal_idx=pal_idx)
        if not img.isNull():
            painter.drawImage(x + ox, y + oy, img)

    def get_anim_frame_info(self, anim_idx: int, step_idx: int) -> tuple[int, int, int, int, int] | None:
        if not (0 <= anim_idx < self.num_anims):
            return None
        cnt = self.anim_nframes[anim_idx]
        if cnt <= 0:
            return None
        idx = self.anim_first[anim_idx] + (step_idx % cnt)
        if idx >= len(self.aframe_mod):
            return None
        return (self.aframe_mod[idx], self.aframe_dur[idx], 0, 0, self.aframe_flags[idx])

    def render_text(
        self,
        text_bytes: bytes,
        glyph_map: bytes | None = None,
        base_pal: int = 0,
        line_spacing: int | None = None,
        char_spacing: int = 0,
        max_width: int = 0,
    ) -> QtGui.QImage:
        if self.num_modules == 0 or not self.images:
            return QtGui.QImage()
        space_w = self.mod_w[0] + self.mod_ox[0]
        line_h = max(1, self.mod_h[0])
        step_y = line_h + (2 if line_spacing is None else line_spacing)
        base_ox0 = self.mod_ox[0]
        pal_idx = max(0, min(base_pal, len(self.images) - 1))

        draws: list[tuple[int, int, int]] = []
        x, y = 0, 0
        for ch in text_bytes:
            if ch == 32:
                x += space_w
                if max_width > 0 and x >= max_width:
                    x, y = 0, y + step_y
                continue
            if ch in (10, 42):
                x, y = 0, y + step_y
                continue
            if ch < 32:
                continue
            glyph = _E370_FONT_MAP[ch] if ch < len(_E370_FONT_MAP) else 0
            if not (0 <= glyph < self.num_modules):
                continue
            adv = max(1, self.mod_w[glyph] - self.mod_ox[glyph] + base_ox0 + char_spacing)
            if max_width > 0 and x > 0 and x + adv > max_width:
                x, y = 0, y + step_y
            draws.append((glyph, x - self.mod_ox[glyph], y - self.mod_oy[glyph]))
            x += adv

        if not draws:
            return QtGui.QImage()
        min_x = min(d[1] for d in draws)
        min_y = min(d[2] for d in draws)
        max_x = max(d[1] + self.mod_w[d[0]] for d in draws)
        max_y = max(d[2] + self.mod_h[d[0]] for d in draws)
        canvas = QtGui.QImage(max(1, max_x - min_x + 4), max(1, max_y - min_y + 4), QtGui.QImage.Format_ARGB32)
        canvas.fill(0)
        p = QtGui.QPainter(canvas)
        for gid, gx, gy in draws:
            m_img = self.render_module(gid, pal_idx)
            if not m_img.isNull():
                p.drawImage(gx - min_x + 2, gy - min_y + 2, m_img)
        p.end()
        return canvas


# ---------------------------------------------------------------------------
# BBD1 Legacy /file.c Sprite (Motorola C380 / a.java)
# ---------------------------------------------------------------------------

class BBD1FileCSprite:
    """Parser & renderer for Motorola C380 /file.c PNG + metadata pairs."""

    def __init__(self, img_blob: bytes, meta_blob: bytes = b"") -> None:
        self.raw_data = img_blob
        self.alpha_map = None
        self.bs_flags: int = FLAG_BS_PNG_ATLAS
        self.data_format: int = 0
        self.num_colors: int = 0
        self.palettes: list[list[int]] = []

        self.num_modules: int = 0
        self.mod_x: list[int] = []
        self.mod_y: list[int] = []
        self.mod_w: list[int] = []
        self.mod_h: list[int] = []
        self.mod_ox: list[int] = []
        self.mod_oy: list[int] = []

        self.aframes_raw: bytes = b""
        self.anim_nframes: list[int] = []
        self.anim_first: list[int] = []
        self.frame_nmod: list[int] = []

        img = QtGui.QImage.fromData(img_blob, "PNG")
        self.atlas: QtGui.QImage = img.convertToFormat(QtGui.QImage.Format_ARGB32) if not img.isNull() else QtGui.QImage()
        self._mod_cache: dict[int, QtGui.QImage] = {}
        self._parse_meta(meta_blob)

    def _parse_meta(self, meta: bytes) -> None:
        if not meta:
            if not self.atlas.isNull():
                self.num_modules = 1
                self.mod_x, self.mod_y = [0], [0]
                self.mod_w, self.mod_h = [self.atlas.width()], [self.atlas.height()]
                self.mod_ox, self.mod_oy = [0], [0]
                self.frame_nmod = [1]
            return
        pos = 0
        s = struct.unpack_from("<H", meta, pos)[0]
        pos += 2
        self.num_modules = s // 4
        for i in range(self.num_modules):
            w, h, ox, oy = struct.unpack_from("<BBbb", meta, pos + i * 4)
            self.mod_w.append(w)
            self.mod_h.append(h)
            self.mod_ox.append(ox)
            self.mod_oy.append(oy)
        pos += s

        s2 = struct.unpack_from("<H", meta, pos)[0]
        pos += 2
        for i in range(0, s2 - 1, 2):
            self.anim_nframes.append(meta[pos + i])
            self.anim_first.append(meta[pos + i + 1])
        pos += s2

        n6 = struct.unpack_from("<H", meta, pos)[0]
        pos += 2
        self.aframes_raw = meta[pos : pos + n6]
        pos += n6

        for i in range(self.num_modules):
            if pos + 2 <= len(meta):
                self.mod_x.append(meta[pos])
                self.mod_y.append(meta[pos + 1])
                pos += 2
            else:
                self.mod_x.append(0)
                self.mod_y.append(0)
        self.frame_nmod = [1] * self.num_modules

    @property
    def num_palettes(self) -> int:
        return 1 if not self.atlas.isNull() else 0

    @property
    def num_frames(self) -> int:
        return self.num_anims if self.num_anims > 0 else self.num_modules

    @property
    def num_anims(self) -> int:
        return len(self.anim_nframes)

    def render_module(self, mod_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> QtGui.QImage:
        if self.atlas.isNull() or not (0 <= mod_idx < self.num_modules):
            return QtGui.QImage()
        if mod_idx in self._mod_cache:
            return self._mod_cache[mod_idx]
        w, h = self.mod_w[mod_idx], self.mod_h[mod_idx]
        if w <= 0 or h <= 0:
            return QtGui.QImage()
        img = self.atlas.copy(self.mod_x[mod_idx], self.mod_y[mod_idx], w, h)
        self._mod_cache[mod_idx] = img
        return img

    def render_frame(self, frame_idx: int, pal_idx: int = 0, use_alpha_map: bool = True) -> tuple[QtGui.QImage, int, int]:
        if self.num_anims > 0 and 0 <= frame_idx < self.num_anims:
            info = self.get_anim_frame_info(frame_idx, 0)
            if info is not None:
                return self.render_module(info[0], pal_idx), 0, 0
        if 0 <= frame_idx < self.num_modules:
            return self.render_module(frame_idx, pal_idx), 0, 0
        return QtGui.QImage(), 0, 0

    def paint_frame_at(self, painter: QtGui.QPainter, frame_idx: int, x: int, y: int, pal_idx: int = 0, use_alpha_map: bool = True) -> None:
        img, ox, oy = self.render_frame(frame_idx, pal_idx=pal_idx)
        if not img.isNull():
            painter.drawImage(x + ox, y + oy, img)

    def get_anim_frame_info(self, anim_idx: int, step_idx: int) -> tuple[int, int, int, int, int] | None:
        if not (0 <= anim_idx < self.num_anims):
            return None
        cnt = self.anim_nframes[anim_idx]
        if cnt <= 0:
            return None
        off = (self.anim_first[anim_idx] + (step_idx % cnt)) * 4
        if off + 4 > len(self.aframes_raw):
            return None
        return (self.aframes_raw[off], self.aframes_raw[off + 1], 0, 0, self.aframes_raw[off + 2])

    def render_text(
        self,
        text_bytes: bytes,
        glyph_map: bytes | None = None,
        base_pal: int = 0,
        line_spacing: int | None = None,
        char_spacing: int = 0,
        max_width: int = 0,
    ) -> QtGui.QImage:
        if self.num_modules == 0 or self.atlas.isNull():
            return QtGui.QImage()
        space_w = self.mod_w[0] + self.mod_ox[0]
        line_h = max(1, self.mod_h[0])
        step_y = line_h + (2 if line_spacing is None else line_spacing)
        base_ox0 = self.mod_ox[0]

        draws: list[tuple[int, int, int]] = []
        x, y = 0, 0
        for ch in text_bytes:
            if ch == 32:
                x += space_w
                if max_width > 0 and x >= max_width:
                    x, y = 0, y + step_y
                continue
            if ch in (10, 42):
                x, y = 0, y + step_y
                continue
            if ch < 32:
                continue
            if 97 <= ch <= 122:
                ch = ch - 97 + 65
            glyph = ch - 32
            if not (0 <= glyph < self.num_modules):
                continue
            adv = max(1, self.mod_w[glyph] - self.mod_ox[glyph] + base_ox0 + char_spacing)
            if max_width > 0 and x > 0 and x + adv > max_width:
                x, y = 0, y + step_y
            draws.append((glyph, x - self.mod_ox[glyph], y - self.mod_oy[glyph]))
            x += adv

        if not draws:
            return QtGui.QImage()
        min_x = min(d[1] for d in draws)
        min_y = min(d[2] for d in draws)
        max_x = max(d[1] + self.mod_w[d[0]] for d in draws)
        max_y = max(d[2] + self.mod_h[d[0]] for d in draws)
        canvas = QtGui.QImage(max(1, max_x - min_x + 4), max(1, max_y - min_y + 4), QtGui.QImage.Format_ARGB32)
        canvas.fill(0)
        p = QtGui.QPainter(canvas)
        for gid, gx, gy in draws:
            m_img = self.render_module(gid, 0)
            if not m_img.isNull():
                p.drawImage(gx - min_x + 2, gy - min_y + 2, m_img)
        p.end()
        return canvas


def load_legacy_sprite(data: bytes):
    """Auto-detect between 6230i PNG-strip, SGH-E370 PAK-PNG, and N80 indexed .bsprite."""
    if len(data) >= 14:
        n_off = struct.unpack_from("<H", data, 0)[0]
        hdr = 2 + n_off * 4
        if 3 <= n_off <= 64 and hdr < len(data):
            off1 = hdr + struct.unpack_from("<I", data, 6)[0]
            if off1 + 8 <= len(data) and data[off1 : off1 + 8] == b"\x89PNG\r\n\x1a\n":
                return BBD1PngStripSprite(data)
        # SGH-E370: embedded PNG header appears right after module & anim tables
        if b"\x89PNG\r\n\x1a\n" in data:
            return BBD1PakSprite(data)
    return BBD1LegacySprite(data)
