from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Any


# ---------------------------------------------------------------------------
# Archive & Alpha-pair metadata (extracted from g.java)
# ---------------------------------------------------------------------------

BBD1_ARCHIVE_CANDIDATES: tuple[str, ...] = (
    "/l",
    "/s",
    "/snd",
    "/d1",
    "/si",
    "/sm",
    "/smg",
    "/sb",
    "/sl",
)

BBD1_KNOWN_ALPHA_PAIRS: dict[str, dict[int, int]] = {
    "si": {9: 17},
    "sm": {2: 32, 5: 35, 6: 33, 30: 34},
    "sb": {6: 9},
}

BBD1_LANGUAGE_NAMES: dict[int, str] = {
    0: "English",
    1: "Deutsch",
    2: "Francais",
    3: "Italiano",
    4: "Espanol",
    5: "Portugues (EU)",
    6: "Portugues (BR)",
}

# Board geometry (240x320 base resolution)
BOARD_ORIGIN_X = 16
BOARD_ORIGIN_Y = 32
BG_DRAW_X = 15
BG_DRAW_Y = 31
BRICK_W = 19
BRICK_H = 10


# ---------------------------------------------------------------------------
# Brick & Bonus catalogs (from g.a(byte), g.a(int,int,boolean,int,d), g.g(int))
# ---------------------------------------------------------------------------

BRICK_LABELS: dict[int, str] = {
    0: "Empty",
    1: "Normal Brick (1 HP)",
    2: "Armored Brick (2 HP)",
    3: "Bomb / Explosive Brick (3x3)",
    4: "Indestructible / Metal (25 hits)",
    5: "Bonus / Cyan Brick (1 HP)",
    6: "Heavy Armored Brick (3 HP)",
    7: "Switch #1 (triggers 19..27)",
    8: "Switch #2 (triggers 28..36)",
    9: "Switch #3 (triggers 37..45)",
    11: "Directional Brick (Left)",
    12: "Directional Brick (Right)",
    13: "Directional Brick (Top)",
    14: "Directional Brick (Bottom)",
    15: "Teleport / Respawn Brick",
    16: "Regenerating Brick",
    17: "Linked / Electric Brick (Off)",
    18: "Linked / Electric Brick (On)",
    19: "Special Brick #19",
    20: "Special Brick #20",
    21: "Special Brick #21",
    22: "Poker Suit Brick (Minigame)",
    23: "Slot Machine Trigger Brick",
    24: "Dice / Craps Brick (Minigame)",
    27: "VS/Boss Multiball Brick",
    28: "VS/Boss Paddle Swap Brick",
}

BONUS_LABELS: dict[int, str] = {
    0: "None",
    1: "Extra Life (1-UP)",
    2: "Speed Up",
    3: "Slow Down",
    4: "Shrink Paddle",
    5: "Expand Paddle",
    6: "Multi-Ball (+2)",
    7: "Fireball / Power Ball",
    8: "Cash / Chip (+500)",
    9: "Laser",
    10: "Bottom Shield",
    11: "Magnet / Catch",
    12: "Reverse Controls / Skull",
    13: "Super Ball (Through)",
    14: "Bomb Ball",
    15: "Random Bonus (1..13)",
    16: "Collectible Gift (+1500)",
    52: "Slot Machine Target Cell",
    55: "Special Flag (No Speedup)",
}

SWITCH_TARGET_NAMES: tuple[str, ...] = (
    "Normal (1)",
    "Armored (2)",
    "Heavy (6)",
    "Bomb (3)",
    "Dir-L (11)",
    "Dir-R (12)",
    "Dir-T (13)",
    "Dir-B (14)",
    "Clear (0)",
)

SWITCH_SPAWN_BRICKS: tuple[int, ...] = (1, 2, 6, 3, 11, 12, 13, 14, 0)
SWITCH_BONUS_DROPS: tuple[tuple[int, str], ...] = (
    (9, "Laser"),
    (13, "Super Ball"),
    (7, "Fireball"),
    (6, "Multi-Ball"),
)


def switch_palette_entries(switch_idx: int) -> list[tuple[int, str, int, int]]:
    """Return [(bonus_id, label, preview_brick_id, preview_bonus_id)] for switch 0..2."""
    base_brick = 19 + 9 * switch_idx
    base_bonus = 46 + 9 * switch_idx
    entries: list[tuple[int, str, int, int]] = [(0, "None (Erase Trigger)", -1, 0)]
    for offset, target_brick in enumerate(SWITCH_SPAWN_BRICKS):
        label = f"Spawn {SWITCH_TARGET_NAMES[offset]}" if target_brick > 0 else "Clear / Remove Brick"
        entries.append((base_brick + offset, label, target_brick, 0))
    for offset, (drop_id, drop_name) in enumerate(SWITCH_BONUS_DROPS):
        entries.append((base_bonus + offset, f"Spawn Bonus ({drop_name})", 5, drop_id))
    return entries


