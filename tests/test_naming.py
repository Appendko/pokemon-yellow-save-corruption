"""Naming-screen keyboard model (data/text/alphabets.asm, engine/menus/naming_screen.asm)."""
import pytest

from actions.game import NAMING_ED, naming_key


@pytest.mark.parametrize("ch,expected", [
    (0x80, ("upper", 1, 0)),   # A
    (0x88, ("upper", 1, 8)),   # I
    (0x91, ("upper", 2, 8)),   # R
    (0x99, ("upper", 3, 7)),   # Z
    (0xA0, ("lower", 1, 0)),   # a
    (0xB9, ("lower", 3, 7)),   # z
    (0x7F, ("any", 3, 8)),     # space: same cell on both pages
    (0xF1, ("any", 4, 0)),     # ×
    (0xE1, ("any", 4, 7)),     # <PK>
    (0xE2, ("any", 4, 8)),     # <MN>
    (0xE3, ("any", 5, 0)),     # -
    (0xE6, ("any", 5, 1)),     # ?
    (0xEF, ("any", 5, 3)),     # ♂
    (0xF5, ("any", 5, 4)),     # ♀
    (0xF4, ("any", 5, 7)),     # ,
])
def test_naming_key_positions(ch, expected):
    assert naming_key(ch) == expected


def test_naming_ed_key_is_row5_col8():
    assert NAMING_ED == (5, 8)


@pytest.mark.parametrize("ch", [0x50, 0xFF, 0xF6, 0xF0, 0x00])
def test_naming_key_rejects_chars_not_on_the_keyboard(ch):
    with pytest.raises(ValueError):
        naming_key(ch)
