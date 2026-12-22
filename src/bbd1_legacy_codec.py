from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Any

from Qt import QtGui

from src.bbd1_codec import BBD1BonusEntry, describe_level_index


# ---------------------------------------------------------------------------
# Brick, Bonus & Switch catalogs for BBD1 Legacy v1 (h_n80.java / g_n80.java)
# ---------------------------------------------------------------------------

LEGACY_BRICK_LABELS: dict[int, str] = {
    0: "Empty",
    1: "Normal Brick (1 HP)",
    2: "Armored Brick (2 HP)",
    3: "Bomb / Explosive Brick (3x3)",
    4: "Indestructible / Metal (25 hits)",
    6: "Damaged Armored (1 HP)",
    9: "Bonus / Cyan Brick (1 HP)",
    11: "Damaged Heavy Armored (1 HP)",
    12: "Directional Brick (Left)",
    13: "Directional Brick (Right)",
    14: "Directional Brick (Top)",
    15: "Directional Brick (Bottom)",
    16: "Teleport / Respawn Brick",
    17: "Regenerating Brick",
    18: "Linked / Electric Brick (Off)",
    19: "Linked / Electric Brick (On)",
    20: "Switch #1 (triggers 30..38)",
    21: "Switch #2 (triggers 40..48)",
    22: "Switch #3 (triggers 50..58)",
    23: "Heavy Armored Brick (3 HP)",
    24: "Boss Row Switch",
    25: "Slot Brick #1 (Cycling)",
    26: "Slot Brick #2 (Cycling)",
    27: "Slot Brick #3 (Jackpot)",
    28: "VS Multiball Brick",
    29: "VS Paddle Swap Brick",
}

LEGACY_BONUS_LABELS: dict[int, str] = {
    0: "None",
    1: "Extra Life (1-UP)",
    2: "Speed Up",
    3: "Slow Down",
    4: "Magnet / Catch",
    5: "Shrink Paddle",
    6: "Multi-Ball (+2)",
    7: "Expand Paddle",
    8: "Fireball / Power Ball",
    9: "Gravity / Bomb Ball",
    10: "Bottom Shield",
    11: "Ghost / Blink Paddle",
    12: "Cash (+500)",
    13: "Super Ball (Through)",
    14: "Laser",
    20: "Random Bonus (1..13)",
    21: "Special Flag (Respawn Speed)",
    29: "Collectible Gift (+1500)",
}

LEGACY_SWITCH_TARGET_NAMES: tuple[str, ...] = (
    "Normal (1)",
    "Armored (2)",
    "Heavy (23)",
    "Bomb (3)",
    "Dir-L (12)",
    "Dir-R (13)",
    "Dir-T (14)",
    "Dir-B (15)",
    "Clear (0)",
)

LEGACY_SWITCH_SPAWN_BRICKS: tuple[int, ...] = (1, 2, 23, 3, 12, 13, 14, 15, 0)
LEGACY_SWITCH_BONUS_DROPS: tuple[tuple[int, str], ...] = (
    (14, "Laser"),
    (13, "Super Ball"),
    (8, "Fireball"),
    (6, "Multi-Ball"),
)


def legacy_brick_frame_index(brick_id: int) -> int:
    """Map BBD1 Legacy brick ID to its /sprite_bricks.bsprite frame index (h_n80.java)."""
    if brick_id <= 0:
        return -1
    if brick_id in (20, 21, 22, 24):
        return 9   # n5 = 10 -> frame 9
    if brick_id == 23:
        return 1   # n5 = 2 -> frame 1
    if brick_id in (25, 26, 27):
        return brick_id - 6  # n5 = brick_id - 5 -> frame (n5 - 1)
    if brick_id in (28, 29):
        return 8   # n5 = 9 -> frame 8
    return brick_id - 1


def legacy_switch_palette_entries(switch_idx: int) -> list[tuple[int, str, int, int]]:
    """Return [(bonus_id, label, preview_brick_id, preview_bonus_id)] for switch 0..2."""
    base_brick = 30 + 10 * switch_idx
    base_bonus = 60 + 10 * switch_idx
    entries: list[tuple[int, str, int, int]] = [(0, "None (Erase Trigger)", -1, 0)]
    for offset, target_brick in enumerate(LEGACY_SWITCH_SPAWN_BRICKS):
        label = f"Spawn {LEGACY_SWITCH_TARGET_NAMES[offset]}" if target_brick > 0 else "Clear / Remove Brick"
        entries.append((base_brick + offset, label, target_brick, 0))
    for offset, (drop_id, drop_name) in enumerate(LEGACY_SWITCH_BONUS_DROPS):
        entries.append((base_bonus + offset, f"Spawn Bonus ({drop_name})", 9, drop_id))
    return entries