def decode_switch_action(bonus_id: int, switch_idx: int) -> tuple[int, int] | None:
    """If bonus_id belongs to switch_idx (0..2), return (target_brick_id, spawned_bonus_id).

    target_brick_id == 0 means 'Clear brick'. Returns None if bonus_id is not for this switch.
    """
    base_brick = 19 + 9 * switch_idx
    if base_brick <= bonus_id < base_brick + 9:
        return (SWITCH_SPAWN_BRICKS[bonus_id - base_brick], 0)
    base_bonus = 46 + 9 * switch_idx
    if base_bonus <= bonus_id < base_bonus + 4:
        return (5, SWITCH_BONUS_DROPS[bonus_id - base_bonus][0])
    return None


def describe_bonus_id(bonus_id: int) -> str:
    """Return a human-readable label for a decoded b[x][y] bonus/trigger ID."""
    if bonus_id in BONUS_LABELS:
        return BONUS_LABELS[bonus_id]
    if 19 <= bonus_id <= 45:
        sw = (bonus_id - 19) // 9 + 1
        kind = SWITCH_TARGET_NAMES[(bonus_id - 19) % 9]
        return f"Switch #{sw} -> {kind}"
    if 46 <= bonus_id <= 72:
        sw = (bonus_id - 46) // 9 + 1
        sub = (bonus_id - 46) % 9
        bonus_map = {0: "Laser (9)", 1: "Super Ball (13)", 2: "Fireball (7)", 3: "Multi-Ball (6)"}
        if sub in bonus_map:
            return f"Switch #{sw} Bonus -> {bonus_map[sub]}"
    return f"Bonus/Trigger #{bonus_id}"


BONUS_CATEGORIES: tuple[str, ...] = (
    "All",
    "Power-Ups",
    "Gifts",
    "Switches",
    "Minigame / Flags",
)


def classify_bonus_id(bonus_id: int) -> str:
    """Return the category name for a decoded BBD1 bonus/trigger ID."""
    if 1 <= bonus_id <= 15:
        return "Power-Ups"
    if bonus_id == 16:
        return "Gifts"
    if 19 <= bonus_id <= 72 and bonus_id not in (52, 55):
        return "Switches"
    if bonus_id > 0:
        return "Minigame / Flags"
    return "None"


def describe_level_index(idx: int) -> str:
    """Return the in-game location and stage name for a /l archive entry."""
    if 0 <= idx < 50:
        loc = (idx // 10) + 1
        stage = (idx % 10) + 1
        return f"L{idx:02d} - Location {loc} Stage {stage}"
    if 50 <= idx < 55:
        return f"L{idx:02d} - Boss #{idx - 49} (Location {idx - 49})"
    if 55 <= idx < 60:
        return f"L{idx:02d} - Challenge / VS #{idx - 54}"
    if 60 <= idx < 85:
        group = ((idx - 60) // 5) + 1
        stage = ((idx - 60) % 5) + 1
        return f"L{idx:02d} - Extra Set {group}-{stage}"
    return f"L{idx:02d} - Extra Level"


def location_for_level(idx: int) -> int:
    """Return default background/palette location index (0..5) for a level index."""
    if 0 <= idx < 50:
        return idx // 10
    if 50 <= idx < 55:
        return idx - 50
    if 55 <= idx < 60:
        return idx - 55
    if 60 <= idx < 85:
        return 5
    return 0


# ---------------------------------------------------------------------------
# Brick raw <-> internal ID conversion (exact match for g.a(byte))
# ---------------------------------------------------------------------------

def decode_raw_brick(raw_byte: int) -> int:
    """Convert raw /l brick byte (0..255) into BBD1 internal brick ID."""
    signed = raw_byte - 256 if raw_byte >= 128 else raw_byte
    if signed == -1:
        return 0
    if signed <= 8:
        return (signed + 1) & 0xFF
    if signed < 23:
        return (signed + 2) & 0xFF
    if signed == 23:
        return 27
    if signed == 24:
        return 28
    return 0


def encode_raw_brick(brick_id: int) -> int:
    """Convert BBD1 internal brick ID back into raw /l byte (0..255)."""
    if brick_id <= 0:
        return 0xFF
    if 1 <= brick_id <= 9:
        return brick_id - 1
    if 11 <= brick_id <= 24:
        return brick_id - 2
    if brick_id == 27:
        return 23
    if brick_id == 28:
        return 24
    # Runtime-only states fallback to their base stored brick
    if brick_id == 25:
        return 1
    if brick_id == 26:
        return 5
    if 29 <= brick_id <= 32:
        return 20  # Poker brick (22)
    return 0xFF


def decode_raw_bonus(raw_byte: int) -> int:
    return (raw_byte + 1) & 0xFF


def encode_raw_bonus(bonus_id: int) -> int:
    return (bonus_id - 1) & 0xFF


# ---------------------------------------------------------------------------
# Level dataclass & binary/JSON codec
# ---------------------------------------------------------------------------

@dataclass
class BBD1BonusEntry:
    """Parsed non-empty bonus/trigger cell from a BBD1 level."""

    col: int
    row: int
    brick_id: int
    bonus_id: int
    category: str
    description: str


def list_level_bonuses(level: BBD1Level) -> list[BBD1BonusEntry]:
    """Extract all non-zero bonus/trigger cells from a BBD1Level in row-major order."""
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
                        category=classify_bonus_id(p_id),
                        description=describe_bonus_id(p_id),
                    )
                )
    return entries

