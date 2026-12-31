import pytest
from mem import names as N

pytestmark = pytest.mark.rom


@pytest.fixture
def emu():
    from emu.pyboy_backend import open_emu
    e = open_emu()
    yield e
    e.close()


def test_step_advances_frames(emu):
    f0 = emu.frame
    emu.step(10)
    assert emu.frame == f0 + 10


def test_wram_rw_by_name(emu):
    emu.step(1)
    emu.write(N.W_PLAYER_MONEY, b"\x12\x34\x56")
    assert emu.read(N.W_PLAYER_MONEY, 3) == b"\x12\x34\x56"


def test_sram_roundtrip_all_banks(emu):
    pattern = bytes((i * 7 + 3) & 0xFF for i in range(N.SRAM_SIZE))
    emu.load_sram(pattern)
    assert emu.dump_sram() == pattern


def test_sram_given_at_construction():
    from emu.pyboy_backend import open_emu
    data = bytes([0xFF]) * N.SRAM_SIZE
    e = open_emu(sram=data)
    try:
        assert e.dump_sram() == data
    finally:
        e.close()


def test_state_roundtrip_is_deterministic(emu, tmp_path):
    emu.step(300)
    p = tmp_path / "s.state"
    emu.save_state(p)
    emu.step(200)
    h1 = emu.wram_hash()
    emu.load_state(p)
    emu.step(200)
    assert emu.wram_hash() == h1


def test_exec_hook_fires(emu):
    hits = []
    emu.hook("PlaceString", lambda: hits.append(emu.regs()["DE"]))
    emu.step(1500)
    assert hits, "PlaceString never executed in first 1500 frames"


def test_screenshot(emu, tmp_path):
    emu.step(60)
    p = tmp_path / "x.png"
    emu.screenshot(p)
    assert p.stat().st_size > 0


def test_state_restores_sram(emu, tmp_path):
    a = bytes((i * 7 + 3) & 0xFF for i in range(N.SRAM_SIZE))
    b = bytes((i * 11 + 5) & 0xFF for i in range(N.SRAM_SIZE))
    assert a != b
    emu.load_sram(a)
    emu.step(1)
    p = tmp_path / "s.state"
    emu.save_state(p)
    emu.load_sram(b)
    assert emu.dump_sram() == b
    emu.load_state(p)
    assert emu.dump_sram() == a
