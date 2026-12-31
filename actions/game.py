"""Named actions (button sequences). Also the primitives for the deferred route search.

All presses go through the poll-aware helpers in actions.core (see its docstring):
menu presses wait for the menu's joypad poll, overworld buttons are held until their
effect is visible, and every wait is bounded and raises ActionTimeout with the screen.
"""
from __future__ import annotations

from actions.core import (ActionTimeout, _screen, cursor_row, hold_until,
                          mash_until, menu_tap, select_menu_item, wait_menu_polling,
                          wait_overworld, wait_until)
from mem import names as N
from mem.layouts import bag_slot_addr
from mem.text import decode

DIRS = ("up", "down", "left", "right")
_DELTA = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


# ---- boot / title ----------------------------------------------------------
def boot_to_main_menu(emu) -> str:
    """Power-on -> main menu. Returns "continue" | "new_only" | "destroyed".

    The "file data is destroyed!" text (engine/menus/save.asm TryLoadSaveFile,
    ends with `prompt`) is shown before the main menu; for "destroyed" it is
    dismissed with A and we return once the (NEW GAME-only) main menu is drawn.
    Mashing stops the frame the menu text appears, i.e. before HandleMenuInput's
    first poll, so no menu item gets selected by accident."""
    def seen():
        return emu.has_text("CONTINUE") or emu.has_text("NEW GAME") or emu.has_text("destroyed")
    mash_until(emu, "start", seen, max_frames=6000)
    if emu.has_text("destroyed"):
        mash_until(emu, "a", lambda: emu.has_text("NEW GAME"), max_frames=600)
        return "destroyed"
    return "continue" if emu.has_text("CONTINUE") else "new_only"


def delete_save(emu) -> None:
    """From power-on: hold UP+B+SELECT through the title until "Clear all saved
    data?" (data/text/text_3.asm), then answer YES."""
    emu.hold(["up", "b", "select"])
    try:
        wait_until(emu, lambda: emu.has_text("Clear"), max_frames=6000)
    finally:
        emu.release_all()
    select_menu_item(emu, "YES")
    wait_until(emu, lambda: not emu.has_text("Clear"), max_frames=300)


def set_text_speed_fast(emu) -> None:
    """Main menu -> OPTION -> TEXT SPEED FAST -> back to the main menu.

    DisplayOptionMenu_ (engine/menus/options.asm) polls only every 3 frames, so
    LEFT and B are held until their effect shows instead of tapped."""
    select_menu_item(emu, "OPTION")
    wait_until(emu, lambda: emu.has_text("TEXT SPEED"), max_frames=120)
    for _ in range(4):
        speed = emu.u8(N.W_OPTIONS) & 0x0F
        if speed == N.TEXT_DELAY_FAST:
            break
        hold_until(emu, "left", lambda: emu.u8(N.W_OPTIONS) & 0x0F != speed, max_frames=60)
    if emu.u8(N.W_OPTIONS) & 0x0F != N.TEXT_DELAY_FAST:
        raise ActionTimeout(f"text speed stuck at {emu.u8(N.W_OPTIONS) & 0x0F}; screen:\n"
                            + _screen(emu))
    hold_until(emu, "b", lambda: not emu.has_text("TEXT SPEED"), max_frames=60)
    wait_until(emu, lambda: emu.has_text("NEW GAME") and cursor_row(emu) is not None,
               max_frames=300)


# ---- naming screen -----------------------------------------------------------
# The keyboard grid (data/text/alphabets.asm): 5 rows x 9 columns per page; rows 1-3 are
# letters (page-specific), rows 4-5 symbols (same on both pages). Row 5 column 8 is <ED>
# (submit). Values from constants/charmap.asm.
_NAMING_LETTERS = {
    "upper": (bytes(range(0x80, 0x89)), bytes(range(0x89, 0x92)), bytes(range(0x92, 0x9A)) + b"\x7f"),
    "lower": (bytes(range(0xA0, 0xA9)), bytes(range(0xA9, 0xB2)), bytes(range(0xB2, 0xBA)) + b"\x7f"),
}
_NAMING_SYMBOLS = (bytes([0xF1, 0x9A, 0x9B, 0x9C, 0x9D, 0x9E, 0x9F, 0xE1, 0xE2]),   # ×():;[]<PK><MN>
                   bytes([0xE3, 0xE6, 0xE7, 0xEF, 0xF5, 0xF3, 0xF2, 0xF4]))         # -?!♂♀/<DOT>,
