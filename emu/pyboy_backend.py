"""PyBoy 2.x backend (headless)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from pyboy import PyBoy

import config
from emu.base import Emulator, BUTTONS
from mem import names as N
from mem.symbols import Symbols


class PyBoyEmulator(Emulator):
    def __init__(self, cfg: config.GameConfig = config.DEFAULT,
                 symbols: Symbols | None = None, sram: bytes | None = None):
        config.verify_rom(cfg)
        super().__init__(symbols)
        self._pb = PyBoy(str(cfg.rom_path), window="null")
        self._held: set[str] = set()
        self._frame = 0
        if sram is not None:
            self.load_sram(sram)

    @property
    def frame(self) -> int:
        return self._frame

    def step(self, frames: int = 1) -> None:
        if frames <= 0:
            return
        if frames > 1:
            self._pb.tick(frames - 1, False)
        self._pb.tick(1, True)
        self._frame += frames

    def hold(self, buttons: str | Sequence[str]) -> None:
        if isinstance(buttons, str):
            buttons = [buttons]
        for b in buttons:
            if b not in BUTTONS:
                raise ValueError(f"unknown button {b!r}; expected one of {BUTTONS}")
            self._pb.button_press(b)
            self._held.add(b)

    def release_all(self) -> None:
        for b in self._held:
            self._pb.button_release(b)
        self._held.clear()

    def read_bytes(self, addr: int, n: int) -> bytes:
        return bytes(self._pb.memory[addr:addr + n])

    def write_bytes(self, addr: int, data: bytes) -> None:
        for k, b in enumerate(data):
            self._pb.memory[addr + k] = b

    def dump_sram(self) -> bytes:
        out = bytearray()
        for bank in range(N.SRAM_BANKS):
            # PyBoy 2.9.0 rejects a slice ending at 0xC000; read 0xA000-0xBFFE + last byte.
            out += bytes(self._pb.memory[bank, 0xA000:0xBFFF])
            out.append(self._pb.memory[bank, 0xBFFF])
        return bytes(out)

    def load_sram(self, data: bytes) -> None:
        if len(data) != N.SRAM_SIZE:
            raise ValueError(f"SRAM must be {N.SRAM_SIZE} bytes, got {len(data)}")
        for bank in range(N.SRAM_BANKS):
            chunk = data[bank * N.SRAM_BANK_SIZE:(bank + 1) * N.SRAM_BANK_SIZE]
            self._pb.memory[bank, 0xA000:0xBFFF] = list(chunk[:-1])
            self._pb.memory[bank, 0xBFFF] = chunk[-1]

    def save_state(self, path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            self._pb.save_state(f)

    def load_state(self, path) -> None:
        self.release_all()
        with open(path, "rb") as f:
            self._pb.load_state(f)

    def screenshot(self, path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._pb.screen.image.save(str(path))

    def add_exec_hook(self, bank: int, addr: int, cb: Callable[[], None]) -> None:
        self._pb.hook_register(bank, addr, lambda _ctx: cb(), None)

    def remove_exec_hook(self, bank: int, addr: int) -> None:
        self._pb.hook_deregister(bank, addr)

    def regs(self) -> dict[str, int]:
        r = self._pb.register_file
        return {k: getattr(r, k) for k in ("A", "F", "B", "C", "D", "E", "HL", "SP", "PC")} | {
            "DE": (r.D << 8) | r.E, "BC": (r.B << 8) | r.C}

    def close(self) -> None:
        self._pb.stop(save=False)


_SYMS: Symbols | None = None


def symbols() -> Symbols:
    global _SYMS
    if _SYMS is None:
        _SYMS = Symbols.load(config.DEFAULT.sym_path)
    return _SYMS


def open_emu(state: str | None = None, sram: bytes | None = None) -> PyBoyEmulator:
    e = PyBoyEmulator(config.DEFAULT, symbols(), sram=sram)
    if state is not None:
        e.load_state(config.ROOT / "states" / f"{state}.state")
    return e