def decode_legacy_switch_action(bonus_id: int, switch_idx: int) -> tuple[int, int] | None:
    """If bonus_id belongs to legacy switch_idx (0..2), return (target_brick_id, spawned_bonus_id)."""
    base_brick = 30 + 10 * switch_idx
    if base_brick <= bonus_id < base_brick + 9:
        return (LEGACY_SWITCH_SPAWN_BRICKS[bonus_id - base_brick], 0)
    base_bonus = 60 + 10 * switch_idx
    if base_bonus <= bonus_id < base_bonus + 4:
        return (9, LEGACY_SWITCH_BONUS_DROPS[bonus_id - base_bonus][0])
    return None


def describe_legacy_bonus_id(bonus_id: int) -> str:
    if bonus_id in LEGACY_BONUS_LABELS:
        return LEGACY_BONUS_LABELS[bonus_id]
    if 30 <= bonus_id < 60:
        sw = (bonus_id - 30) // 10 + 1
        sub = (bonus_id - 30) % 10
        if sub < len(LEGACY_SWITCH_TARGET_NAMES):
            return f"Switch #{sw} -> {LEGACY_SWITCH_TARGET_NAMES[sub]}"
    if 60 <= bonus_id < 90:
        sw = (bonus_id - 60) // 10 + 1
        sub = (bonus_id - 60) % 10
        if sub < len(LEGACY_SWITCH_BONUS_DROPS):
            drop_id, drop_name = LEGACY_SWITCH_BONUS_DROPS[sub]
            return f"Switch #{sw} Bonus -> {drop_name} ({drop_id})"
    return f"Bonus/Trigger #{bonus_id}"


def classify_legacy_bonus_id(bonus_id: int) -> str:
    if 1 <= bonus_id <= 20:
        return "Power-Ups"
    if bonus_id == 29:
        return "Gifts"
    if 30 <= bonus_id < 90:
        return "Switches"
    if bonus_id > 0:
        return "Minigame / Flags"
    return "None"


# ---------------------------------------------------------------------------
# /levels.dat container & level binary codec
# ---------------------------------------------------------------------------

def read_levels_dat(raw: bytes) -> list[bytes]:
    """Parse /levels.dat (uint16 count + uint32[count] start offsets + payloads)."""
    if len(raw) < 2:
        raise ValueError("levels.dat too small.")
    count = struct.unpack_from("<H", raw, 0)[0]
    header_size = 2 + count * 4
    if count == 0 or len(raw) < header_size:
        raise ValueError(f"Invalid levels.dat header (count={count}, size={len(raw)}).")

    offsets = struct.unpack_from(f"<{count}I", raw, 2)
    entries: list[bytes] = []
    for i in range(count):
        start = header_size + offsets[i]
        end = (header_size + offsets[i + 1]) if (i + 1 < count) else len(raw)
        if start > len(raw) or end < start:
            entries.append(b"")
        else:
            entries.append(raw[start:end])
    return entries


def write_levels_dat(entries: list[bytes]) -> bytes:
    """Serialize level blobs back into /levels.dat format."""
    count = len(entries)
    offsets: list[int] = []
    cur = 0
    for blob in entries:
        offsets.append(cur)
        cur += len(blob)
    out = bytearray(struct.pack("<H", count))
    if count > 0:
        out.extend(struct.pack(f"<{count}I", *offsets))
    for blob in entries:
        out.extend(blob)
    return bytes(out)