NAMING_ED = (5, 8)
W_ALPHABET_CASE = "wAlphabetCase"   # 0 = upper case page (PrintAlphabet, naming_screen.asm:352-360)
W_STRING_BUFFER = "wStringBuffer"   # the name being typed ('@'-terminated)


def naming_key(ch: int) -> tuple[str, int, int]:
    """(page, row, column) of character byte `ch` on the naming keyboard. page is "upper",
    "lower" or "any" (same cell on both pages); row = wCurrentMenuItem (1-5), column
    = (wTopMenuItemX - 1) / 2 (0-8) (engine/menus/naming_screen.asm:272-322).
    ValueError for a byte that is not a key."""
    hits = {}
    for page, rows in _NAMING_LETTERS.items():
        for r, row in enumerate(rows):
            if ch in row:
                hits[page] = (r + 1, row.index(ch))
    if hits:
        if len(hits) == 2 and hits["upper"] == hits["lower"]:
            return ("any",) + hits["upper"]
        (page, pos), = hits.items()
        return (page,) + pos
    for r, row in enumerate(_NAMING_SYMBOLS):
        if ch in row:
            return ("any", r + 4, row.index(ch))
    raise ValueError(f"0x{ch:02X} is not on the naming keyboard")


def _naming_cursor(emu) -> int:
    a = emu.symbols.addr("wMenuCursorLocation")
    return emu.u8(a) | emu.u8(a + 1) << 8


def _naming_pos(emu) -> tuple[int, int]:
    """(row, column) from wMenuCursorLocation (PlaceMenuCursor puts ▶ at wTileMap +
    20 * (3 + 2 * row) + 1 + 2 * column). Not wCurrentMenuItem: the input loop saves it,
    calls AnimatePartyMon_ForceSpeed1 (which overwrites it) and restores it
    (naming_screen.asm:127-131), so at a frame boundary it can read 0."""
    off = _naming_cursor(emu) - emu.symbols.addr(N.W_TILEMAP)
    r, c = divmod(off, N.TILEMAP_W)
    return (r - 3) // 2, (c - 1) // 2


def _naming_typed(emu) -> bytes:
    buf = emu.read(W_STRING_BUFFER, N.NAME_LENGTH)
    return buf[:buf.index(0x50)] if 0x50 in buf else buf


