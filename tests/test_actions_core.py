import types

import pytest
from actions.core import (mash_until, select_menu_item, ActionTimeout, wait_menu_polling,
                          menu_tap, wait_overworld)
from mem import names as N
from mem.text import screen_rows

INV = {}
for _i in range(26):
    INV[chr(65 + _i)] = 0x80 + _i
INV[" "] = 0x7F


def make_tm(labels: dict[int, str], cursor_row=None):
    tm = bytearray([0x7F] * (N.TILEMAP_W * N.TILEMAP_H))
    for r, s in labels.items():
        for i, ch in enumerate(s):
            tm[r * N.TILEMAP_W + 2 + i] = INV[ch]
    if cursor_row is not None:
        tm[cursor_row * N.TILEMAP_W + 1] = N.CURSOR_TILE
    return bytes(tm)


class FakeEmu:
    """Scripted menu: cursor moves on up/down presses; optional cursor-hidden frames.

    Joypad polls are modelled like HandleMenuInput_: the menu calls
    JoypadLowSensitivity every frame once it is ready (cursor shown and
    frame >= poll_from); after handling a press it is busy for `busy` frames
    (PlaceMenuCursor + Delay3). Exec hooks on the poll routines fire accordingly.
    A press that starts while the menu is not polling is recorded in `lost`."""
    MENU_POLL = (0, 0x381E)   # JoypadLowSensitivity
    OW_POLL = (0, 0x0C51)     # JoypadOverworld

    def __init__(self, labels, cursor=0, hidden_frames=0, poll_from=0, busy=3,
                 overworld_from=None):
        self.labels = labels
        self.cursor = cursor
        self.hidden = hidden_frames
        self.frame = 0
        self.presses = []
        self.press_frames = []
        self.lost = []
        self.held = None
        self.poll_from = poll_from
        self.busy = busy
        self.overworld_from = overworld_from
        self.hooks = {}
        self.symbols = {
            "JoypadLowSensitivity": types.SimpleNamespace(bank=0, addr=self.MENU_POLL[1]),
            "JoypadOverworld": types.SimpleNamespace(bank=0, addr=self.OW_POLL[1]),
        }

    def add_exec_hook(self, bank, addr, cb):
        assert (bank, addr) not in self.hooks
        self.hooks[(bank, addr)] = cb

    def remove_exec_hook(self, bank, addr):
        del self.hooks[(bank, addr)]

    def polling(self):
        return self.hidden == 0 and self.frame >= self.poll_from

    def tilemap(self):
        return make_tm(self.labels, None if self.hidden > 0 else self.cursor)

    def screen_text(self):
        return screen_rows(self.tilemap())

    def has_text(self, s):
        return any(s in r for r in self.screen_text())

    def u8(self, _):
        return 0

    def step(self, frames=1):
        for _ in range(frames):
            self.frame += 1
            self.hidden = max(0, self.hidden - 1)
            if self.polling() and self.MENU_POLL in self.hooks:
                self.hooks[self.MENU_POLL]()
            if (self.overworld_from is not None and self.frame >= self.overworld_from
                    and self.frame % 2 == 0 and self.OW_POLL in self.hooks):
                self.hooks[self.OW_POLL]()

    def _register(self, b):
        self.presses.append(b)
        self.press_frames.append(self.frame)
        if not self.polling():
            self.lost.append(b)
            return False
        self.poll_from = self.frame + 1 + self.busy
        return True

    def press(self, b, frames=2):
        if self._register(b):
            if b == "down":
                self.cursor += 2
            elif b == "up":
                self.cursor -= 2
        self.step(frames + 1)

    def hold(self, b):
        self.held = b

    def release_all(self):
        if self.held is not None:
            self.presses.append(self.held)
        self.held = None


MENU = {0: "NEW GAME", 2: "CONTINUE", 4: "OPTION"}


def test_mash_until_no_extra_press():
    e = FakeEmu(MENU)
    mash_until(e, "start", lambda: len(e.presses) >= 3, interval=4)
    assert e.presses == ["start"] * 3


def test_select_moves_then_presses_a():
    e = FakeEmu(MENU, cursor=0)
    select_menu_item(e, "OPTION")
    assert e.presses == ["down", "down", "a"]


def test_select_no_confirm():
    e = FakeEmu(MENU, cursor=0)
    select_menu_item(e, "OPTION", confirm=False)
    assert e.presses == ["down", "down"]


def test_missing_cursor_does_not_eat_moves():
    e = FakeEmu(MENU, cursor=0, hidden_frames=50)
    select_menu_item(e, "OPTION", max_moves=2)
    assert e.presses == ["down", "down", "a"]


def test_timeout_includes_diagnostics():
    e = FakeEmu(MENU, cursor=0)
    e.press = lambda b, frames=2: e.step(3)  # cursor never moves
    with pytest.raises(ActionTimeout) as ei:
        select_menu_item(e, "OPTION", max_moves=3)
    msg = str(ei.value)
    assert "OPTION" in msg and "NEW GAME" in msg
    assert "cursor row 0" in msg and "target row 4" in msg


def test_label_disappearing_raises():
    e = FakeEmu(MENU, cursor=0)
    orig = e.press
    def press(b, frames=2):
        orig(b, frames)
        e.labels = {0: "NEW GAME"}
    e.press = press
    with pytest.raises(ActionTimeout) as ei:
        select_menu_item(e, "OPTION")
    assert "NEW GAME" in str(ei.value)


def test_select_waits_for_menu_poll_before_each_press():
    # menu draws its cursor at once but only starts polling at frame 10 (Delay3-like)
    e = FakeEmu(MENU, cursor=0, poll_from=10, busy=8)
    select_menu_item(e, "OPTION")
    assert e.presses == ["down", "down", "a"]
    assert e.lost == []
    assert e.press_frames[0] >= 10


def test_select_no_confirm_returns_with_menu_polling():
    e = FakeEmu(MENU, cursor=4, poll_from=7)
    select_menu_item(e, "OPTION", confirm=False)
    assert e.presses == [] and e.polling()


def test_select_raises_if_menu_never_polls():
    e = FakeEmu(MENU, cursor=0, poll_from=10**9)
    with pytest.raises(ActionTimeout) as ei:
        select_menu_item(e, "OPTION")
    assert "never polled" in str(ei.value)
    assert e.presses == []


def test_menu_tap_waits_for_poll_and_handling():
    e = FakeEmu(MENU, cursor=0, poll_from=5, busy=6)
    menu_tap(e, "down")
    assert e.lost == [] and e.cursor == 2
    assert e.polling()          # returned only after the menu polled again


def test_wait_menu_polling_timeout():
    e = FakeEmu(MENU, poll_from=10**9)
    with pytest.raises(ActionTimeout):
        wait_menu_polling(e, max_frames=20)


def test_wait_overworld_needs_consecutive_polls():
    e = FakeEmu({}, overworld_from=30)
    wait_overworld(e, polls=3, max_frames=100)
    assert e.frame >= 34       # polls at frames 30, 32, 34


def test_wait_overworld_timeout_without_polls():
    e = FakeEmu({})
    with pytest.raises(ActionTimeout) as ei:
        wait_overworld(e, max_frames=50)
    assert "overworld not ready" in str(ei.value)
