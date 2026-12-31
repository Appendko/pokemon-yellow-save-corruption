from pathlib import Path
from mem.symbols import Symbols, Symbol

FIX = Path(__file__).parent / "fixtures" / "mini.sym"


def syms():
    return Symbols.load(FIX)


def test_lookup():
    s = syms()
    assert s["wNumBagItems"] == Symbol("wNumBagItems", 0, 0xD31C)
    assert s.addr("wBagItems") == 0xD31D
    assert "Bankswitch.loop" in s


def test_name_at_exact_and_offset():
    s = syms()
    assert s.name_at(0xD31C) == ("wNumBagItems", 0)
    assert s.name_at(0xD320) == ("wBagItems", 3)


def test_name_at_prefers_first_declared_and_skips_locals():
    s = syms()
    assert s.name_at(0xD16B) == ("wPartyMons", 0)
    assert s.name_at(0x0039) == ("Bankswitch", 1)


def test_sram_is_bank_aware():
    s = syms()
    assert s.name_at(0xA000, bank=2) == ("sBox1", 0)
    assert s.name_at(0xA5A4, bank=1) == ("sMainData", 1)
    assert s.name_at(0xA000, bank=1) is None


def test_describe():
    s = syms()
    assert s.describe(0xD31C) == "wNumBagItems"
    assert s.describe(0xD31F) == "wBagItems+0x02"
    assert s.describe(0xFF00) == "$FF00"


def test_value_name_constant_lines_are_skipped():
    s = syms()
    assert "wNumBagItems" in s
    assert "AGATHASROOM_AGATHA" not in s


def test_in_range():
    s = syms()
    names = [x.name for x in s.in_range(0xD160, 0xD170)]
    assert names == ["wPartyCount", "wPartySpecies", "wPartyMons", "wPartyMon1", "wPartyMon1Species"]
