"""Structure maps: bag slots, party slots, SRAM sections, named diffs."""
from __future__ import annotations

from mem import names as N
from mem.symbols import Symbols, SRAM_LO, SRAM_HI


def effective_slot(i: int) -> int:
    """The slot the game touches for list index i (0..254): i mod 128.

    Every bag path that turns a list index into an address doubles it in 8 bits and
    then adds that byte to wBagItems with a 16-bit add (pokeyellow):
      * select (wCurItem / wMaxItemQuantity / wWhichPokemon): DisplayListMenuIDLoop
        `sla c` then `ld b, 0; add hl, bc`, home/list_menu.asm:100-141
      * toss: TossItem_ -> RemoveItemFromInventory_ `add a; add l; jr nc; inc h`,
        engine/items/item_effects.asm:2860-2861, engine/items/inventory.asm:104-116
      * swap: HandleItemListSwapping `add a` (both slots), engine/menus/swap_items.asm:
        11-18, 59-73
    Verified in E2: tossing slots 136/140/169/217/226 changed slots 8/12/41/89/98."""
    if not 0 <= i < N.BAG_MAX_SLOTS:
        raise IndexError(i)
    return ((N.BAG_SLOT_SIZE * i) & 0xFF) // N.BAG_SLOT_SIZE


def bag_slot_addr(syms: Symbols, i: int) -> tuple[int, int]:
    """(id_addr, qty_addr) the game reads/writes when list index i is selected,
    tossed or swapped: wBagItems + (2*i mod 256) (see effective_slot). Note the list
    *display* differs inside a window; see bag_display_addr."""
    base = syms.addr(N.W_BAG_ITEMS) + N.BAG_SLOT_SIZE * effective_slot(i)
    return base, base + 1


def bag_display_addr(syms: Symbols, scroll_offset: int, row: int) -> tuple[int, int]:
    """(id_addr, qty_addr) that PrintListMenuEntries draws in visible row `row` (0..3)
    for wListScrollOffset `scroll_offset`: only the window start is doubled in 8 bits
    (home/list_menu.asm:345-360); later rows step with 16-bit `inc de` (:464, :494).
    So a window that starts below 128 and crosses it shows wBagItems + 2*(offset+row)
    (not wrapped) while selecting that row touches bag_slot_addr(offset+row) (wrapped)."""
    if not 0 <= scroll_offset < N.BAG_MAX_SLOTS or not 0 <= row < 4:
        raise IndexError((scroll_offset, row))
    base = (syms.addr(N.W_BAG_ITEMS) + ((N.BAG_SLOT_SIZE * scroll_offset) & 0xFF)
            + N.BAG_SLOT_SIZE * row)
    return base, base + 1


def bag_slot_table(syms: Symbols) -> list[dict]:
    out = []
    for i in range(N.BAG_MAX_SLOTS):
        a, q = bag_slot_addr(syms, i)
        out.append({"slot": i, "effective_slot": effective_slot(i), "id_addr": a,
                    "qty_addr": q, "id_name": syms.describe(a), "qty_name": syms.describe(q)})
    return out


def party_slot_ranges(syms: Symbols, i: int) -> dict[str, range]:
    out: dict[str, range] = {}
    if N.W_PARTY_SPECIES in syms:
        a = syms.addr(N.W_PARTY_SPECIES) + i
        out["species"] = range(a, a + 1)
    if N.W_PARTY_MONS in syms:
        a = syms.addr(N.W_PARTY_MONS) + N.PARTYMON_STRUCT_LENGTH * i
        out["struct"] = range(a, a + N.PARTYMON_STRUCT_LENGTH)
    if N.W_PARTY_MON_OT in syms:
        a = syms.addr(N.W_PARTY_MON_OT) + N.NAME_LENGTH * i
        out["ot"] = range(a, a + N.NAME_LENGTH)
    if N.W_PARTY_MON_NICKS in syms:
        a = syms.addr(N.W_PARTY_MON_NICKS) + N.NAME_LENGTH * i
        out["nick"] = range(a, a + N.NAME_LENGTH)
    return out


def sram_sections(syms: Symbols) -> list[dict]:
    # group same-(bank, addr) labels; file order is kept within each group
    groups: dict[tuple[int, int], list[str]] = {}
    for s in syms.in_range(SRAM_LO, SRAM_HI + 1):
        if s.name.startswith("s"):
            groups.setdefault((s.bank, s.addr), []).append(s.name)
    keys = sorted(groups)
    out = []
    for k, (bank, start) in enumerate(keys):
        nxt = keys[k + 1] if k + 1 < len(keys) else None
        end = nxt[1] if nxt is not None and nxt[0] == bank else SRAM_HI + 1
        names_here = groups[(bank, start)]
        out.append({"bank": bank, "start": start, "end": end,
                    "name": names_here[0], "aliases": names_here[1:]})
    return out


