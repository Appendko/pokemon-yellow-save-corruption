"""Gen 1 (EN) charmap decoding. Values verified against pokeyellow charmap.asm."""
from __future__ import annotations

from mem.names import TILEMAP_W, TILEMAP_H

TERMINATOR = 0x50

CHARMAP: dict[int, str] = {0x4E: "\n", 0x50: "@", 0x7F: " "}
for i in range(26):
    CHARMAP[0x80 + i] = chr(ord("A") + i)
    CHARMAP[0xA0 + i] = chr(ord("a") + i)
for i in range(10):
    CHARMAP[0xF6 + i] = chr(ord("0") + i)
CHARMAP.update({
    0x9A: "(", 0x9B: ")", 0x9C: ":", 0x9D: ";", 0x9E: "[", 0x9F: "]",
    0xBA: "é", 0xBB: "'d", 0xBC: "'l", 0xBD: "'s", 0xBE: "'t", 0xBF: "'v",
    0xE0: "'", 0xE1: "<PK>", 0xE2: "<MN>", 0xE3: "-", 0xE4: "'r", 0xE5: "'m",
    0xE6: "?", 0xE7: "!", 0xE8: ".", 0xEC: "▷", 0xED: "▶", 0xEE: "▼",
    0xEF: "♂", 0xF0: "¥", 0xF1: "×", 0xF3: "/", 0xF4: ",", 0xF5: "♀",
    # "<COLON>" (smaller-dot colon, e.g. "#DEX Rating<COLON>") and "<DOT>" (decimal point,
    # same glyph as "." in English); one char each so screen_rows columns line up
    0x6D: ":", 0xF2: ".",
})


def decode(data: bytes, stop_at_terminator: bool = True) -> str:
    out = []
    for b in data:
        if stop_at_terminator and b == TERMINATOR:
            break
        out.append(CHARMAP.get(b, f"<{b:02X}>"))
    return "".join(out)


def _cell(b: int) -> str:
    # screen view: exactly one char per tile so columns line up
    s = CHARMAP.get(b)
    if s is None or len(s) != 1 or s == "\n":
        return "·"
    return s


def screen_rows(tilemap: bytes) -> list[str]:
    assert len(tilemap) >= TILEMAP_W * TILEMAP_H
    return ["".join(_cell(tilemap[r * TILEMAP_W + c]) for c in range(TILEMAP_W))
            for r in range(TILEMAP_H)]


def find_text(tilemap: bytes, s: str) -> tuple[int, int] | None:
    for r, row in enumerate(screen_rows(tilemap)):
        c = row.find(s)
        if c >= 0:
            return r, c
    return None
