"""Abstract emulator interface. A future BizHawk backend implements the same ABC."""
from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from typing import Callable, Sequence

from mem import names as N
from mem.symbols import Symbols
from mem.text import screen_rows, find_text

BUTTONS = ("a", "b", "start", "select", "up", "down", "left", "right")


class Emulator(ABC):
    def __init__(self, symbols: Symbols | None = None):
        self.symbols = symbols

    # ---- abstract -------------------------------------------------------
    @abstractmethod
    def load_state(self, path) -> None: ...
    @abstractmethod
    def save_state(self, path) -> None: ...
    @abstractmethod
    def step(self, frames: int = 1) -> None: ...
    @abstractmethod
    def hold(self, buttons: str | Sequence[str]) -> None: ...
    @abstractmethod
    def release_all(self) -> None: ...
    @abstractmethod
    def read_bytes(self, addr: int, n: int) -> bytes: ...
    @abstractmethod
    def write_bytes(self, addr: int, data: bytes) -> None: ...
    @abstractmethod
    def dump_sram(self) -> bytes: ...
    @abstractmethod
    def load_sram(self, data: bytes) -> None: ...
    @abstractmethod
    def screenshot(self, path) -> None: ...
    @abstractmethod
    def add_exec_hook(self, bank: int, addr: int, cb: Callable[[], None]) -> None: ...
    @abstractmethod
    def remove_exec_hook(self, bank: int, addr: int) -> None: ...
    @abstractmethod
    def regs(self) -> dict[str, int]: ...
    @abstractmethod
    def close(self) -> None: ...
    @property
    @abstractmethod
    def frame(self) -> int:
        """Monotonic count of frames stepped since this emulator was opened (not reset by load_state)."""

    # ---- concrete -------------------------------------------------------
    def press(self, buttons: str | Sequence[str], frames: int = 2) -> None:
        """Hold buttons for `frames` frames, release, then advance 1 frame."""
        self.hold(buttons)
        self.step(frames)
        self.release_all()
        self.step(1)

    def resolve(self, addr_or_name: int | str) -> int:
        if isinstance(addr_or_name, int):
            return addr_or_name
        if self.symbols is None:
            raise ValueError("no symbols loaded")
        return self.symbols.addr(addr_or_name)

    def read(self, addr_or_name: int | str, n: int = 1) -> bytes:
        return self.read_bytes(self.resolve(addr_or_name), n)

    def u8(self, addr_or_name: int | str) -> int:
        return self.read(addr_or_name, 1)[0]

    def write(self, addr_or_name: int | str, data: bytes | int) -> None:
        if isinstance(data, int):
            data = bytes([data])
        self.write_bytes(self.resolve(addr_or_name), data)

    def tilemap(self) -> bytes:
        return self.read(N.W_TILEMAP, N.TILEMAP_W * N.TILEMAP_H)

    def screen_text(self) -> list[str]:
        return screen_rows(self.tilemap())

    def has_text(self, s: str) -> bool:
        return find_text(self.tilemap(), s) is not None

    def wram_hash(self) -> str:
        h = hashlib.sha1()
        h.update(self.read_bytes(0xC000, 0x2000))
        h.update(self.dump_sram())
        return h.hexdigest()

    def hook(self, name_or_addr: int | str, cb: Callable[[], None], bank: int = 0) -> None:
        if isinstance(name_or_addr, str):
            sym = self.symbols[name_or_addr]
            bank, addr = sym.bank, sym.addr
        else:
            addr = name_or_addr
        self.add_exec_hook(bank, addr, cb)