def type_name(emu, name: bytes, log: list[dict] | None = None) -> None:
    """Naming screen open (DisplayNamingScreen polling input) with an empty buffer: type
    `name` key by key with poll-gated presses, then submit with START. Each key: switch
    page with SELECT if needed, move up/down (rows 1-5 only, so the case-switch row 6 is
    never crossed), left/right, check the tile right of the cursor is the wanted char
    (A reads that tile, naming_screen.asm:223-229), press A, check wStringBuffer grew by
    exactly that byte. `log` gets one entry per key (page, row, column, presses)."""
    if not 1 <= len(name) <= 7:   # PLAYER_NAME_LENGTH - 1 (naming_screen.asm:241-243)
        raise ValueError(f"name must be 1-7 characters, got {len(name)}")
    if _naming_typed(emu):
        raise ActionTimeout(f"type_name: buffer not empty ({_naming_typed(emu).hex(' ')})")
    for k, ch in enumerate(name):
        page, row, col = naming_key(ch)
        presses: list[str] = []
        case = "lower" if emu.u8(W_ALPHABET_CASE) else "upper"
        if page != "any" and page != case:
            menu_tap(emu, "select")
            presses.append("select")
        for axis, target, dirs in ((0, row, ("down", "up")), (1, col, ("right", "left"))):
            for _ in range(10):
                cur = _naming_pos(emu)
                if cur[axis] == target:
                    break
                d = dirs[0] if cur[axis] < target else dirs[1]
                menu_tap(emu, d)
                presses.append(d)
                if _naming_pos(emu) == cur:
                    raise ActionTimeout(f"type_name: {d} did not move the cursor from "
                                        f"row/col {cur}; screen:\n{_screen(emu)}")
            else:
                raise ActionTimeout(f"type_name: never reached row {row} col {col} "
                                    f"(at {_naming_pos(emu)}); screen:\n{_screen(emu)}")
        shown = emu.u8(_naming_cursor(emu) + 1)
        if shown != ch:
            raise ActionTimeout(f"type_name: key at row {row} col {col} shows 0x{shown:02X}, "
                                f"wanted 0x{ch:02X}; screen:\n{_screen(emu)}")
        before = _naming_typed(emu)
        menu_tap(emu, "a")
        presses.append("a")
        if _naming_typed(emu) != before + bytes([ch]):
            raise ActionTimeout(f"type_name: buffer {_naming_typed(emu).hex(' ')} after key "
                                f"0x{ch:02X} (was {before.hex(' ')}); screen:\n{_screen(emu)}")
        if log is not None:
            log.append({"char": f"0x{ch:02X}", "char_text": decode(bytes([ch])),
                        "page": "lower" if emu.u8(W_ALPHABET_CASE) else "upper",
                        "row": row, "column": col, "presses": presses,
                        "screen": emu.screen_text()})
    wait_menu_polling(emu)
    emu.press("start", 2)
    if log is not None:
        log.append({"submit": "start"})


def new_game(emu, player: str = "YELLOW", rival: str | bytes = "BLUE",
             naming_log: list[dict] | None = None) -> None:
    """Main menu -> NEW GAME -> names -> Red's room (2F), controllable.

    A str name is a menu entry from constants/player_constants.asm
    (PLAYERNAME1..3 = YELLOW/ASH/JACK, RIVALNAME1..3 = BLUE/GARY/JOHN). A bytes `rival` is a
    custom name: NEW NAME -> type_name (its key log goes to `naming_log`); the naming
    screen copies wStringBuffer (11 bytes) to wRivalName on submit (naming_screen.asm:156-160)."""
    select_menu_item(emu, "NEW GAME")
    for name, sym in ((player, N.W_PLAYER_NAME), (rival, N.W_RIVAL_NAME)):
        mash_until(emu, "a", lambda: emu.has_text("NEW NAME"), max_frames=6000)
        if isinstance(name, bytes):
            select_menu_item(emu, "NEW NAME")
            wait_until(emu, lambda: emu.has_text("NAME?"), max_frames=600)
            wait_menu_polling(emu)
            type_name(emu, name, naming_log)
            try:
                wait_until(emu, lambda: emu.read(sym, len(name) + 1) == name + b"\x50",
                           max_frames=600)
            except ActionTimeout as e:
                raise ActionTimeout(f"{sym} is {emu.read(sym, N.NAME_LENGTH).hex(' ')}, "
                                    f"wanted {name.hex(' ')}: {e}") from None
            continue
        select_menu_item(emu, name)
        # the name is copied to WRAM after the pic slides back (oak_speech2.asm)
        try:
            wait_until(emu, lambda: decode(emu.read(sym, N.NAME_LENGTH)) == name,
                       max_frames=300)
        except ActionTimeout as e:
            got = decode(emu.read(sym, N.NAME_LENGTH))
            raise ActionTimeout(f"{sym} is {got!r}, wanted {name!r}: {e}") from None
    # The last intro text (_OakSpeechText3) ends "...awaits! Let's go!" and closes
    # by itself ("done"). Stop pressing A there: in the room the player faces the
    # SNES, and further A presses would open its text.
    mash_until(emu, "a", lambda: emu.has_text("awaits"), max_frames=6000)
    wait_overworld(emu, N.MAP_REDS_HOUSE_2F, max_frames=1200)


