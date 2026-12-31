import pytest
from pathlib import Path
import config


def test_default_sha1_is_pinned():
    assert config.DEFAULT.rom_sha1 == "cc7d03262ebfaf2f06772c1a480c7d9d5f4a38e1"


def test_verify_rom_rejects_wrong_file(tmp_path: Path):
    fake = tmp_path / "x.gbc"
    fake.write_bytes(b"\x00" * 16)
    cfg = config.GameConfig(rom_path=fake, sym_path=tmp_path / "x.sym",
                            rom_sha1=config.DEFAULT.rom_sha1)
    with pytest.raises(config.RomMismatch):
        config.verify_rom(cfg)


@pytest.mark.rom
def test_verify_real_rom():
    config.verify_rom(config.DEFAULT)
