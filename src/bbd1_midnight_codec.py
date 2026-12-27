from __future__ import annotations

from dataclasses import dataclass
import lzma
import os
import re
import struct
import unicodedata
from typing import Any

from Qt import QtCore, QtGui

from src.bbd1_legacy_codec import (
    BBD1LegacyLevel,
    read_levels_dat,
    write_levels_dat,
)


# ---------------------------------------------------------------------------
# Block Breaker Deluxe: Midnight Challenge (PC) codecs
#
# The PC release stores its data in three flat files instead of J2ME archives:
#   * levels.dat  - same binary level blobs as the Legacy J2ME /levels.dat
#   * strings.str - uint32 count + [uint32 char_count][UTF-16LE chars + NUL]
#   * image.res   - "GLPK" container: LZMA-compressed resources indexed by a
#                   name hash (hash = hash*31 + char, '/' normalised to '\')
# ---------------------------------------------------------------------------

GLPK_MAGIC = b"GLPK"
BBM_MAGIC = b"BBM"

LEVELS_FILENAME = "levels.dat"
STRINGS_FILENAME = "strings.str"
IMAGE_RES_FILENAME = "image.res"
EXE_FILENAME = "bbd_mc.exe"


# ---------------------------------------------------------------------------
# levels.dat (compatible with BBD1LegacyLevel)
# ---------------------------------------------------------------------------

MidnightLevel = BBD1LegacyLevel


def read_midnight_levels(raw: bytes) -> list[bytes]:
    return read_levels_dat(raw)


def write_midnight_levels(entries: list[bytes]) -> bytes:
    return write_levels_dat(entries)


# ---------------------------------------------------------------------------
# strings.str (UTF-16LE string table)
# ---------------------------------------------------------------------------

def parse_midnight_strings(raw: bytes) -> list[bytes]:
    """Parse strings.str into a list of UTF-16LE byte strings (without trailing NUL)."""
    if len(raw) < 4:
        return []
    count = struct.unpack_from("<I", raw, 0)[0]
    pos = 4
    entries: list[bytes] = []
    for _ in range(count):
        if pos + 4 > len(raw):
            break
        chars = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        byte_len = chars * 2
        blob = raw[pos : pos + byte_len]
        pos += byte_len
        if blob.endswith(b"\x00\x00"):
            blob = blob[:-2]
        entries.append(blob)
    return entries