@dataclass
class BBD1Level:
    """Decoded Block Breaker Deluxe 1 level (/l[n])."""

    width: int
    height: int
    bricks: list[list[int]]   # [row][col] internal brick IDs
    bonuses: list[list[int]]  # [row][col] internal bonus/trigger IDs
    extra_tail: bytes = b""

    def clone(self) -> BBD1Level:
        return BBD1Level(
            width=self.width,
            height=self.height,
            bricks=[list(r) for r in self.bricks],
            bonuses=[list(r) for r in self.bonuses],
            extra_tail=self.extra_tail,
        )

    def to_bytes(self) -> bytes:
        out = bytearray([self.width & 0xFF, self.height & 0xFF])
        for y in range(self.height):
            for x in range(self.width):
                out.append(encode_raw_brick(self.bricks[y][x]))
        for y in range(self.height):
            for x in range(self.width):
                out.append(encode_raw_bonus(self.bonuses[y][x]))
        if self.extra_tail:
            out.extend(self.extra_tail)
        return bytes(out)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "bbd1_level",
            "width": self.width,
            "height": self.height,
            "bricks": [list(r) for r in self.bricks],
            "bonuses": [list(r) for r in self.bonuses],
            "extra_tail_hex": self.extra_tail.hex(),
        }

    @classmethod
    def from_bytes(cls, raw: bytes) -> BBD1Level:
        if len(raw) < 2:
            raise ValueError(f"Level payload too small ({len(raw)} bytes).")
        w = raw[0]
        h = raw[1]
        plane_size = w * h
        expected = 2 + plane_size * 2
        if w == 0 or h == 0 or len(raw) < expected:
            raise ValueError(
                f"Invalid BBD1 level size: {w}x{h} needs {expected} bytes, got {len(raw)}."
            )

        brick_raw = raw[2 : 2 + plane_size]
        bonus_raw = raw[2 + plane_size : expected]
        tail = raw[expected:]

        bricks = [
            [decode_raw_brick(brick_raw[y * w + x]) for x in range(w)]
            for y in range(h)
        ]
        bonuses = [
            [decode_raw_bonus(bonus_raw[y * w + x]) for x in range(w)]
            for y in range(h)
        ]
        return cls(width=w, height=h, bricks=bricks, bonuses=bonuses, extra_tail=tail)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BBD1Level:
        w = int(data["width"])
        h = int(data["height"])
        bricks = [[int(v) for v in row] for row in data["bricks"]]
        bonuses = [[int(v) for v in row] for row in data["bonuses"]]
        if len(bricks) != h or any(len(r) != w for r in bricks):
            raise ValueError("Brick matrix dimensions do not match width/height.")
        if len(bonuses) != h or any(len(r) != w for r in bonuses):
            raise ValueError("Bonus matrix dimensions do not match width/height.")
        tail = bytes.fromhex(data.get("extra_tail_hex", ""))
        return cls(width=w, height=h, bricks=bricks, bonuses=bonuses, extra_tail=tail)


# ---------------------------------------------------------------------------
# String table codec (/s: pair of [text_blob, offset_table] per language)
# ---------------------------------------------------------------------------

def parse_string_table(text_blob: bytes, offset_blob: bytes | None = None) -> list[bytes]:
    """Decode one language string table from /s[2*lang] and /s[2*lang + 1]."""
    if offset_blob and len(offset_blob) >= 2:
        count = struct.unpack_from("<H", offset_blob, 0)[0]
        if len(offset_blob) >= 2 + count * 2:
            ends = struct.unpack_from(f"<{count}H", offset_blob, 2)
            out: list[bytes] = []
            start = 0
            for end in ends:
                # End offset points past the trailing 0x00 terminator
                seg_end = max(start, end - 1)
                out.append(text_blob[start:seg_end])
                start = end
            return out

    # Fallback: scan null terminators skipping 0x01/0x02 control-code arguments (g.k())
    out = []
    start = 0
    i = 0
    n = len(text_blob)
    while i < n:
        b = text_blob[i]
        if b in (1, 2):
            i += 2
            continue
        if b == 0:
            out.append(text_blob[start:i])
            start = i + 1
        i += 1
    return out


def build_string_table(entries: list[bytes]) -> tuple[bytes, bytes]:
    """Encode string byte entries back into (/s[2*lang], /s[2*lang + 1])."""
    text_buf = bytearray()
    ends: list[int] = []
    for item in entries:
        text_buf.extend(item)
        text_buf.append(0)
        ends.append(len(text_buf))

    if ends and ends[-1] > 0xFFFF:
        raise ValueError(f"String table exceeds 65535 bytes ({ends[-1]} bytes).")

    off_buf = bytearray(struct.pack("<H", len(ends)))
    if ends:
        off_buf.extend(struct.pack(f"<{len(ends)}H", *ends))
    return bytes(text_buf), bytes(off_buf)