# ---- overworld -------------------------------------------------------------
def _pos(emu) -> tuple[int, int, int]:
    return emu.u8(N.W_CUR_MAP), emu.u8(N.W_X_COORD), emu.u8(N.W_Y_COORD)


def walk(emu, direction: str, steps: int = 1) -> None:
    """One tile at a time: hold the direction until wXCoord/wYCoord/wCurMap change,
    release, then wait until the overworld polls the joypad again (this also waits
    out warps). A step that doesn't move us within 40 frames (wall, NPC) raises
    ActionTimeout; so does a step that lands anywhere but the adjacent tile."""
    if direction not in DIRS:
        raise ValueError(f"direction must be one of {DIRS}")
    dx, dy = _DELTA[direction]
    for k in range(steps):
        wait_overworld(emu, polls=1, max_frames=1200)
        before = _pos(emu)
        emu.hold(direction)
        try:
            wait_until(emu, lambda: _pos(emu) != before, max_frames=40)
        except ActionTimeout as e:
            raise ActionTimeout(f"blocked walking {direction} (step {k + 1}/{steps}) "
                                f"at map/x/y {before}: {e}") from None
        finally:
            emu.release_all()
        wait_overworld(emu, polls=1, max_frames=1200)
        after = _pos(emu)
        if after[0] == before[0] and after[1:] != (before[1] + dx, before[2] + dy):
            raise ActionTimeout(f"walk {direction}: expected one tile from {before}, got {after}")


def walk_to(emu, x: int, y: int, order: str = "xy") -> None:
    for axis in order:
        _, cx, cy = _pos(emu)
        if axis == "x" and cx != x:
            walk(emu, "right" if x > cx else "left", abs(x - cx))
        if axis == "y" and cy != y:
            walk(emu, "down" if y > cy else "up", abs(y - cy))


# new_game leaves us at (3,6); (3,5) is the SNES and (6,6) a plant (both block),
# so go up the x=5 column. The last waypoint is the stairs warp.
REDS_2F_ROUTE = ((5, 6), (5, 1), (7, 1))


def goto_save_point(emu) -> None:
    """Red's house 2F -> stairs warp (7,1) -> 1F (data/maps/objects/RedsHouse2F.asm:
    warp_event 7, 1, REDS_HOUSE_1F, 3). Ends on 1F at (7,1), controllable."""
    if emu.u8(N.W_CUR_MAP) != N.MAP_REDS_HOUSE_2F:
        raise ActionTimeout(f"goto_save_point: not on REDS_HOUSE_2F (map {emu.u8(N.W_CUR_MAP):#x})")
    for x, y in REDS_2F_ROUTE:
        walk_to(emu, x, y, order="xy")
    wait_overworld(emu, N.MAP_REDS_HOUSE_1F, max_frames=600)


# ---- start menu / save -----------------------------------------------------
def open_start_menu(emu) -> None:
    """From the controllable overworld. Returns with the start menu polling input."""
    wait_overworld(emu, polls=1)
    hold_until(emu, "start", lambda: emu.has_text("SAVE") and emu.has_text("OPTION"),
               max_frames=120)
    wait_until(emu, lambda: cursor_row(emu) is not None, max_frames=60)
    wait_menu_polling(emu)


def close_menus(emu, max_presses: int = 10) -> None:
    """Press B until back in the controllable overworld (no box, joypad polled).
    Each B is pressed only while a menu or text prompt is polling
    (JoypadLowSensitivity, also used by WaitForTextScrollButtonPress)."""
    for _ in range(max_presses):
        try:
            wait_overworld(emu, polls=1, max_frames=20)
            return
        except ActionTimeout:
            pass
        wait_menu_polling(emu, max_frames=300)
        emu.press("b", 2)
    wait_overworld(emu, polls=1, max_frames=120)


