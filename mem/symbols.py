"""Parse rgbds .sym files; map names <-> addresses."""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path

_REGIONS = [(0x0000, 0x7FFF), (0x8000, 0x9FFF), (0xA000, 0xBFFF),
            (0xC000, 0xDFFF), (0xFE00, 0xFE9F), (0xFF80, 0xFFFE)]
SRAM_LO, SRAM_HI = 0xA000, 0xBFFF


def _region(addr: int) -> tuple[int, int] | None:
    for lo, hi in _REGIONS:
        if lo <= addr <= hi:
            return lo, hi
    return None


@dataclass(frozen=True)
class Symbol:
    name: str
    bank: int
    addr: int


class Symbols:
    def __init__(self, symbols: list[Symbol]):
        self._by_name: dict[str, Symbol] = {}
        for s in symbols:
            self._by_name.setdefault(s.name, s)
        # non-local labels, stable-sorted by address (file order kept for ties)
        self._sorted = sorted((s for s in symbols if "." not in s.name), key=lambda s: s.addr)
        self._addrs = [s.addr for s in self._sorted]

    @classmethod
    def parse(cls, text: str) -> "Symbols":
        out = []
        for line in text.splitlines():
            line = line.split(";", 1)[0].strip()
            if not line:
                continue
            loc, name = line.split(None, 1)
            if ":" not in loc:  # rgblink numeric constants ("VV Name"), not addresses
                continue
            bank, addr = loc.split(":")
            out.append(Symbol(name.strip(), int(bank, 16), int(addr, 16)))
        return cls(out)

    @classmethod
    def load(cls, path) -> "Symbols":
        return cls.parse(Path(path).read_text(encoding="utf-8"))

    def __getitem__(self, name: str) -> Symbol:
        return self._by_name[name]

    def __contains__(self, name: str) -> bool:
        return name in self._by_name

    def addr(self, name: str) -> int:
        return self._by_name[name].addr

    def _candidates(self, bank: int | None, addr: int):
        sram = SRAM_LO <= addr <= SRAM_HI
        for s in self._sorted:
            if sram and bank is not None and s.bank != bank:
                continue
            yield s

    def name_at(self, addr: int, bank: int | None = None) -> tuple[str, int] | None:
        reg = _region(addr)
        if reg is None:
            return None
        lo, _ = reg
        best: Symbol | None = None
        for s in self._candidates(bank, addr):
            if s.addr > addr:
                break
            if s.addr < lo:
                continue
            if best is None or s.addr > best.addr:
                best = s
        if best is None:
            return None
        return best.name, addr - best.addr

    def describe(self, addr: int, bank: int | None = None) -> str:
        hit = self.name_at(addr, bank)
        if hit is None:
            return f"${addr:04X}"
        name, off = hit
        return name if off == 0 else f"{name}+0x{off:02X}"

    def in_range(self, lo: int, hi: int, bank: int | None = None) -> list[Symbol]:
        i = bisect.bisect_left(self._addrs, lo)
        out = []
        while i < len(self._sorted) and self._sorted[i].addr < hi:
            s = self._sorted[i]
            if bank is None or s.bank == bank:
                out.append(s)
            i += 1
        return out