def named_diff(syms: Symbols, base: int, before: bytes, after: bytes,
               bank: int | None = None) -> list[dict]:
    if len(before) != len(after):
        raise ValueError(f"length mismatch: before={len(before)} after={len(after)}")
    out = []
    for k, (x, y) in enumerate(zip(before, after)):
        if x != y:
            a = base + k
            out.append({"addr": f"${a:04X}", "name": syms.describe(a, bank),
                        "before": f"0x{x:02X}", "after": f"0x{y:02X}"})
    return out


def popcount(data: bytes) -> int:
    return sum(bin(b).count("1") for b in data)


# ---- party SWITCH model (E5) ----------------------------------------------------------
WRAM_LO, WRAM_END = 0xC000, 0xE000
ECHO_LO, ECHO_END = 0xE000, 0xFE00
W_SWITCH_TEMP = "wSwitchPartyMonTempBuffer"


class UnmodeledAddress(ValueError):
    """An address outside WRAM/echo RAM (OAM, I/O, HRAM, ...): not in the 8 KiB model."""


def wram_index(addr: int) -> int:
    """Index into an 8 KiB WRAM image ($C000-$DFFF). Echo RAM $E000-$FDFF mirrors
    $C000-$DDFF (DMG/CGB hardware). Anything else raises UnmodeledAddress."""
    if WRAM_LO <= addr < WRAM_END:
        return addr - WRAM_LO
    if ECHO_LO <= addr < ECHO_END:
        return addr - ECHO_LO
    raise UnmodeledAddress(f"${addr:04X}")


def _switch_steps(syms: Symbols, first: int, second: int):
    """The copies SwitchPartyMon_InitVarOrSwapData makes, in source order
    (pokeyellow engine/menus/start_sub_menus.asm:735-856):
      species: one byte each, exchanged through hSwapTemp (:770-791; 16-bit adds)
      then for struct (:792-810), OT (:811-827), nick (:828-844), each a CopyData
      (home/copy.asm:13-34, forward byte copy) with wSwitchPartyMonTempBuffer:
        temp <- [second]; [second] <- [first]; [first] <- temp
    `first` = the slot picked first (wMenuItemToSwap - 1), `second` = the cursor slot
    when A is pressed again (wCurrentMenuItem). Address math is 16-bit throughout
    (AddNTimes / SkipFixedLengthTextEntries, home/array.asm:3-21), no 8-bit wrap.
    Yields ("swap", a, b) or ("copy", src, dst, n)."""
    p, q = party_slot_ranges(syms, first), party_slot_ranges(syms, second)
    yield ("swap", p["species"].start, q["species"].start)
    temp = syms.addr(W_SWITCH_TEMP)
    for field in ("struct", "ot", "nick"):
        a, b = p[field], q[field]
        n = len(a)
        yield ("copy", b.start, temp, n)
        yield ("copy", a.start, b.start, n)
        yield ("copy", temp, a.start, n)


def simulate_switch(syms: Symbols, wram: bytes, first: int, second: int) -> bytes:
    """Party SWITCH(first, second) applied to an 8 KiB WRAM image; returns the new image.
    Same slot twice = no data change (the game only resets wMenuItemToSwap, :754-760).
    Raises UnmodeledAddress if any touched byte is outside WRAM/echo RAM.

    Limitation: the game re-reads wCurrentMenuItem / wMenuItemToSwap (and the menu vars
    around them, $CC26-$CC35) for the OT and nick steps; this model fixes first/second once.
    A struct copy that overwrites those vars -- slot 155's struct $EC0E-$EC39 echoes
    $CC0E-$CC39 -- makes the prediction unreliable."""
    if len(wram) != WRAM_END - WRAM_LO:
        raise ValueError(f"WRAM image must be 0x2000 bytes, got {len(wram):#x}")
    m = bytearray(wram)
    if first == second:
        return bytes(m)
    for step in _switch_steps(syms, first, second):
        if step[0] == "swap":
            i, j = wram_index(step[1]), wram_index(step[2])
            m[i], m[j] = m[j], m[i]
        else:
            _, src, dst, n = step
            for k in range(n):
                m[wram_index(dst + k)] = m[wram_index(src + k)]
    return bytes(m)


def switch_touched(syms: Symbols, first: int, second: int) -> set[int]:
    """Every address SWITCH(first, second) reads or writes (CPU addresses, before echo
    folding)."""
    out: set[int] = set()
    if first == second:
        return out
    for step in _switch_steps(syms, first, second):
        if step[0] == "swap":
            out.update(step[1:])
        else:
            _, src, dst, n = step
            out.update(range(src, src + n))
            out.update(range(dst, dst + n))
    return out


def party_cursor_addr(syms: Symbols, item: int, top_y: int = 1, top_x: int = 0) -> int:
    """Where PlaceMenuCursor puts the party menu's ▶ for menu item `item`: wTileMap +
    20*wTopMenuItemY + wTopMenuItemX + 40*item (2 rows per item; home/window.asm:121-190).
    For item >= 9 this is past the 360-byte wTileMap. 16-bit, no bounds check."""
    return syms.addr(N.W_TILEMAP) + N.TILEMAP_W * top_y + top_x + 2 * N.TILEMAP_W * item