def save_until_yes(emu) -> int:
    """Overworld -> START -> SAVE -> "Would you like to SAVE the game?" with the cursor
    on YES and the YES/NO menu polling the joypad. Returns emu.frame: the caller
    presses A on exactly this frame (frame 0). SaveMenu (engine/menus/save.asm)
    calls SaveGameData right after YES; "Saving..." is printed only afterwards."""
    open_start_menu(emu)
    select_menu_item(emu, "SAVE")
    wait_until(emu, lambda: emu.has_text("SAVE the game") and emu.has_text("YES")
               and emu.has_text("NO"), max_frames=300)
    select_menu_item(emu, "YES", confirm=False)
    if emu.u8(N.W_CURRENT_MENU_ITEM) != 0:
        raise ActionTimeout(f"YES/NO cursor on item {emu.u8(N.W_CURRENT_MENU_ITEM)}, not YES; "
                            f"screen:\n{_screen(emu)}")
    return emu.frame


def save_and_cut(emu, frame_offset: int) -> bytes:
    """save_until_yes, hold A from frame 0 (released after frame 1), advance until
    `frame_offset` frames after frame 0, then return the SRAM (= power cut there)."""
    if frame_offset < 0:
        raise ValueError(f"frame_offset must be >= 0, got {frame_offset}")
    save_until_yes(emu)
    emu.hold("a")                    # frame 0 = this frame
    held = min(2, frame_offset)
    emu.step(held)
    emu.release_all()
    emu.step(frame_offset - held)
    return emu.dump_sram()


# ---- party -----------------------------------------------------------------
def open_party(emu) -> None:
    """START -> POKéMON -> party menu ("Choose a POKéMON"), polling input. With
    wPartyCount == 0 StartMenu_Pokemon just redisplays the start menu, so this raises."""
    open_start_menu(emu)
    if emu.u8(N.W_PARTY_COUNT) == 0:
        raise ActionTimeout("open_party: wPartyCount is 0, the party menu does not open "
                            "(StartMenu_Pokemon -> RedisplayStartMenu)")
    select_menu_item(emu, "POKéMON")
    wait_until(emu, lambda: emu.has_text("Choose"), max_frames=300)
    wait_menu_polling(emu)


def _menu_to(emu, index: int, max_moves: int = 300) -> None:
    """Move a HandleMenuInput menu to wCurrentMenuItem == index with poll-gated
    presses; a handled press that doesn't change the item raises."""
    for _ in range(max_moves):
        cur = emu.u8(N.W_CURRENT_MENU_ITEM)
        if cur == index:
            return
        d = "down" if cur < index else "up"
        menu_tap(emu, d)
        if emu.u8(N.W_CURRENT_MENU_ITEM) == cur:
            raise ActionTimeout(f"menu item stuck at {cur} after a handled {d} press "
                                f"(target {index}); screen:\n{_screen(emu)}")
    raise ActionTimeout(f"menu never reached index {index} (at {emu.u8(N.W_CURRENT_MENU_ITEM)}); "
                        f"screen:\n{_screen(emu)}")


def swap_party(emu, i: int, j: int) -> None:
    """Party menu must be open (polling). i/j are 0-based slots."""
    _menu_to(emu, i)
    menu_tap(emu, "a")                      # opens STATS / SWITCH / CANCEL
    select_menu_item(emu, "SWITCH")
    wait_until(emu, lambda: emu.has_text("Move"), max_frames=300)  # "Move #MON where?"
    wait_menu_polling(emu)
    _menu_to(emu, j)
    menu_tap(emu, "a")
    wait_until(emu, lambda: emu.has_text("Choose"), max_frames=300)
    wait_menu_polling(emu)


# ---- bag -------------------------------------------------------------------
def bag_list_open(emu) -> bool:
    """The start-menu item list is the active menu: wListMenuID == ITEMLISTMENU and
    the active menu's wTopMenuItemX is the list column (5; the start menu uses $0b,
    the USE/TOSS submenu its own). RAM-only, so garbage item names drawn from
    corrupted bag data can't fool it."""
    return (emu.u8(N.W_LIST_MENU_ID) == N.ITEMLISTMENU
            and emu.u8(N.W_TOP_MENU_ITEM_X) == N.LIST_MENU_CURSOR_X)