def build_midnight_strings(entries: list[bytes]) -> bytes:
    """Serialize UTF-16LE byte strings back into strings.str format."""
    out = bytearray(struct.pack("<I", len(entries)))
    for entry in entries:
        if len(entry) % 2:
            entry = entry + b"\x00"
        # Length field includes the terminating UTF-16 NUL character.
        chars = (len(entry) // 2) + 1
        out.extend(struct.pack("<I", chars))
        out.extend(entry)
        out.extend(b"\x00\x00")
    return bytes(out)


def decode_midnight_string_text(blob: bytes) -> str:
    return blob.decode("utf-16le", errors="replace")


def encode_midnight_string_text(text: str) -> bytes:
    return text.encode("utf-16le", errors="replace")


# ---------------------------------------------------------------------------
# GLPK container (image.res)
# ---------------------------------------------------------------------------

def hash_resource_name(name: str) -> int:
    """Gameloft PC resource name hash (31*magic, '/' == '\\\\')."""
    value = 0
    for ch in name:
        if ch == "/":
            ch = "\\"
        code = ord(ch)
        # Assembly uses a signed byte extension.
        if code >= 128:
            code -= 256
        value = (value * 31 + code) & 0xFFFFFFFF
    return value


@dataclass
class GlpkEntry:
    name_hash: int
    data: bytes
    raw_chunk: bytes


def decode_glpk_chunk(chunk: bytes) -> bytes:
    """Decode one GLPK resource: uint32 size + LZMA props + raw LZMA1 stream."""
    if len(chunk) < 6:
        raise ValueError(f"GLPK entry too small ({len(chunk)} bytes).")
    expected_size = struct.unpack_from("<I", chunk, 0)[0]
    props = chunk[4]
    if props >= 225:
        raise ValueError(f"Invalid LZMA properties byte 0x{props:02x}.")
    lc = props % 9
    rem = props // 9
    lp = rem % 5
    pb = rem // 5
    if pb > 4:
        raise ValueError(f"Invalid LZMA properties byte 0x{props:02x}.")
    decomp = lzma.LZMADecompressor(
        format=lzma.FORMAT_RAW,
        filters=[{
            "id": lzma.FILTER_LZMA1,
            "lc": lc,
            "lp": lp,
            "pb": pb,
            "dict_size": 1 << 24,
        }],
    )
    out = decomp.decompress(chunk[5:], max_length=expected_size) if expected_size else b""
    # Some resource types carry a non-BBM payload with one extra byte in the
    # stream; the header size is authoritative.
    return out[:expected_size]


def encode_glpk_chunk(data: bytes) -> bytes:
    """Encode a payload as a GLPK LZMA resource chunk."""
    props = 0x5D  # lc=3, lp=0, pb=2 (standard LZMA default)
    compressed = lzma.compress(
        data,
        format=lzma.FORMAT_RAW,
        filters=[{
            "id": lzma.FILTER_LZMA1,
            "dict_size": 1 << 24,
            "lc": 3,
            "lp": 0,
            "pb": 2,
        }],
    )
    return struct.pack("<I", len(data)) + bytes([props]) + compressed


class GlpkArchive:
    """Read/write access to a GLPK image.res container."""

    def __init__(self, entries: list[GlpkEntry] | None = None) -> None:
        self.entries: list[GlpkEntry] = entries or []

    @classmethod
    def from_bytes(cls, raw: bytes) -> GlpkArchive:
        if len(raw) < 8 or raw[:4] != GLPK_MAGIC:
            raise ValueError("Not a GLPK archive (missing 'GLPK' magic).")
        count = struct.unpack_from("<I", raw, 4)[0]
        dir_size = 8 + (count + 1) * 8
        if count == 0 or len(raw) < dir_size:
            raise ValueError(f"Invalid GLPK directory (count={count}, size={len(raw)}).")
        pairs = [struct.unpack_from("<II", raw, 8 + i * 8) for i in range(count + 1)]
        entries: list[GlpkEntry] = []
        for i in range(count):
            name_hash = pairs[i][0]
            start = pairs[i][1]
            end = pairs[i + 1][1]
            if start > len(raw) or end < start or end > len(raw):
                raise ValueError(f"GLPK entry {i} out of bounds ({start}..{end}).")
            chunk = raw[start:end]
            entries.append(GlpkEntry(name_hash=name_hash, data=decode_glpk_chunk(chunk), raw_chunk=chunk))
        return cls(entries)

    @classmethod
    def read_file(cls, path: str) -> GlpkArchive:
        with open(path, "rb") as f:
            return cls.from_bytes(f.read())

    def decoded_payloads(self) -> list[bytes]:
        return [entry.data for entry in self.entries]

    def build_bytes(self, payloads: list[bytes] | None = None) -> bytes:
        """Serialize back to image.res, reusing original compressed chunks when unchanged."""
        if payloads is None:
            payloads = [entry.data for entry in self.entries]
        if len(payloads) != len(self.entries):
            raise ValueError("image.res entry count mismatch.")
        chunks: list[bytes] = []
        for entry, payload in zip(self.entries, payloads):
            if payload == entry.data:
                chunks.append(entry.raw_chunk)
            else:
                chunks.append(encode_glpk_chunk(payload))

        count = len(self.entries)
        header_size = 8 + (count + 1) * 8
        out = bytearray()
        out.extend(GLPK_MAGIC)
        out.extend(struct.pack("<I", count))
        offset = header_size
        for entry, chunk in zip(self.entries, chunks):
            out.extend(struct.pack("<II", entry.name_hash, offset))
            offset += len(chunk)
        out.extend(struct.pack("<II", 0, offset))
        for chunk in chunks:
            out.extend(chunk)
        return bytes(out)

    def write_file(self, path: str, payloads: list[bytes] | None = None) -> int:
        blob = self.build_bytes(payloads)
        with open(path, "wb") as f:
            f.write(blob)
        return len(blob)


def discover_midnight_resource_names(game_dir: str) -> dict[int, str]:
    """Best-effort recovery of resource paths by hashing strings from bbd_mc.exe."""
    exe_path = os.path.join(game_dir, EXE_FILENAME)
    names: dict[int, str] = {}
    if not os.path.isfile(exe_path):
        return names
    try:
        with open(exe_path, "rb") as f:
            raw = f.read()
    except OSError:
        return names

    candidates: set[str] = set()
    for match in re.finditer(rb"[ -~]{2,}", raw):
        text = match.group().decode("latin-1")
        candidates.add(text)
        candidates.add("\\" + text.lstrip("\\/"))
        candidates.add("/" + text.lstrip("\\/"))
    for match in re.finditer(rb"\\[A-Za-z0-9_./ -]{1,80}", raw):
        text = match.group().decode("latin-1")
        candidates.add(text)
        candidates.add(text.replace("\\", "/"))

    for name in candidates:
        if not name:
            continue
        h = hash_resource_name(name)
        # Prefer the form that starts with a path separator and has an extension.
        current = names.get(h)
        if current is None or (name.startswith("\\") and not current.startswith("\\")):
            names[h] = name
    return names


# ---------------------------------------------------------------------------
# BBM image format used inside image.res
# ---------------------------------------------------------------------------

@dataclass
class BbmImage:
    width: int
    height: int
    bpp: int          # 24 or 32
    flag: int
    pixels: bytes     # raw BGR / BGRA rows


def parse_bbm(raw: bytes) -> BbmImage:
    """Parse a BBM image: 'BBM' + depth byte + flags + u16 width + u16 height + pixels."""
    if len(raw) < 9 or raw[:3] != BBM_MAGIC:
        raise ValueError("Not a BBM image.")
    depth = raw[3]
    if depth == 0x20:
        bpp = 32
    elif depth == 0x18:
        bpp = 24
    else:
        raise ValueError(f"Unsupported BBM depth byte 0x{depth:02x}.")
    flag = raw[4]
    width, height = struct.unpack_from("<HH", raw, 5)
    expected = width * height * (bpp // 8)
    pixels = raw[9 : 9 + expected]
    if len(pixels) < expected:
        raise ValueError(
            f"Truncated BBM image: expected {expected} pixel bytes for {width}x{height}, got {len(pixels)}."
        )
    return BbmImage(width=width, height=height, bpp=bpp, flag=flag, pixels=pixels)


def build_bbm(width: int, height: int, bpp: int, pixels: bytes, flag: int = 0) -> bytes:
    if bpp not in (24, 32):
        raise ValueError("BBM output only supports 24 or 32 bpp.")
    expected = width * height * (bpp // 8)
    if len(pixels) != expected:
        raise ValueError(f"Pixel buffer is {len(pixels)} bytes, expected {expected}.")
    depth = 0x20 if bpp == 32 else 0x18
    return (
        BBM_MAGIC
        + bytes([depth, flag & 0xFF])
        + struct.pack("<HH", width, height)
        + pixels
    )


def is_bbm_image(blob: bytes) -> bool:
    return len(blob) >= 9 and blob[:3] == BBM_MAGIC and blob[3] in (0x18, 0x20)


def bbm_to_qimage(blob: bytes, key_magenta: bool = False) -> QtGui.QImage:
    """Decode a BBM image into a QImage, optionally keying out #FF00FF."""
    try:
        info = parse_bbm(blob)
    except Exception:
        return QtGui.QImage()
    if info.bpp == 32:
        img = QtGui.QImage(info.pixels, info.width, info.height, info.width * 4, QtGui.QImage.Format_ARGB32)
        return img.copy()
    img = QtGui.QImage(info.pixels, info.width, info.height, info.width * 3, QtGui.QImage.Format_RGB888)
    img = img.copy().rgbSwapped()
    if key_magenta:
        img = img.convertToFormat(QtGui.QImage.Format_ARGB32)
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.red() > 245 and c.green() < 12 and c.blue() > 245:
                    img.setPixelColor(x, y, QtGui.QColor(0, 0, 0, 0))
    return img


# ---------------------------------------------------------------------------
# Sprite / font atlases stored in image.res
# ---------------------------------------------------------------------------

def parse_sprite_descriptor(raw: bytes) -> list[tuple[int, int, int, int]]:
    """Parse a sprite/font rectangle table: BE uint32 count + [x,y,w,h] uint16 BE."""
    if len(raw) < 4:
        return []
    count = struct.unpack_from(">I", raw, 0)[0]
    rects: list[tuple[int, int, int, int]] = []
    for i in range(count):
        off = 4 + i * 8
        if off + 8 > len(raw):
            break
        x, y, w, h = struct.unpack_from(">4H", raw, off)
        rects.append((x, y, w, h))
    return rects


# Brick artwork atlas (image.res[166] with descriptor image.res[165]).
MIDNIGHT_BRICK_DESC_INDEX = 165
MIDNIGHT_BRICK_IMAGE_INDEX = 166

# Map BBD1 brick IDs to Midnight tile indices.
MIDNIGHT_BRICK_TILE_MAP: dict[int, int] = {
    1: 7,    # Normal brick (pink)
    2: 8,    # Armored brick (green)
    3: 5,    # Bomb / explosive brick (orange)
    4: 6,    # Indestructible / metal (silver)
    6: 9,    # Damaged armored (cracked green)
    9: 11,   # Bonus / cyan brick (blue orb)
    11: 10,  # Damaged heavy armored (cracked green)
    12: 0,   # Directional brick (left)
    13: 1,   # Directional brick (right)
    14: 2,   # Directional brick (top)
    15: 3,   # Directional brick (bottom)
    16: 12,  # Teleport / respawn
    17: 13,  # Regenerating
    18: 14,  # Linked / electric (off)
    19: 17,  # Linked / electric (on)
    20: 16, 21: 16, 22: 16, 24: 16,  # Switches
    23: 8,   # Heavy armored (green)
    25: 4, 26: 18, 27: 15,          # Slot bricks
    28: 11, 29: 11,                    # VS / boss bricks
}


class MidnightBrickSprite:
    """Sprite-like adapter that renders PC brick tiles from the image.res atlas."""

    def __init__(self, tiles: list[QtGui.QImage], tile_w: int, tile_h: int) -> None:
        self.tiles = tiles
        self.tile_w = tile_w
        self.tile_h = tile_h
        self.num_frames = len(tiles)
        self.num_modules = 1
        self.mod_w = [tile_w]
        self.mod_h = [tile_h]
        self.num_palettes = 1

    def render_brick(self, brick_id: int) -> QtGui.QImage:
        idx = MIDNIGHT_BRICK_TILE_MAP.get(brick_id)
        if idx is None:
            return QtGui.QImage()
        if 0 <= idx < len(self.tiles):
            return self.tiles[idx]
        return QtGui.QImage()

    def render_frame(self, frame_idx: int, palette: int = 0):
        if 0 <= frame_idx < len(self.tiles):
            return self.tiles[frame_idx], 0, 0
        return QtGui.QImage(), 0, 0


def build_midnight_brick_sprite(payloads: list[bytes]) -> MidnightBrickSprite | None:
    if len(payloads) <= max(MIDNIGHT_BRICK_DESC_INDEX, MIDNIGHT_BRICK_IMAGE_INDEX):
        return None
    desc = parse_sprite_descriptor(payloads[MIDNIGHT_BRICK_DESC_INDEX])
    atlas_blob = payloads[MIDNIGHT_BRICK_IMAGE_INDEX]
    if not desc or not is_bbm_image(atlas_blob):
        return None
    atlas = bbm_to_qimage(atlas_blob, key_magenta=True)
    if atlas.isNull():
        return None
    tiles: list[QtGui.QImage] = []
    for x, y, w, h in desc:
        tiles.append(atlas.copy(x, y, w, h))
    tile_w, tile_h = desc[0][2], desc[0][3]
    return MidnightBrickSprite(tiles, tile_w, tile_h)


# ---------------------------------------------------------------------------
# Fonts from image.res
# ---------------------------------------------------------------------------

# Glyph index assignments verified against the font atlases.
_STYLED_CHAR_INDEX: dict[str, int] = {}
for _i, _ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _STYLED_CHAR_INDEX[_ch] = _i
for _i, _ch in enumerate("0123456789"):
    _STYLED_CHAR_INDEX[_ch] = 26 + _i
for _ch, _i in {
    ".": 36, "-": 37, ":": 38, "+": 39, "=": 40,
    "!": 41, "?": 42, "/": 45, ",": 46,
}.items():
    _STYLED_CHAR_INDEX[_ch] = _i

_PLAIN_CHAR_INDEX: dict[str, int] = {}
for _i, _ch in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _PLAIN_CHAR_INDEX[_ch] = _i
for _i, _ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _PLAIN_CHAR_INDEX[_ch] = 26 + _i
for _i, _ch in enumerate("0123456789"):
    _PLAIN_CHAR_INDEX[_ch] = 52 + _i
for _ch, _i in {
    ".": 62, ",": 63, ":": 64, "+": 65, "=": 66,
    "!": 67, "?": 68, "\u00a1": 69, "\u00bf": 70,
    "/": 71, "*": 72,
}.items():
    _PLAIN_CHAR_INDEX[_ch] = _i


class MidnightFont:
    """Bitmap font backed by a font atlas + descriptor from image.res."""

    def __init__(
        self,
        name: str,
        image: QtGui.QImage,
        rects: list[tuple[int, int, int, int]],
        plain: bool = False,
    ) -> None:
        self.name = name
        self.image = image
        self.rects = rects
        self.plain = plain
        self.num_palettes = 1
        self.char_map: dict[str, tuple[int, int, int, int]] = {}
        index_map = _PLAIN_CHAR_INDEX if plain else _STYLED_CHAR_INDEX
        for ch, idx in index_map.items():
            if 0 <= idx < len(rects):
                self.char_map[ch] = rects[idx]
        self.space_width = max(4, int(self.line_height() * 0.25))

    def line_height(self) -> int:
        if not self.rects:
            return 16
        return max(h for _x, _y, _w, h in self.rects)

    def _glyph_for_char(self, ch: str) -> tuple[int, int, int, int] | None:
        if ch in self.char_map:
            return self.char_map[ch]
        if not self.plain and "a" <= ch <= "z":
            return self.char_map.get(ch.upper())
        if not self.plain and ord(ch) > 127:
            decomposed = unicodedata.normalize("NFKD", ch)
            base = "".join(c for c in decomposed if not unicodedata.combining(c))
            if base:
                if base in self.char_map:
                    return self.char_map[base]
                if "a" <= base <= "z":
                    return self.char_map.get(base.upper())
        # Accept lowercase in maps that only provide uppercase.
        up = ch.upper()
        if up in self.char_map:
            return self.char_map[up]
        return None

    def _glyph_advance(self, rect: tuple[int, int, int, int]) -> int:
        return rect[2] + max(1, self.line_height() // 24)

    def render_text(
        self,
        raw: bytes | str,
        glyph_map: bytes | None = None,
        base_pal: int = 0,
        max_width: int = 0,
    ) -> QtGui.QImage:
        if isinstance(raw, bytes):
            text = raw.decode("utf-16le", errors="replace")
        else:
            text = str(raw)
        text = text.replace("\x00", "")
        if not text:
            return QtGui.QImage()

        line_h = self.line_height()
        lines: list[list[tuple[str, tuple[int, int, int, int] | None, int]]] = []
        for paragraph in text.split("\n"):
            cur: list[tuple[str, tuple[int, int, int, int] | None, int]] = []
            cur_w = 0
            for ch in paragraph:
                if ch == "\r":
                    continue
                rect = self._glyph_for_char(ch)
                adv = self.space_width if ch == " " else (
                    self._glyph_advance(rect) if rect is not None else self.space_width
                )
                if max_width > 0 and cur and cur_w + adv > max_width:
                    lines.append(cur)
                    cur = []
                    cur_w = 0
                    if ch == " ":
                        continue
                cur.append((ch, rect, adv))
                cur_w += adv
            lines.append(cur)

        total_w = 0
        for line in lines:
            total_w = max(total_w, sum(adv for _ch, _rect, adv in line))
        total_h = max(1, len(lines) * line_h)
        if total_w <= 0:
            return QtGui.QImage()

        out = QtGui.QImage(total_w, total_h, QtGui.QImage.Format_ARGB32)
        out.fill(0)
        painter = QtGui.QPainter(out)
        y = 0
        for line in lines:
            x = 0
            for ch, rect, adv in line:
                if rect is not None:
                    rx, ry, rw, rh = rect
                    painter.drawImage(x, y, self.image.copy(rx, ry, rw, rh))
                x += adv
            y += line_h
        painter.end()
        return out


MIDNIGHT_FONT_SPECS: tuple[tuple[int, str, int, int, bool], ...] = (
    (0, "Large (Pink)", 106, 170, False),
    (1, "Large (Blue)", 106, 171, False),
    (2, "Medium (Pink)", 138, 116, False),
    (3, "Medium (Blue)", 138, 117, False),
    (4, "Small (White)", 137, 114, True),
    (5, "Small (Black)", 137, 115, True),
    (6, "Display (Pink)", 35, 36, False),
)


def build_midnight_fonts(payloads: list[bytes]) -> dict[int, MidnightFont]:
    fonts: dict[int, MidnightFont] = {}
    for font_id, name, desc_idx, img_idx, plain in MIDNIGHT_FONT_SPECS:
        if len(payloads) <= max(desc_idx, img_idx):
            continue
        desc_blob = payloads[desc_idx]
        img_blob = payloads[img_idx]
        if not is_bbm_image(img_blob):
            continue
        rects = parse_sprite_descriptor(desc_blob)
        image = bbm_to_qimage(img_blob, key_magenta=plain and img_blob[3] == 0x18)
        if not rects or image.isNull():
            continue
        fonts[font_id] = MidnightFont(name, image, rects, plain=plain)
    return fonts
