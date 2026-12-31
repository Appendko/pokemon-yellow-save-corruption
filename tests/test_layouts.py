import pytest
from pathlib import Path
from mem.symbols import Symbols
from mem import layouts as L

S = Symbols.load(Path(__file__).parent / "fixtures" / "mini.sym")


def test_bag_slot_addr():
    assert L.bag_slot_addr(S, 0) == (0xD31D, 0xD31E)
    assert L.bag_slot_addr(S, 127) == (0xD31D + 254, 0xD31D + 255)
    # the game doubles the index in 8 bits: slot 254 -> offset 508 & 0xFF = 252 (slot 126)
    assert L.bag_slot_addr(S, 254) == (0xD31D + 252, 0xD31D + 253)


def test_bag_slot_addr_wraps_at_128():
    # E2: tossing slot 136 decremented slot 8's quantity (results/e2_toss_samples.json)
    for i in (136, 140, 169, 217, 226):
        assert L.bag_slot_addr(S, i) == L.bag_slot_addr(S, i - 128)
    assert L.effective_slot(136) == 8 and L.effective_slot(127) == 127
    with pytest.raises(IndexError):
        L.bag_slot_addr(S, 255)


def test_bag_display_addr_does_not_wrap_within_window():
    # PrintListMenuEntries wraps only the window start, then steps with 16-bit inc de
    assert L.bag_display_addr(S, 126, 2) == (0xD31D + 256, 0xD31D + 257)
    assert L.bag_display_addr(S, 130, 0) == L.bag_slot_addr(S, 2)
    assert L.bag_display_addr(S, 0, 3) == L.bag_slot_addr(S, 3)


def test_bag_slot_table_names():
    t = L.bag_slot_table(S)
    assert len(t) == 255
    assert t[0]["id_name"] == "wBagItems"
    assert t[1]["qty_name"] == "wBagItems+0x03"
    assert t[136]["effective_slot"] == 8 and t[136]["id_addr"] == t[8]["id_addr"]


def test_party_slot_ranges():
    r = L.party_slot_ranges(S, 1)
    assert r["species"] == range(0xD165, 0xD166)
    assert r["struct"] == range(0xD16B + 0x2C, 0xD16B + 0x58)
    assert "ot" not in r and "nick" not in r


def test_named_diff():
    before = bytes([0x00, 0x01, 0x02])
    after = bytes([0xFF, 0x01, 0x05])
    d = L.named_diff(S, 0xD31C, before, after)
    assert d == [
        {"addr": "$D31C", "name": "wNumBagItems", "before": "0x00", "after": "0xFF"},
        {"addr": "$D31E", "name": "wBagItems+0x01", "before": "0x02", "after": "0x05"},
    ]


def test_sram_sections():
    secs = L.sram_sections(S)
    names = [(s["bank"], s["name"]) for s in secs]
    assert names == [(1, "sPlayerName"), (1, "sMainData"), (1, "sMainDataCheckSum"), (2, "sBox1")]
    assert secs[0]["end"] == 0xA5A3 and secs[-1]["end"] == 0xC000


def test_sram_sections_aliases():
    alias = Symbols.parse(
        "01:a598 sGameData\n01:a598 sPlayerName\n01:a5a3 sMainData\n"
        "01:b523 sGameDataEnd\n01:b523 sMainDataCheckSum\n02:a000 sBox1\n"
    )
    assert L.sram_sections(alias) == [
        {"bank": 1, "start": 0xA598, "end": 0xA5A3, "name": "sGameData", "aliases": ["sPlayerName"]},
        {"bank": 1, "start": 0xA5A3, "end": 0xB523, "name": "sMainData", "aliases": []},
        {"bank": 1, "start": 0xB523, "end": 0xC000, "name": "sGameDataEnd", "aliases": ["sMainDataCheckSum"]},
        {"bank": 2, "start": 0xA000, "end": 0xC000, "name": "sBox1", "aliases": []},
    ]


def test_popcount():
    assert L.popcount(b"\xff" * 19) == 152