def _require_bag(emu, what: str) -> None:
    if not bag_list_open(emu):
        raise ActionTimeout(f"{what}: bag list is not open; screen:\n{_screen(emu)}")


def open_bag(emu) -> None:
    """START -> ITEM -> bag list menu (wListMenuID == ITEMLISTMENU), polling input."""
    open_start_menu(emu)
    select_menu_item(emu, "ITEM")
    wait_until(emu, lambda: bag_list_open(emu), max_frames=300)
    _settle_list(emu, None, "open_bag")


def bag_cursor_slot(emu) -> int:
    return emu.u8(N.W_LIST_SCROLL_OFFSET) + emu.u8(N.W_CURRENT_MENU_ITEM)


def _bag_state(emu) -> str:
    return (f"slot {bag_cursor_slot(emu)} (scroll offset {emu.u8(N.W_LIST_SCROLL_OFFSET)}, "
            f"menu item {emu.u8(N.W_CURRENT_MENU_ITEM)})")


def _routine_span(emu, name: str) -> range:
    """Address range of a ROM routine: its label up to the next non-local label."""
    start = emu.symbols.addr(name)
    nxt = emu.symbols.in_range(start + 1, start + 0x1000)
    return range(start, nxt[0].addr if nxt else start + 1)


def _wait_poll_caller(emu, max_frames: int = 120) -> int:
    """Like wait_menu_polling, but returns the caller of that JoypadLowSensitivity
    call (the return address on the stack when it is entered)."""
    sym = emu.symbols[N.JOYPAD_LOW_SENSITIVITY]
    callers: list[int] = []

    def cb():
        sp = emu.regs()["SP"]
        lo, hi = emu.read_bytes(sp, 2)
        callers.append(lo | (hi << 8))
    emu.add_exec_hook(sym.bank, sym.addr, cb)
    try:
        wait_until(emu, lambda: bool(callers), max_frames=max_frames)
    except ActionTimeout as e:
        raise ActionTimeout(f"menu never polled the joypad: {e}") from None
    finally:
        emu.remove_exec_hook(sym.bank, sym.addr)
    return callers[-1]


def _settle_list(emu, log: list[str] | None, after: str, max_prompts: int = 32) -> None:
    """Wait for the next joypad poll; while it comes from a text prompt
    (WaitForTextScrollButtonPress), answer it with A and wait again. Returns with the
    bag list itself polling and no prompt pending.

    Why: PrintListMenuEntries draws each visible item name with PlaceString; a glitch
    item's "name" can contain a text-prompt control character, so redrawing the list
    stops in WaitForTextScrollButtonPress. It polls JoypadLowSensitivity too (so a
    poll alone looks like the list), but ignores up/down; A continues the redraw
    (notes step 6b: "if it won't scroll, press A and you can keep going down").
    The prompt is told apart by the poll's caller, not by counting entries."""
    prompt = _routine_span(emu, N.WAIT_FOR_TEXT_SCROLL_BUTTON_PRESS)
    for _ in range(max_prompts + 1):
        caller = _wait_poll_caller(emu)
        if caller not in prompt:
            return
        if log is not None:
            log.append(f"prompt: text prompt (WaitForTextScrollButtonPress) after {after} "
                       f"at {_bag_state(emu)}; A")
        emu.press("a", 2)
    raise ActionTimeout(f"more than {max_prompts} text prompts in a row after {after}; "
                        f"log={log}; screen:\n{_screen(emu)}")


def _list_tap(emu, button: str, log: list[str] | None = None) -> None:
    """menu_tap for the bag list: press when the list polls, then return once the list
    itself polls again, answering any text prompts in between (see _settle_list)."""
    wait_menu_polling(emu)
    emu.press(button, 2)
    _settle_list(emu, log, button)


