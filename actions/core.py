"""Low-level input helpers. State is detected from RAM / on-screen text / exec hooks,
never from fixed frame counts.

RULE: never press a button while the game isn't polling for it; use these helpers.

* Menus (HandleMenuInput_, home/window.asm) draw the cursor, Delay3, and only then
  call JoypadLowSensitivity; a short tap inside that window is lost. Gate every menu
  press on `wait_menu_polling` (`select_menu_item`, `menu_tap` do this).
* The overworld polls the joypad (JoypadOverworld) only every few frames and
  _Joypad discards presses while wStatusFlags5.BIT_DISABLE_JOYPAD is set (e.g. just
  after a warp). Wait with `wait_overworld`, then *hold* buttons until their effect
  is visible (`hold_until`).
* `tap` / `mash_until` are raw and unchecked: only for screens without a menu
  (title, text prompts) where a lost press is harmless and re-tried.
"""
from __future__ import annotations

from typing import Callable

from mem import names as N
from mem.text import find_text

BOX_TILES = frozenset(range(0x79, 0x7F))  # box frame tiles $79-$7E (constants/charmap.asm)
_INPUT_BLOCK_MASK = (1 << N.BIT_DISABLE_JOYPAD) | (1 << N.BIT_SCRIPTED_MOVEMENT_STATE)


class ActionTimeout(RuntimeError):
    pass


def _screen(emu) -> str:
    return "\n".join(emu.screen_text())


def tap(emu, button: str, hold: int = 2, after: int = 6) -> None:
    emu.press(button, hold)
    emu.step(after)


def wait_until(emu, pred: Callable[[], bool], max_frames: int = 600) -> int:
    for k in range(max_frames + 1):
        if pred():
            return k
        emu.step(1)
    raise ActionTimeout(f"condition not met in {max_frames} frames; screen:\n" + _screen(emu))


def mash_until(emu, button: str, pred: Callable[[], bool],
               max_frames: int = 3000, interval: int = 8) -> None:
    start = emu.frame
    while True:
        if pred():
            return
        if emu.frame - start > max_frames:
            raise ActionTimeout(f"mash {button}: not met in {max_frames} frames; screen:\n"
                                + _screen(emu))
        emu.hold(button)
        emu.step(1)
        emu.release_all()
        for _ in range(interval - 1):
            if pred():
                return
            emu.step(1)


def hold_until(emu, button: str, pred: Callable[[], bool], max_frames: int = 60) -> None:
    """Hold `button` until pred() is true, then release (ActionTimeout otherwise)."""
    emu.hold(button)
    try:
        wait_until(emu, pred, max_frames=max_frames)
    finally:
        emu.release_all()


# ---- poll detection ---------------------------------------------------------
class CallProbe:
    """Context manager counting executions of a ROM routine (exec hook)."""

    def __init__(self, emu, name: str):
        self.emu, self.hits = emu, 0
        sym = emu.symbols[name]
        self.bank, self.addr = sym.bank, sym.addr

    def _cb(self):
        self.hits += 1

    def __enter__(self):
        self.emu.add_exec_hook(self.bank, self.addr, self._cb)
        return self

    def __exit__(self, *exc):
        self.emu.remove_exec_hook(self.bank, self.addr)


def wait_menu_polling(emu, max_frames: int = 120) -> None:
    """Wait until a menu calls JoypadLowSensitivity (HandleMenuInput, list menus,
    quantity chooser). A press starting on the next frame is then seen; and since a
    menu only polls again after it has handled the previous press, calling this after
    a press also means "that press has been processed"."""
    with CallProbe(emu, N.JOYPAD_LOW_SENSITIVITY) as probe:
        try:
            wait_until(emu, lambda: probe.hits > 0, max_frames=max_frames)
        except ActionTimeout as e:
            raise ActionTimeout(f"menu never polled the joypad: {e}") from None


def menu_tap(emu, button: str, hold: int = 2) -> None:
    """Poll-gated menu press: wait for the poll, press, wait until the menu polls
    again (= the press has been handled)."""
    wait_menu_polling(emu)
    emu.press(button, hold)
    wait_menu_polling(emu)


def cursor_row(emu) -> int | None:
    tm = emu.tilemap()
    for r in range(N.TILEMAP_H):
        row = tm[r * N.TILEMAP_W:(r + 1) * N.TILEMAP_W]
        if N.CURSOR_TILE in row:
            return r
    return None


def select_menu_item(emu, label: str, confirm: bool = True, max_moves: int = 20) -> None:
    """Move the cursor to the row showing `label` and (confirm) press A. Every press
    waits for the menu's joypad poll first. With confirm=False it returns with the
    cursor on `label` and the menu polling, so the caller's next press is seen."""
    try:
        wait_until(emu, lambda: find_text(emu.tilemap(), label) is not None, max_frames=300)
    except ActionTimeout as e:
        raise ActionTimeout(f"menu label {label!r} not shown: {e}") from None
    moves = 0
    while True:
        pos = find_text(emu.tilemap(), label)  # re-resolve: the list may scroll
        if pos is None:
            raise ActionTimeout(f"menu label {label!r} disappeared; screen:\n" + _screen(emu))
        target = pos[0]
        wait_until(emu, lambda: cursor_row(emu) is not None, max_frames=120)
        r = cursor_row(emu)
        if r == target:
            break
        if moves >= max_moves:
            raise ActionTimeout(f"cursor never reached {label!r}: last cursor row {r}, "
                                f"target row {target}; screen:\n" + _screen(emu))
        wait_menu_polling(emu)
        tap(emu, "down" if r < target else "up")
        moves += 1
    wait_menu_polling(emu)
    if confirm:
        tap(emu, "a")


# ---- overworld readiness ------------------------------------------------------
def box_on_screen(emu) -> bool:
    """True while any text box / menu frame is drawn (map tilesets don't use $79-$7E)."""
    return any(b in BOX_TILES for b in emu.tilemap())


def input_enabled(emu) -> bool:
    """_Joypad (engine/joypad.asm) discards presses while wStatusFlags5 bit
    BIT_DISABLE_JOYPAD is set (~12 frames after a warp), masks wJoyIgnore, and
    AreInputsSimulated replaces input while BIT_SCRIPTED_MOVEMENT_STATE is set."""
    return (emu.u8(N.W_JOY_IGNORE) == 0
            and emu.u8(N.W_STATUS_FLAGS5) & _INPUT_BLOCK_MASK == 0)


def wait_overworld(emu, map_id: int | None = None, polls: int = 3,
                   max_frames: int = 1200) -> None:
    """Wait until the overworld loop polls the joypad `polls` times in a row with
    input enabled, no box on screen and (if given) wCurMap == map_id.

    OverworldLoop only calls JoypadOverworld when the walk counter is 0 and no
    text/menu is running (DisplayTextID blocks the loop), so a poll means the
    player can act right now (home/overworld.asm)."""
    with CallProbe(emu, N.JOYPAD_OVERWORLD) as probe:
        run = 0

        def ok():
            nonlocal run
            hit, probe.hits = probe.hits, 0
            if not (input_enabled(emu) and not box_on_screen(emu)
                    and (map_id is None or emu.u8(N.W_CUR_MAP) == map_id)):
                run = 0
            else:
                run += hit
            return run >= polls
        try:
            wait_until(emu, ok, max_frames=max_frames)
        except ActionTimeout as e:
            raise ActionTimeout(f"overworld not ready (map {emu.u8(N.W_CUR_MAP):#x}, "
                                f"wanted {map_id}): {e}") from None
