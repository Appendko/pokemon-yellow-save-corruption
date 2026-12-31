"""Game/ROM configuration. Swap GameConfig to support another ROM (e.g. JP) later."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class RomMismatch(RuntimeError):
    pass


@dataclass(frozen=True)
class GameConfig:
    rom_path: Path
    sym_path: Path
    rom_sha1: str


DEFAULT = GameConfig(
    rom_path=ROOT / "rom" / "PMY.gbc",
    sym_path=ROOT / "sym" / "pokeyellow.sym",
    rom_sha1="cc7d03262ebfaf2f06772c1a480c7d9d5f4a38e1",
)


def sha1_of(path: Path) -> str:
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def verify_rom(cfg: GameConfig = DEFAULT) -> None:
    actual = sha1_of(cfg.rom_path)
    if actual != cfg.rom_sha1:
        raise RomMismatch(f"{cfg.rom_path}: sha1 {actual} != expected {cfg.rom_sha1}")