def scroll_bag_to(emu, slot: int, max_presses: int = 4 * 256) -> list[str]:
    """Move the bag cursor to `slot` (wListScrollOffset + wCurrentMenuItem) with
    poll-gated presses. Returns a log of 'prompt'/'stuck' events (notes step 6b).

    Navigation is bounded by wListCount (= wNumBagItems when the list opened), not by
    an 0xFF item id: PrintListMenuEntries only *draws* CANCEL at the first 0xFF id
    (home/list_menu.asm). Scrolling redraws the list; text prompts embedded in glitch
    item names are answered with A (logged as 'prompt', see _settle_list).

    Stuck = a press made while the list was polling, and handled (the list polled
    again), left the slot unchanged. Workaround: A then B (poll-gated; A opens the
    USE/TOSS submenu, B closes it), verify the list is still open, retry once.
    Still unchanged -> ActionTimeout. Down from the last slot (CANCEL) raises too."""
    log: list[str] = []
    _require_bag(emu, "scroll_bag_to")
    for _ in range(max_presses):
        cur = bag_cursor_slot(emu)
        if cur == slot:
            return log
        d = "down" if cur < slot else "up"
        before = _bag_state(emu)
        _list_tap(emu, d, log)
        _require_bag(emu, f"scroll_bag_to after {d}")
        if bag_cursor_slot(emu) != cur:
            continue
        if d == "down" and cur >= emu.u8(N.W_LIST_COUNT):
            raise ActionTimeout(f"scroll_bag_to({slot}): cursor on CANCEL at {before} "
                                f"(wListCount={emu.u8(N.W_LIST_COUNT)}); log={log}; "
                                f"screen:\n{_screen(emu)}")
        entry = f"stuck: {d} handled at {before} -> {_bag_state(emu)}; A then B"
        try:
            _list_tap(emu, "a", log)
            _list_tap(emu, "b", log)
            _require_bag(emu, "after A,B")
            _list_tap(emu, d, log)
            _require_bag(emu, f"after retry {d}")
        except ActionTimeout as e:
            raise ActionTimeout(f"scroll_bag_to workaround failed ({entry}); log={log}: {e}") from None
        entry += f"; retry {d} -> {_bag_state(emu)}"
        log.append(entry)
        if bag_cursor_slot(emu) == cur:
            raise ActionTimeout(f"bag scroll stuck at slot {cur}; log={log}; screen:\n{_screen(emu)}")
    raise ActionTimeout(f"never reached slot {slot} ({_bag_state(emu)}); log={log}; "
                        f"screen:\n{_screen(emu)}")


def _slot_bytes(emu, i: int) -> tuple[int, int]:
    a, q = bag_slot_addr(emu.symbols, i)
    return emu.u8(a), emu.u8(q)


def swap_items(emu, i: int, j: int) -> None:
    """Bag list open. SELECT on slot i, SELECT on slot j (HandleItemListSwapping);
    verifies the two slots' (id, qty) bytes were exchanged. Note: the game merges
    two stacks of the same id instead of swapping them -- that raises here too."""
    if i == j:
        raise ValueError("swap_items needs two different slots")
    _require_bag(emu, "swap_items")
    bi, bj = _slot_bytes(emu, i), _slot_bytes(emu, j)
    scroll_bag_to(emu, i)
    menu_tap(emu, "select")
    if emu.u8(N.W_MENU_ITEM_TO_SWAP) != i + 1:
        raise ActionTimeout(f"swap_items: wMenuItemToSwap={emu.u8(N.W_MENU_ITEM_TO_SWAP)} after "
                            f"SELECT on slot {i}; screen:\n{_screen(emu)}")
    scroll_bag_to(emu, j)
    menu_tap(emu, "select")
    _require_bag(emu, "swap_items after second SELECT")
    ai, aj = _slot_bytes(emu, i), _slot_bytes(emu, j)
    if (ai, aj) != (bj, bi):
        raise ActionTimeout(f"swap_items({i},{j}): slots were {bi},{bj}, now {ai},{aj}; "
                            f"screen:\n{_screen(emu)}")