@dataclass
class BBD1LegacyLevel:
    """Decoded Block Breaker Deluxe 1 Legacy (v1) level from /levels.dat."""

    width: int
    height: int
    bricks: list[list[int]]
    bonuses: list[list[int]]
    offset_x: int = 0
    offset_y: int = 0
    extra_byte: int = 0
    extra_tail: bytes = b""

    def clone(self) -> BBD1LegacyLevel:
        return BBD1LegacyLevel(
            width=self.width,
            height=self.height,
            bricks=[list(r) for r in self.bricks],
            bonuses=[list(r) for r in self.bonuses],
            offset_x=self.offset_x,
            offset_y=self.offset_y,
            extra_byte=self.extra_byte,
            extra_tail=self.extra_tail,
        )

    def resize(self, new_w: int, new_h: int) -> None:
        new_w = max(1, min(32, int(new_w)))
        new_h = max(1, min(32, int(new_h)))
        new_bricks = [[0] * new_w for _ in range(new_h)]
        new_bonuses = [[0] * new_w for _ in range(new_h)]
        for y in range(min(self.height, new_h)):
            for x in range(min(self.width, new_w)):
                new_bricks[y][x] = self.bricks[y][x]
                new_bonuses[y][x] = self.bonuses[y][x]
        self.width = new_w
        self.height = new_h
        self.bricks = new_bricks
        self.bonuses = new_bonuses

    def to_bytes(self) -> bytes:
        out = bytearray([
            self.offset_x & 0xFF,
            self.offset_y & 0xFF,
            self.width & 0xFF,
            self.height & 0xFF,
            self.extra_byte & 0xFF,
        ])
        for y in range(self.height):
            for x in range(self.width):
                out.append(self.bricks[y][x] & 0xFF)
        for y in range(self.height):
            for x in range(self.width):
                out.append(self.bonuses[y][x] & 0xFF)
        if self.extra_tail:
            out.extend(self.extra_tail)
        return bytes(out)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "bbd1_legacy_level",
            "offset_x": self.offset_x,
            "offset_y": self.offset_y,
            "width": self.width,
            "height": self.height,
            "extra_byte": self.extra_byte,
            "bricks": [list(r) for r in self.bricks],
            "bonuses": [list(r) for r in self.bonuses],
            "extra_tail_hex": self.extra_tail.hex(),
        }

    @classmethod
    def from_bytes(cls, raw: bytes) -> BBD1LegacyLevel:
        if len(raw) < 5:
            raise ValueError(f"Legacy level payload too small ({len(raw)} bytes).")
        ox, oy, w, h, extra = raw[0], raw[1], raw[2], raw[3], raw[4]
        plane = w * h
        expected = 5 + plane * 2
        if w == 0 or h == 0 or len(raw) < expected:
            raise ValueError(f"Invalid legacy level size: {w}x{h} needs {expected} bytes, got {len(raw)}.")
        b_raw = raw[5 : 5 + plane]
        p_raw = raw[5 + plane : expected]
        tail = raw[expected:]
        bricks = [[b_raw[y * w + x] for x in range(w)] for y in range(h)]
        bonuses = [[p_raw[y * w + x] for x in range(w)] for y in range(h)]
        return cls(
            width=w,
            height=h,
            bricks=bricks,
            bonuses=bonuses,
            offset_x=ox,
            offset_y=oy,
            extra_byte=extra,
            extra_tail=tail,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BBD1LegacyLevel:
        w = int(data["width"])
        h = int(data["height"])
        bricks = [[int(v) for v in row] for row in data["bricks"]]
        bonuses = [[int(v) for v in row] for row in data["bonuses"]]
        if len(bricks) != h or any(len(r) != w for r in bricks):
            raise ValueError("Brick matrix dimensions do not match width/height.")
        if len(bonuses) != h or any(len(r) != w for r in bonuses):
            raise ValueError("Bonus matrix dimensions do not match width/height.")
        return cls(
            width=w,
            height=h,
            bricks=bricks,
            bonuses=bonuses,
            offset_x=int(data.get("offset_x", 0)),
            offset_y=int(data.get("offset_y", 0)),
            extra_byte=int(data.get("extra_byte", 0)),
            extra_tail=bytes.fromhex(data.get("extra_tail_hex", "")),
        )


def list_legacy_level_bonuses(level: BBD1LegacyLevel) -> list[BBD1BonusEntry]:
    entries: list[BBD1BonusEntry] = []
    for y in range(level.height):
        for x in range(level.width):
            p_id = level.bonuses[y][x]
            if p_id > 0:
                entries.append(
                    BBD1BonusEntry(
                        col=x,
                        row=y,
                        brick_id=level.bricks[y][x],
                        bonus_id=p_id,
                        category=classify_legacy_bonus_id(p_id),
                        description=describe_legacy_bonus_id(p_id),
                    )
                )
    return entries


# ---------------------------------------------------------------------------
# *.str string file codec (strings0.str, levels0.str, languages.str)
# ---------------------------------------------------------------------------

def parse_str_file(raw: bytes) -> list[bytes]:
    """Parse a BBD1 Legacy .str file (uint16 count + repeated [uint16 len][bytes])."""
    if len(raw) < 2:
        return []
    count = struct.unpack_from("<H", raw, 0)[0]
    pos = 2
    out: list[bytes] = []
    for _ in range(count):
        if pos + 2 > len(raw):
            break
        slen = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        out.append(raw[pos : pos + slen])
        pos += slen
    return out


def build_str_file(entries: list[bytes]) -> bytes:
    """Serialize string byte entries back into a BBD1 Legacy .str file."""
    out = bytearray(struct.pack("<H", len(entries)))
    for item in entries:
        out.extend(struct.pack("<H", len(item)))
        out.extend(item)
    return bytes(out)


def read_pak_bytes(raw: bytes) -> list[bytes]:
    """Parse SGH-E370 .pak container (uint32 total_size + uint16 count + uint32[count] abs offsets)."""
    if len(raw) < 6:
        raise ValueError(".pak buffer too small.")
    _total = struct.unpack_from("<I", raw, 0)[0]
    count = struct.unpack_from("<H", raw, 4)[0]
    hdr = 6 + count * 4
    if count == 0 or len(raw) < hdr:
        raise ValueError(f"Invalid .pak header (count={count}, size={len(raw)}).")
    offsets = struct.unpack_from(f"<{count}I", raw, 6)
    entries: list[bytes] = []
    for i in range(count):
        start = offsets[i]
        end = offsets[i + 1] if (i + 1 < count) else len(raw)
        entries.append(raw[start:end] if 0 <= start <= end <= len(raw) else b"")
    return entries


def write_pak_bytes(entries: list[bytes]) -> bytes:
    """Serialize entries back into SGH-E370 .pak format."""
    count = len(entries)
    cur = 6 + count * 4
    offsets: list[int] = []
    for blob in entries:
        offsets.append(cur)
        cur += len(blob)
    out = bytearray(struct.pack("<IH", cur, count))
    if count > 0:
        out.extend(struct.pack(f"<{count}I", *offsets))
    for blob in entries:
        out.extend(blob)
    return bytes(out)


def read_e370_brick_merge_table(d_raw: bytes) -> bytes:
    """Extract the 27-byte brick sprite merge table (g.b) from /d in SGH-E370."""
    # 6 AudioClips (5908) + 256 shorts (512) + a[8][2] (16) + b[8][2] (16) + i[5] (5) = 6457
    return d_raw[6457 : 6457 + 27] if len(d_raw) >= 6457 + 27 else b""


E310_I_OFFSETS: tuple[int, ...] = (
    0, 965, 5478, 5610, 5742, 6472, 7183, 7328, 7448, 7569, 7689, 7808, 7931, 18802,
)
E310_I_LENGTHS: tuple[int, ...] = (
    965, 4513, 132, 132, 730, 711, 145, 120, 121, 120, 119, 123, 10871, 92,
)


def read_e310_i_archive(raw: bytes) -> list[bytes]:
    """Slice Samsung SGH-E310 /i raw PNG pack using static g.h / g.e tables."""
    out: list[bytes] = []
    n = len(raw)
    for off, length in zip(E310_I_OFFSETS, E310_I_LENGTHS):
        out.append(raw[off : off + length] if 0 <= off and off + length <= n else b"")
    return out


def read_e310_brick_merge_table(d_raw: bytes) -> bytes:
    """Extract the 27-byte brick sprite merge table (g.i) from /d in SGH-E310."""
    # 10 AudioClips (8662) + 256 shorts (512) + b[8][2] (16) + a[8][2] (16) + j[5] (5) = 9211
    return d_raw[9211 : 9211 + 27] if len(d_raw) >= 9211 + 27 else b""


MOTOL6_BRICK_MERGE_TABLE: bytes = bytes(
    [1, 1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 3, 1, 0, 0, 0, 0, 2, 2, 2, 3, 0, 3, 2]
)


def read_motol6_i_archive(raw: bytes) -> list[bytes]:
    """Parse Motorola L6 /i or /adds image pack (1-byte count + uint16 LE abs offsets)."""
    if len(raw) < 5:
        return []
    count = raw[0]
    if len(raw) < 1 + (count + 1) * 2:
        return []
    offsets = struct.unpack_from(f"<{count + 1}H", raw, 1)
    out: list[bytes] = []
    for i in range(count):
        s, e = offsets[i], offsets[i + 1]
        out.append(raw[s:e] if 0 <= s <= e <= len(raw) else b"")
    return out


def pair_motol6_sprites(entries: list[bytes]) -> list[bytes]:
    """Concatenate (meta, png_data) entry pairs from Motorola L6 /s or /ss."""
    out: list[bytes] = []
    for i in range(0, len(entries) - 1, 2):
        a, b = entries[i], entries[i + 1]
        out.append((a + b) if (a and b) else b"")
    return out


def parse_motol6_text_bin(raw: bytes) -> list[bytes]:
    """Parse Motorola L6 /Text.bin (uint32 count + uint32[count] char offsets + UTF-8)."""
    if len(raw) < 4:
        return []
    count = struct.unpack_from("<I", raw, 0)[0]
    hdr = 4 + count * 4
    if len(raw) < hdr:
        return []
    ends = struct.unpack_from(f"<{count}I", raw, 4)
    text = raw[hdr:].decode("utf-8", errors="replace")
    out: list[bytes] = []
    prev = 0
    for end in ends:
        out.append(text[prev:end].encode("latin-1", errors="replace"))
        prev = end
    return out


def build_motol6_text_bin(entries: list[bytes]) -> bytes:
    """Serialize string entries back into Motorola L6 /Text.bin format."""
    strs = [e.decode("latin-1", errors="replace") for e in entries]
    ends: list[int] = []
    cur = 0
    for s in strs:
        cur += len(s)
        ends.append(cur)
    out = bytearray(struct.pack("<I", len(strs)))
    if ends:
        out.extend(struct.pack(f"<{len(ends)}I", *ends))
    out.extend("".join(strs).encode("utf-8"))
    return bytes(out)


def compose_3220_bg(bg_sp, pal_idx: int) -> QtGui.QImage:
    """Assemble Nokia 3220 / 128x128 background from /d[1] (5 horizontal strips or 2 mirrored modules)."""
    if bg_sp is None or bg_sp.num_modules < 2:
        return QtGui.QImage()
    if bg_sp.num_modules >= 5:
        strips = [bg_sp.render_module(i, pal_idx) for i in range(5)]
        if any(s.isNull() for s in strips):
            return QtGui.QImage()
        canvas = QtGui.QImage(sum(s.width() for s in strips), max(s.height() for s in strips), QtGui.QImage.Format_ARGB32)
        canvas.fill(0xFF181B22)
        p = QtGui.QPainter(canvas)
        x = 0
        for s in strips:
            p.drawImage(x, 0, s)
            x += s.width()
        p.end()
        return canvas
    m0 = bg_sp.render_module(0, pal_idx)
    m1 = bg_sp.render_module(1, pal_idx)
    if m0.isNull() or m1.isNull():
        return QtGui.QImage()
    w = m0.width()
    h0 = m0.height()
    canvas = QtGui.QImage(w * 2, h0 + m1.height(), QtGui.QImage.Format_ARGB32)
    canvas.fill(0xFF181B22)
    p = QtGui.QPainter(canvas)
    p.drawImage(0, 0, m0)
    p.drawImage(w, 0, m0.mirrored(True, False))
    p.drawImage(0, h0, m1)
    p.drawImage(w, h0, m1.mirrored(True, False))
    p.end()
    return canvas


def parse_3220_t_file(raw: bytes) -> list[bytes]:
    """Decode Nokia 3220 / 3100 / 128x128 /t with auto-detected offset table and alphabet size."""
    n = len(raw)
    if n < 560:
        return []
    # Auto-detect (table_bytes, alpha_len): table ends where table_bytes + last_off points to alphabet[0] == 0x20 (' ')
    table_bytes, alpha_len = 496, 59
    for cand_tbl in (496, 542):
        if cand_tbl >= n:
            continue
        last_off = struct.unpack_from("<H", raw, cand_tbl - 2)[0]
        alpha_start = cand_tbl + last_off
        if 40 <= (n - alpha_start) <= 128 and raw[alpha_start] == 0x20:
            table_bytes = cand_tbl
            alpha_len = n - alpha_start
            break

    alphabet = raw[-alpha_len:]
    j = raw[:-alpha_len]
    num_strings = (table_bytes // 2) - 1
    out: list[bytes] = []
    for idx in range(num_strings):
        s = table_bytes + struct.unpack_from("<H", j, idx * 2)[0]
        e = table_bytes + struct.unpack_from("<H", j, (idx + 1) * 2)[0]
        if not (table_bytes <= s <= e <= len(j)):
            out.append(b"")
            continue
        buf = bytearray()
        for b in j[s:e]:
            buf.append(10 if b == alpha_len else (alphabet[b] if b < alpha_len else 32))
        out.append(bytes(buf))
    return out


C380_FILE_C_OFFSETS: tuple[int, ...] = (
    0, 1715, 4127, 5663, 7809, 9387, 10390, 11811, 12035, 12752, 12918, 13787, 14536, 15552,
    16388, 17170, 18277, 18456, 18690, 18836, 19584, 20034, 20350, 21140, 21365, 22238, 22747,
    23154, 23583, 24138, 24600, 25117, 25536, 26100, 26629, 26848, 27337, 27516, 27770, 27929,
    28175, 28803, 28983, 33238, 33959, 34763, 35041, 36050, 36496, 37414, 38209, 38762, 38891,
    38945, 38969, 38981, 38999, 39349, 39373, 39431, 39469, 39643, 39825, 39873, 39885, 39897,
    39937, 39949, 39973, 39997, 40027, 40051, 40081, 40441, 40801, 40879, 40943, 41009, 41075,
    41141, 41207, 41273,
)

C380_SPRITE_META_MAP: dict[int, int] = {
    7: 52, 15: 56, 19: 60, 20: 61, 21: 62, 22: 63, 23: 64, 33: 65,
    34: 67, 35: 66, 36: 68, 37: 69, 38: 71, 39: 70, 40: 53,
    43: 72, 44: 73, 45: 74, 46: 76, 47: 77, 48: 78, 49: 79, 50: 80,
}


def split_c380_file_c(raw: bytes) -> list[bytes]:
    """Slice Motorola C380 /file.c using the static g.h offset table."""
    out: list[bytes] = []
    n = len(raw)
    for i in range(len(C380_FILE_C_OFFSETS) - 1):
        s = C380_FILE_C_OFFSETS[i]
        e = C380_FILE_C_OFFSETS[i + 1]
        out.append(raw[s:e] if 0 <= s <= e <= n else b"")
    return out


def split_concatenated_legacy_sprites(raw: bytes) -> list[bytes]:
    """Split a raw stream of back-to-back BBD1 Legacy v1 sprites (Nokia 6111 /l0../l4)."""
    out: list[bytes] = []
    pos = 0
    n = len(raw)
    while pos + 8 <= n:
        start = pos
        try:
            fmt = struct.unpack_from("<H", raw, pos)[0]
            if fmt not in (512, 1024, 5632, 9985, 22018):
                break
            pos += 4  # data_format (2) + reserved (2)
            num_pals = raw[pos]
            c_cnt = raw[pos + 1]
            pos += 2
            num_colors = 256 if c_cnt == 0 else c_cnt
            pos += num_pals * num_colors * 2
            num_mods = struct.unpack_from("<H", raw, pos)[0]
            pos += 2 + num_mods * 4
            for _ in range(num_mods):
                blen = struct.unpack_from("<H", raw, pos)[0]
                pos += 2 + blen
            num_af = struct.unpack_from("<H", raw, pos)[0]
            pos += 2 + num_af * 4
            num_an = struct.unpack_from("<H", raw, pos)[0]
            pos += 2 + num_an * 4
            if pos > n or pos <= start:
                break
            out.append(raw[start:pos])
        except Exception:
            break
    return out


def compose_legacy_bg(left_sp, right_sp) -> QtGui.QImage:
    """Stitch /bg0X.bsprite (left strips) + /bg1X.bsprite (right strips) into one QImage."""
    if left_sp is None:
        return QtGui.QImage()
    strips_l = [left_sp.render_module(i, 0) for i in range(left_sp.num_modules)]
    strips_l = [img for img in strips_l if not img.isNull()]
    if not strips_l:
        return QtGui.QImage()

    lw = max(img.width() for img in strips_l)
    lh = sum(img.height() for img in strips_l)

    strips_r = []
    rw = 0
    if right_sp is not None:
        strips_r = [right_sp.render_module(i, 0) for i in range(right_sp.num_modules)]
        strips_r = [img for img in strips_r if not img.isNull()]
        if strips_r:
            rw = max(img.width() for img in strips_r)

    canvas = QtGui.QImage(lw + rw, lh, QtGui.QImage.Format_ARGB32)
    canvas.fill(0xFF181B22)
    p = QtGui.QPainter(canvas)
    y = 0
    for img in strips_l:
        p.drawImage(0, y, img)
        y += img.height()
    if strips_r:
        y = 0
        for img in strips_r:
            p.drawImage(lw, y, img)
            y += img.height()
    p.end()
    return canvas
