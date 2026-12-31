"""E5: pure model of the party SWITCH (SwitchPartyMon_InitVarOrSwapData,
pokeyellow engine/menus/start_sub_menus.asm:735-856) on an 8 KiB WRAM image."""
import pytest

from mem import layouts as L
from mem.symbols import Symbols

# real pokeyellow addresses (sym/pokeyellow.sym)
S = Symbols.parse("""
00:c3a0 wTileMap
00:cc97 wSwitchPartyMonTempBuffer
00:d162 wPartyCount
00:d163 wPartySpecies
00:d16a wPartyMons
00:d272 wPartyMonOT
00:d2b4 wPartyMonNicks
00:d2f6 wPokedexOwned
""")


def image() -> bytes:
    """Every byte distinct enough to trace: low byte of its address xor its page."""
    return bytes(((0xC000 + k) & 0xFF) ^ ((0xC000 + k) >> 8) for k in range(0x2000))


def at(img: bytes, addr: int, n: int = 1) -> bytes:
    i = L.wram_index(addr)
    return bytes(img[i:i + n])


def test_wram_index_echo_and_unmodeled():
    assert L.wram_index(0xC000) == 0 and L.wram_index(0xDFFF) == 0x1FFF
    assert L.wram_index(0xE000) == 0 and L.wram_index(0xFDFF) == 0x1DFF  # echo RAM
    for a in (0xBFFF, 0xFE00, 0xFF80):
        with pytest.raises(L.UnmodeledAddress):
            L.wram_index(a)


def test_switch_disjoint_slots_exchanges_all_four_fields():
    before = image()
    after = L.simulate_switch(S, before, 1, 4)
    for field in ("species", "struct", "ot", "nick"):
        r1, r4 = L.party_slot_ranges(S, 1)[field], L.party_slot_ranges(S, 4)[field]
        assert at(after, r1.start, len(r1)) == at(before, r4.start, len(r4)), field
        assert at(after, r4.start, len(r4)) == at(before, r1.start, len(r1)), field


def test_switch_same_slot_is_a_no_op():
    before = image()
    assert L.simulate_switch(S, before, 7, 7) == before


def test_switch_overlapping_fields_follow_source_order():
    # first=9, second=6: struct 9 = $D2F6-$D321 contains nick 6 ($D2F6-$D300) and
    # nick 9 ($D317-$D321). Order: species, struct, OT, nick; each field does
    # temp <- second; second <- first; first <- temp.
    before = image()
    after = L.simulate_switch(S, before, 9, 6)
    # struct step puts old struct 6 ($D272..) into $D2F6..$D321; nick step then swaps
    # $D2F6..$D300 (nick 6) with $D317..$D321 (nick 9), both now holding old struct 6
    assert at(after, 0xD2F6, 11) == at(before, 0xD272 + 0x21, 11)
    assert at(after, 0xD317, 11) == at(before, 0xD272, 11)
    assert at(after, 0xD301, 0x16) == at(before, 0xD272 + 11, 0x16)
    # struct 6 got old struct 9 in full (nick step does not touch $D272..$D29D)
    assert at(after, 0xD272, 44) == at(before, 0xD2F6, 44)
    # an atomic exchange of the 4 fields would differ:
    assert at(after, 0xD2F6, 11) != at(before, 0xD317, 11)


def test_switch_writes_the_temp_buffer():
    before = image()
    after = L.simulate_switch(S, before, 1, 4)
    # last use of wSwitchPartyMonTempBuffer: nick of the second slot (11 bytes),
    # the rest still holds the second slot's struct
    nick4 = L.party_slot_ranges(S, 4)["nick"]
    st4 = L.party_slot_ranges(S, 4)["struct"]
    assert at(after, 0xCC97, 11) == at(before, nick4.start, 11)
    assert at(after, 0xCC97 + 11, 33) == at(before, st4.start + 11, 33)


def test_switch_unmodeled_slot_raises():
    with pytest.raises(L.UnmodeledAddress):
        L.simulate_switch(S, image(), 6, 260)  # struct 260 = $FE1A.. (OAM)
    # the highest menu slot stays in echo RAM: struct 254 = $FD12-$FD3D
    L.simulate_switch(S, image(), 6, 254)


def test_switch_touched_addresses():
    t = L.switch_touched(S, 1, 4)
    assert 0xD164 in t and 0xD167 in t            # species
    assert 0xCC97 in t                            # temp buffer
    assert L.party_slot_ranges(S, 4)["nick"].stop - 1 in t


def test_party_cursor_addr():
    # party menu: wTopMenuItemY = 1, wTopMenuItemX = 0, 2 rows per item (PlaceMenuCursor,
    # home/window.asm:121-190)
    assert L.party_cursor_addr(S, 0) == 0xC3A0 + 20
    assert L.party_cursor_addr(S, 98) == 0xC3B4 + 40 * 98 == 0xD304