def _qty_chooser_open(emu) -> bool:
    return emu.tilemap()[10 * N.TILEMAP_W + 16] == N.QTY_TIMES_TILE


def toss(emu, slot: int, n: int, log: list[str] | None = None) -> list[str]:
    """Bag list open. Toss `n` of the item in `slot`: A -> TOSS -> quantity chooser
    (×NN, set via wItemQuantity) -> "Is it OK to toss X?" YES -> returns the screen
    showing "Threw away X.", then dismisses it and returns with the bag list polling
    (text prompts in the list redraw answered, see _settle_list). If `log` is given,
    the scroll log and every answered prompt are appended to it.
    Raises ActionTimeout with the screen on "too important to toss" or any other
    unexpected screen (TossItem_, engine/items/item_effects.asm)."""
    if n < 1:
        raise ValueError(f"toss quantity must be >= 1, got {n}")
    _require_bag(emu, "toss")
    scroll_log = scroll_bag_to(emu, slot)
    if log is not None:
        log.extend(scroll_log)
    menu_tap(emu, "a")
    select_menu_item(emu, "TOSS")

    def outcome():
        if emu.has_text("tant to toss"):
            return "important"
        if emu.has_text("Is it OK to toss"):
            return "confirm"
        if _qty_chooser_open(emu):
            return "qty"
        return None
    wait_until(emu, lambda: outcome() is not None, max_frames=300)
    if outcome() == "qty":
        wait_menu_polling(emu)
        for _ in range(256):
            q = emu.u8(N.W_ITEM_QUANTITY)
            if q == n:
                break
            menu_tap(emu, "up" if q < n else "down")
            if emu.u8(N.W_ITEM_QUANTITY) == q:
                raise ActionTimeout(f"toss quantity stuck at {q}; screen:\n{_screen(emu)}")
        else:
            raise ActionTimeout(f"could not set toss quantity {n} "
                                f"(max {emu.u8(N.W_MAX_ITEM_QUANTITY)}); screen:\n{_screen(emu)}")
        menu_tap(emu, "a")
        wait_until(emu, lambda: outcome() in ("important", "confirm"), max_frames=300)
    elif n != 1:
        raise ActionTimeout(f"toss: no quantity chooser for slot {slot} but n={n}; "
                            f"screen:\n{_screen(emu)}")
    if outcome() == "important":
        raise ActionTimeout(f"toss refused (too important); screen:\n{_screen(emu)}")
    # _IsItOKToTossItemText ends with `prompt`: the YES/NO box only appears after a
    # button press on the finished question (observed on the real game).
    wait_until(emu, lambda: emu.has_text("?") or emu.has_text("YES"), max_frames=300)
    wait_menu_polling(emu)
    if not emu.has_text("YES"):
        emu.press("a", 2)
    wait_until(emu, lambda: emu.has_text("YES") and emu.has_text("NO"), max_frames=300)
    select_menu_item(emu, "YES")
    wait_until(emu, lambda: emu.has_text("Threw away"), max_frames=300)
    wait_menu_polling(emu)  # the prompt's button wait polls once the text is complete
    screen = emu.screen_text()
    hold_until(emu, "a", lambda: not emu.has_text("Threw away"), max_frames=120)
    wait_until(emu, lambda: bag_list_open(emu), max_frames=300)
    _settle_list(emu, log, "toss")
    return screen


def read_bag(emu) -> list[tuple[int, int]]:
    """(id, qty) per slot for wNumBagItems slots (max 255), stopping at an 0xFF id."""
    count = emu.u8(N.W_NUM_BAG_ITEMS)
    out = []
    for i in range(min(count, N.BAG_MAX_SLOTS)):
        item, qty = _slot_bytes(emu, i)
        if item == 0xFF:
            break
        out.append((item, qty))
    return out
