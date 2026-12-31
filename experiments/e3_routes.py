"""E3: trace routes (6a)/(6b) step by step with named diffs. Data only.

Usage:
  python experiments/e3_routes.py overlap   # results/e3_party_overlap.json
  python experiments/e3_routes.py 6a        # results/e3_6a_*.json/png, states/before_door_6a.state
  python experiments/e3_routes.py 6b        # results/e3_6b_scan.json, e3_6b_bag_candidates.json,
                                            # e3_6b_steps.json, e3_6b_list_NNN.png (identification)
  python experiments/e3_routes.py 6b_main   # swap SLOT_6B_THING <-> 35, toss 68, door;
                                            # states/before_door_6b.state
  python experiments/e3_routes.py 6b_alt    # swap SLOT_6B_THING <-> 73, toss 68, door

Everything starts from the committed states/state_5c.state. Notes are 1-based, code
0-based: (6a) "#10 <-> #9" = swap_party(9, 8); (6b) "#2 <-> #11" = (1, 10),
"#10 <-> #8" = (9, 7).

Items are identified the way the notes describe them: as SEEN ON SCREEN. The bag list
window is decoded from the tilemap (names at (6, 4+2k), quantity "×NN" at (14, 5+2k),
PrintListMenuEntries, home/list_menu.asm), and each visible row is also resolved with
mem.layouts: `display_*` = the bytes PrintListMenuEntries drew (bag_display_addr),
`effective_*` = the bytes select/toss/swap touch for that list index (bag_slot_addr).
actions.game.read_bag is not used: it stops at the first 0xFF id (slot 0 here).

Names: `name` = Symbols.describe, `var` = experiments.e2_memmap.VarNames (E2's rule).
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from actions.core import ActionTimeout, CallProbe, wait_overworld
from emu.pyboy_backend import open_emu, symbols
from experiments.e2_memmap import VarNames, item_name, runs_by_var
from mem import names as N
from mem.layouts import (bag_display_addr, bag_slot_addr, effective_slot, named_diff,
                         party_slot_ranges, popcount)
from mem.text import decode

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
WRAM = (0xC000, 0xE000)
# data/maps/objects/RedsHouse1F.asm:8-9: warp_event 2, 7, LAST_MAP, 1 / warp_event 3, 7, LAST_MAP, 1
DOOR_X, DOOR_Y = 3, 7
MASTER_BALL, GREAT_BALL = 0x01, 0x03
TOSS_6A = 138  # notes (6a): toss "┐8" (should be 138)
TOSS_6B = 68   # notes (6b): toss 68 of the "?6'" thing
DIGIT_TILES = range(0xF6, 0x100)  # '0'..'9' (constants/charmap.asm)
QTY_CHOOSER_LOOP = "DisplayChooseQuantityMenu.waitForKeyPressLoop"
SET_PAL_OVERWORLD = "SetPal_Overworld"
GO_BACK_OUTSIDE = "WarpFound2.goBackOutside"
WARP_FOUND2 = "WarpFound2"

# The "?6'" item of (6b): chosen by the user from results/e3_6b_list_*.png (candidates in
# results/e3_6b_bag_candidates.json): list index 30, TM22, screen qty "×<08>6", qty 186,
# qty byte $D35A wMapMusicSoundID.
SLOT_6B_THING = 30
# Swap targets (user decision). No MASTER BALL ×0 sits directly below a GREAT BALL on
# screen, so both readings are run from the same post-party-swap state:
#   main: 35 = the only MASTER BALL ×0 (qty byte $D364 wLastMap)
#   alt:  73 = ULTRA BALL ×0 directly below the GREAT BALL at 72 (literal reading)
SLOT_6B_TARGETS = {"main": 35, "alt": 73}
SAVE_6B_STATE = {"main": True, "alt": False}  # E4 uses before_door_6b.state (main only)
ROUTE_STATE = {"6a": "before_door_6a", "6b_main": "before_door_6b"}  # routes that save one

# `game_diff` = named WRAM diff minus these ranges (inclusive). Everything here is
# display, sound, menu/text work RAM, palette buffers/stack or a frame counter; none of it
# is item, party, dex, map or warp data (wPlayerName at the end of the menu/text range is
# saved data, see below). Category keys are kept as-is: they are the `excluded_summary`
# keys in the committed results/e3_*.json. Bytes in these ranges are only summarised per category/var
# (`excluded_summary`), not listed per byte. Addresses from sym/pokeyellow.sym.
GAME_DIFF_EXCLUDE = (
    # (category, first, last, what / why)
    ("audio", 0xC000, 0xC0FF, "wSoundID..wAudioROMBank: sound engine state"),
    ("sprite state", 0xC100, 0xC2FF,
     "wSpriteStateData1/2 (wSpriteDataStart..End): object pixel positions, facing, animation "
     "counters, rewritten by the sprite engine every frame (saved as sSpriteData, but not "
     "item/party/dex/map/warp data)"),
    ("OAM", 0xC300, 0xC39F, "wShadowOAM: hardware sprite buffer"),
    ("tilemap", 0xC3A0, 0xC507, "wTileMap: the screen"),
    ("union scratch", 0xC508, 0xCBFB,
     "union: wAnimatedObject*/wShadowOAMBackup*/surfing minigame/printer/wLYOverrides/"
     "wOverworldMap (block buffer rebuilt from ROM on map load)"),
    ("menu/text/battle work RAM", 0xCBFC, 0xD161,
     "wRedrawRowOrColumnSrcTiles..just below wPartyDataStart ($D162): menu cursor/list vars "
     "(wTopMenuItem*, wCurrentMenuItem, wListScrollOffset, wListCount), wPredef*, wCurItem, "
     "wItemQuantity, wMaxItemQuantity, wWhichPokemon, wMenuExitMethod, wIgnoreInputCounter, "
     "wStepCounter, wPalPacket/wPartyMenuBlkPacket, battle/evolution/HP-bar unions; not saved, "
     "EXCEPT the last 11 bytes wPlayerName $D157-$D161 (saved as sPlayerName; it never changes "
     "in any E3 artifact, so excluding it affects no result)"),
    ("play time", 0xDA40, 0xDA44,
     "wPlayTimeHours..wPlayTimeFrames: SAVED data, excluded only because it counts frames and "
     "changes during every step"),
    ("CGB palette state", 0xDEE1, 0xDFFF,
     "$DEE1-$DF14 wCGBBasePalPointers, wCGBPal, wLastOBP1, wBGPPalsBuffer: CGB palette buffers; "
     "$DF15-$DFFF is the stack (SECTION \"Stack\", wStack at $DFFF, grows downward)"),
)


def excluded_category(addr: int) -> str | None:
    for cat, lo, hi, _ in GAME_DIFF_EXCLUDE:
        if lo <= addr <= hi:
            return cat
    return None


# ---- bag list window decoding ------------------------------------------------------
def _tiles(emu, row: int, c0: int, c1: int) -> bytes:
    tm = emu.tilemap()
    return bytes(tm[row * N.TILEMAP_W + c0:row * N.TILEMAP_W + c1])


def _text(tiles: bytes) -> str:
    return decode(tiles, stop_at_terminator=False).rstrip()


def window_rows(emu, vn: VarNames) -> list[dict]:
    """The 4 visible rows of the bag list: decoded screen text + both address models."""
    syms = emu.symbols
    off = emu.u8(N.W_LIST_SCROLL_OFFSET)
    out = []
    for k in range(4):
        s = off + k
        if s >= N.BAG_MAX_SLOTS:
            break
        name_t = _tiles(emu, 4 + 2 * k, 6, 19)
        qty_t = _tiles(emu, 5 + 2 * k, 14, 18)
        da, dq = bag_display_addr(syms, off, k)
        ea, eq = bag_slot_addr(syms, s)
        out.append({
            "row": k, "display_slot": s, "name_text": _text(name_t), "qty_text": _text(qty_t),
            "name_tiles": name_t.hex(" "), "qty_tiles": qty_t.hex(" "),
            "display_id_addr": f"${da:04X}", "display_id": f"0x{emu.u8(da):02X}",
            "display_qty_addr": f"${dq:04X}", "display_qty": emu.u8(dq),
            "display_item": item_name(emu.u8(da)),
            "effective_slot": effective_slot(s),
            "effective_id_addr": f"${ea:04X}", "effective_id_var": vn(ea),
            "effective_id_name": syms.describe(ea), "effective_id": f"0x{emu.u8(ea):02X}",
            "effective_qty_addr": f"${eq:04X}", "effective_qty_var": vn(eq),
            "effective_qty_name": syms.describe(eq), "effective_qty": emu.u8(eq),
            "display_equals_effective": da == ea,
        })
    return out


def odd_qty(row: dict) -> bool:
    """Quantity text with a non-digit glyph in the two digit cells (qty >= 100 prints a
    tens 'digit' past '9', i.e. some other tile)."""
    t = bytes.fromhex(row["qty_tiles"])
    return t[0] == 0xF1 and any(b not in DIGIT_TILES and b != 0x7F for b in t[1:3])


def scan_list(emu, vn: VarNames, stop=None, last: int = N.BAG_MAX_SLOTS - 1,
              shot=None) -> dict:
    """Move the cursor down one list index at a time from the top, recording every
    distinct window. `stop(window, cursor_slot)` ends the scan early; `shot(row)` names
    a screenshot to take while the cursor is on that row."""
    log: list[str] = []
    windows, seen_offsets, cursor_rows = [], set(), []
    log += G.scroll_bag_to(emu, 0)
    for s in range(0, last + 1):
        log += G.scroll_bag_to(emu, s)
        off = emu.u8(N.W_LIST_SCROLL_OFFSET)
        rows = window_rows(emu, vn)
        if off not in seen_offsets:
            seen_offsets.add(off)
            windows.append({"scroll_offset": off, "rows": rows})
        cur = next(r for r in rows if r["display_slot"] == s)
        if shot is not None:
            p = shot(cur)
            if p:
                emu.screenshot(OUT / p)
                cur["screenshot"] = f"results/{p}"
        cursor_rows.append(cur)
        if stop is not None and stop(rows, s):
            break
    return {"windows": windows, "cursor_rows": cursor_rows, "prompt_log": log,
            "cursor_slot": G.bag_cursor_slot(emu)}


_SLIM_KEYS = ("display_slot", "name_text", "qty_text", "display_equals_effective")


def slim_scan(scan: dict) -> dict:
    """Scan JSON for results/: full records for the cursor rows (one per list index, as
    decoded while the cursor was on it); windows reduced to the decoded text per row."""
    return {"cursor_rows": scan["cursor_rows"], "prompt_log": scan["prompt_log"],
            "cursor_slot": scan["cursor_slot"],
            "windows": [{"scroll_offset": w["scroll_offset"],
                         "rows": [{k: r[k] for k in _SLIM_KEYS} for r in w["rows"]]}
                        for w in scan["windows"]]}


# ---- step recording --------------------------------------------------------------------
def key_vars(emu) -> dict:
    return {
        "wPartyCount": f"0x{emu.u8(N.W_PARTY_COUNT):02X}",
        "wNumBagItems": f"0x{emu.u8(N.W_NUM_BAG_ITEMS):02X}",
        "dex_seen": popcount(emu.read(N.W_POKEDEX_SEEN, N.DEX_FLAG_BYTES)),
        "dex_owned": popcount(emu.read(N.W_POKEDEX_OWNED, N.DEX_FLAG_BYTES)),
        "wCurMap": f"0x{emu.u8(N.W_CUR_MAP):02X}", "wLastMap": f"0x{emu.u8(N.W_LAST_MAP):02X}",
        "wCurMapTileset": f"0x{emu.u8(N.W_CUR_MAP_TILESET):02X}",
        "wXCoord": emu.u8(N.W_X_COORD), "wYCoord": emu.u8(N.W_Y_COORD),
        "wNumberOfWarps": emu.u8("wNumberOfWarps"),
        "wWarpEntries[0:12]": emu.read("wWarpEntries", 12).hex(" "),
        "wDestinationWarpID": f"0x{emu.u8('wDestinationWarpID'):02X}",
        # SetPal_Overworld writes the overworld palette id to wPalPacket+1
        "wPalPacket+1": f"0x{emu.u8(emu.symbols.addr('wPalPacket') + 1):02X}",
        "wDefaultPaletteCommand": f"0x{emu.u8('wDefaultPaletteCommand'):02X}",
        "wOnSGB": emu.u8("wOnSGB"),
    }


def colours(path: Path, n: int = 4) -> list:
    """The n most common RGB colours of a screenshot, [hex, pixel count]."""
    from PIL import Image
    counts = Image.open(path).convert("RGB").getcolors(maxcolors=1 << 16)
    top = sorted(counts, key=lambda cc: (-cc[0], cc[1]))[:n]
    return [[f"#{r:02X}{g:02X}{b:02X}", c] for c, (r, g, b) in top]


def split_diff(diff: list[dict], vn: VarNames) -> tuple[list[dict], dict]:
    """(game_diff, excluded_summary): per-byte entries outside GAME_DIFF_EXCLUDE, and for
    the excluded bytes only counts per category and per named var."""
    game, summary = [], {}
    for d in diff:
        a = int(d["addr"][1:], 16)
        cat = excluded_category(a)
        if cat is None:
            game.append(d | {"var": vn(a)})
            continue
        c = summary.setdefault(cat, {"bytes": 0, "vars": {}})
        c["bytes"] += 1
        b = vn.base(a)
        c["vars"][b] = c["vars"].get(b, 0) + 1
    return game, summary


class Recorder:
    def __init__(self, emu, route: str, vn: VarNames, first_n: int = 1):
        self.emu, self.route, self.vn = emu, route, vn
        self.log: list[dict] = []
        self.n = first_n - 1

    def wram(self) -> bytes:
        return self.emu.read_bytes(WRAM[0], WRAM[1] - WRAM[0])

    def do(self, desc: str, fn, shot: bool = True):
        emu = self.emu
        before = self.wram()
        with CallProbe(emu, SET_PAL_OVERWORLD) as pal:
            extra = fn()
        after = self.wram()
        diff = named_diff(emu.symbols, WRAM[0], before, after)
        game, excluded = split_diff(diff, self.vn)
        self.n += 1
        entry = {"n": self.n, "step": desc, "changed_bytes": len(diff),
                 "wram_sha1": hashlib.sha1(after).hexdigest(),
                 "game_diff_vars": runs_by_var(game, self.vn), "key": key_vars(emu),
                 "SetPal_Overworld_calls": pal.hits, "screen": emu.screen_text()}
        if isinstance(extra, dict):
            entry["extra"] = extra
        entry["game_diff"] = game
        entry["excluded_summary"] = excluded
        if shot:
            p = f"e3_{self.route}_{entry['n']:02d}.png"
            emu.screenshot(OUT / p)
            entry["screenshot"] = f"results/{p}"
            entry["screenshot_top_colours"] = colours(OUT / p)
        self.log.append(entry)
        return extra

    def replay(self, desc: str, fn):
        """Run a step that is already recorded elsewhere (shared prefix): numbered, but no
        record and no screenshot."""
        self.n += 1
        return fn()


# ---- shared actions -----------------------------------------------------------------
def toss_traced(emu, slot: int, n: int) -> dict:
    """G.toss plus what the quantity chooser showed at n (exec hook on its poll loop)."""
    syms = emu.symbols
    sym = syms[QTY_CHOOSER_LOOP]
    chooser: dict = {}

    def cb():
        if emu.u8(N.W_ITEM_QUANTITY) == n and "tiles" not in chooser:
            t = _tiles(emu, 10, 15, 19)
            chooser.update({"wItemQuantity": n, "wMaxItemQuantity": emu.u8(N.W_MAX_ITEM_QUANTITY),
                            "tiles_15_10": t.hex(" "), "text": _text(t)})
    ea, eq = bag_slot_addr(syms, slot)
    rec = {"list_index": slot, "effective_slot": effective_slot(slot),
           "id_addr": f"${ea:04X}", "qty_addr": f"${eq:04X}",
           "id_before": f"0x{emu.u8(ea):02X}", "qty_before": emu.u8(eq), "toss": n}
    if rec["qty_before"] < n:
        rec["note"] = (f"qty byte {rec['qty_before']} < {n}: tossed as the notes say, "
                       f"no adjustment; expected result ({rec['qty_before']} - {n}) mod 256 = "
                       f"{(rec['qty_before'] - n) % 256}")
    plog: list[str] = []
    emu.add_exec_hook(sym.bank, sym.addr, cb)
    try:
        rec["threw_away_screen"] = G.toss(emu, slot, n, log=plog)
    except ActionTimeout as ex:
        rec["error"] = str(ex)[:1500]
    finally:
        emu.remove_exec_hook(sym.bank, sym.addr)
    rec["chooser_at_n"] = chooser or None
    rec["prompt_log"] = plog
    rec["id_after"] = f"0x{emu.u8(ea):02X}"
    rec["qty_after"] = emu.u8(eq)
    return rec


def exit_door(emu, route: str, prefix: str = "e3") -> dict:
    """From the door mat: hold DOWN until wCurMap changes (the mat warp needs the player
    to face the map edge: ExtraWarpCheck, home/overworld.asm), then let the game run.
    A hook on WarpFound2 / WarpFound2.goBackOutside records the path taken. The screenshot
    is results/{prefix}_{route}_after_door.png."""
    syms = emu.symbols
    hits: dict[str, dict] = {}

    def hook(name):
        # at WarpFound2.goBackOutside, WarpFound2 has already stored wWarpedFromWhichWarp
        # (= wNumberOfWarps - c, the 0-based index of the warp stepped on) and
        # wWarpedFromWhichMap (home/overworld.asm:455-460)
        def cb():
            hits.setdefault(name, {"wLastMap": f"0x{emu.u8(N.W_LAST_MAP):02X}",
                                   "hWarpDestinationMap": f"0x{emu.u8('hWarpDestinationMap'):02X}",
                                   "wDestinationWarpID": f"0x{emu.u8('wDestinationWarpID'):02X}",
                                   "wWarpedFromWhichWarp": emu.u8("wWarpedFromWhichWarp"),
                                   "wWarpedFromWhichMap": f"0x{emu.u8('wWarpedFromWhichMap'):02X}",
                                   "wXCoord": emu.u8(N.W_X_COORD), "wYCoord": emu.u8(N.W_Y_COORD),
                                   "wCurMap": f"0x{emu.u8(N.W_CUR_MAP):02X}",
                                   "frame": emu.frame})
        return cb
    start_map = emu.u8(N.W_CUR_MAP)
    f0 = emu.frame
    try:
        for name in (WARP_FOUND2, GO_BACK_OUTSIDE):
            s = syms[name]
            emu.add_exec_hook(s.bank, s.addr, hook(name))
        emu.hold("down")
        try:
            for _ in range(240):
                if emu.u8(N.W_CUR_MAP) != start_map:
                    break
                emu.step(1)
        finally:
            emu.release_all()
        changed_after = emu.frame - f0
        emu.step(300)
    finally:
        for name in (WARP_FOUND2, GO_BACK_OUTSIDE):
            s = syms[name]
            try:
                emu.remove_exec_hook(s.bank, s.addr)
            except Exception:
                pass  # never registered (add failed)
    p = f"{prefix}_{route}_after_door.png"
    emu.screenshot(OUT / p)
    cur = emu.u8(N.W_CUR_MAP)
    return {"map_changed_after_frames": changed_after if cur != start_map else None,
            "hooks": hits, "final_wCurMap": f"0x{cur:02X}",
            "is_hall_of_fame": cur == N.MAP_HALL_OF_FAME, "key": key_vars(emu),
            "screen": emu.screen_text(), "screenshot": f"results/{p}",
            "screenshot_top_colours": colours(OUT / p)}


def close_and_save(rec: Recorder, emu, route: str, save: bool = True) -> dict:
    def fn():
        G.close_menus(emu)
        wait_overworld(emu)
        if not save:
            return {"saved": None}
        path = STATES / f"before_door_{route}.state"
        emu.save_state(path)
        return {"saved": f"states/{path.name}"}
    return rec.do("close_menus; wait_overworld" + ("; save before_door state" if save else ""), fn)


def finish_door(rec: Recorder, emu, route: str) -> None:
    rec.do(f"walk_to({DOOR_X},{DOOR_Y}, order='yx')",
           lambda: G.walk_to(emu, DOOR_X, DOOR_Y, order="yx"))
    rec.do("exit door: hold DOWN until wCurMap changes, then 300 frames",
           lambda: exit_door(emu, route), shot=False)


def write(name: str, obj) -> None:
    (OUT / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


# ---- route 6a -------------------------------------------------------------------------
def run_6a(vn: VarNames) -> dict:
    emu = open_emu("state_5c")
    try:
        return _run_6a(emu, vn)
    finally:
        emu.close()


def _run_6a(emu, vn: VarNames) -> dict:
    rec = Recorder(emu, "6a", vn)
    rec.do("open_party", lambda: G.open_party(emu))
    rec.do("swap_party(9,8)  [notes: #10 <-> #9]", lambda: G.swap_party(emu, 9, 8))
    rec.do("close_menus", lambda: G.close_menus(emu))
    rec.do("open_bag", lambda: G.open_bag(emu))

    found: list[int] = []

    def stop(rows, s):
        r = next(x for x in rows if x["display_slot"] == s)
        if r["name_text"] == "MASTER BALL" and s not in found:
            found.append(s)
        return len(found) >= 2

    def shot(r):
        if r["name_text"] == "MASTER BALL":
            return f"e3_6a_masterball_{r['display_slot']:03d}.png"
        return None

    scan: dict = {}

    def find():
        scan.update(scan_list(emu, vn, stop=stop, shot=shot))
        mbs = [r | {"nth_on_screen": found.index(r["display_slot"]) + 1}
               for r in scan["cursor_rows"] if r["display_slot"] in found]
        return {"masterballs_on_screen": mbs,
                "second_masterball_display_slot": found[1] if len(found) > 1 else None,
                "prompt_log": scan["prompt_log"], "windows_seen": len(scan["windows"])}
    ident = rec.do("scroll down to the 2nd MASTER BALL on screen", find)
    write("e3_6a_scan.json", slim_scan(scan))
    slot = ident["second_masterball_display_slot"]
    if slot is None:
        write("e3_6a_steps.json", rec.log + [{"error": "second MASTER BALL not found on screen"}])
        raise SystemExit("6a: second MASTER BALL not found on screen")
    rec.do(f"toss {TOSS_6A} at list index {slot} (2nd MASTER BALL)",
           lambda: toss_traced(emu, slot, TOSS_6A))
    close_and_save(rec, emu, "6a")
    finish_door(rec, emu, "6a")
    last = rec.log[-1]["extra"]
    rec.log.append({"final_wCurMap": last["final_wCurMap"],
                    "is_hall_of_fame": last["is_hall_of_fame"]})
    write("e3_6a_steps.json", rec.log)
    return {"final": rec.log[-1]}


# ---- route 6b -------------------------------------------------------------------------
PREFIX_6B = (
    ("open_party", lambda emu: G.open_party(emu)),
    ("swap_party(1,10)  [notes: #2 <-> #11]", lambda emu: G.swap_party(emu, 1, 10)),
    ("swap_party(9,7)  [notes: #10 <-> #8]", lambda emu: G.swap_party(emu, 9, 7)),
    ("close_menus", lambda emu: G.close_menus(emu)),
    ("open_bag", lambda emu: G.open_bag(emu)),
)


def run_6b(vn: VarNames) -> dict:
    emu = open_emu("state_5c")
    try:
        return _run_6b(emu, vn)
    finally:
        emu.close()


def _run_6b(emu, vn: VarNames) -> dict:
    rec = Recorder(emu, "6b", vn)
    for desc, f in PREFIX_6B:
        rec.do(desc, lambda f=f: f(emu))

    def shot(r):
        if odd_qty(r) or r["name_text"] in ("MASTER BALL", "GREAT BALL"):
            return f"e3_6b_list_{r['display_slot']:03d}.png"
        return None
    scan: dict = {}

    def full_scan():
        scan.update(scan_list(emu, vn, shot=shot))
        return {"windows_seen": len(scan["windows"]), "prompt_log": scan["prompt_log"],
                "cursor_slot_after": scan["cursor_slot"]}
    rec.do("scan the whole list (cursor 0 -> 254), decode every window", full_scan)
    write("e3_6b_scan.json", slim_scan(scan))

    # each list index as decoded while the cursor was on it (= its screenshot)
    by_slot = {r["display_slot"]: r for r in scan["cursor_rows"]}
    # GREAT BALL directly above a MASTER BALL whose quantity shows "× 0" (same window)
    gb_mb0 = []
    for w in scan["windows"]:
        rows = w["rows"]
        for a, b in zip(rows, rows[1:]):
            if (a["name_text"] == "GREAT BALL" and b["name_text"] == "MASTER BALL"
                    and b["qty_text"].replace(" ", "") == "×0"):
                gb_mb0.append({"scroll_offset": w["scroll_offset"], "great_ball": a,
                               "master_ball_x0": b})
    mb0 = sorted({r["display_slot"] for r in by_slot.values()
                  if r["name_text"] == "MASTER BALL" and r["qty_text"].replace(" ", "") == "×0"})
    gb = sorted({r["display_slot"] for r in by_slot.values() if r["name_text"] == "GREAT BALL"})
    cands = [by_slot[s] for s in sorted(by_slot) if odd_qty(by_slot[s])]
    write("e3_6b_bag_candidates.json", {
        "procedure": "state_5c -> open_party -> swap_party(1,10) -> swap_party(9,7) -> "
                     "close_menus -> open_bag -> cursor down 0..254 (scan_list)",
        "candidate_rule": "rows whose quantity text has a non-digit glyph in the digit cells "
                          "(qty >= 100); the notes' '?6'' is 'a strange symbol'",
        "candidates": cands,
        "great_ball_display_slots": gb,
        "masterball_x0_display_slots": mb0,
        "great_ball_directly_above_masterball_x0": gb_mb0,
        "SLOT_6B_THING": SLOT_6B_THING,
    })
    rec.log.append({"identified": {
        "SLOT_6B_THING": SLOT_6B_THING, "targets": SLOT_6B_TARGETS,
        "row": by_slot.get(SLOT_6B_THING),
        "note": "SLOT_6B_THING chosen by the user from results/e3_6b_list_*.png"}})
    write("e3_6b_steps.json", rec.log)
    return {"candidates": len(cands), "gb_mb0": gb_mb0, "SLOT_6B_THING": SLOT_6B_THING}


def cursor_row_at(emu, vn: VarNames, slot: int) -> dict:
    """Scroll the cursor to `slot` and decode that row (what the player sees there)."""
    log = G.scroll_bag_to(emu, slot)
    row = next(r for r in window_rows(emu, vn) if r["display_slot"] == slot)
    return row | {"prompt_log": log}


def run_6b_variant(vn: VarNames, variant: str) -> dict:
    emu = open_emu("state_5c")
    try:
        return _run_6b_variant(emu, vn, variant)
    finally:
        emu.close()


def _run_6b_variant(emu, vn: VarNames, variant: str) -> dict:
    """Replay the 6b prefix (recorded in results/e3_6b_steps.json steps 1-5; the WRAM sha1
    after it is recorded here and must equal that file's step 5 `wram_sha1`), then swap
    the "?6'" thing with the variant's target, toss TOSS_6B of it from the index where it
    shows on screen, close, walk out."""
    route = f"6b_{variant}"
    thing, target = SLOT_6B_THING, SLOT_6B_TARGETS[variant]
    rec = Recorder(emu, route, vn)
    for desc, f in PREFIX_6B:
        rec.replay(desc, lambda f=f: f(emu))
    rec.log.append({"prefix": "steps 1-5 = results/e3_6b_steps.json steps 1-5 (replayed, "
                              "not re-recorded)",
                    "wram_sha1_after_prefix": hashlib.sha1(rec.wram()).hexdigest()})
    rec.do(f"look at the thing (index {thing}) and the target (index {target})",
           lambda: {"thing": cursor_row_at(emu, vn, thing),
                    "target": cursor_row_at(emu, vn, target)})
    res: dict = {}

    def swap():
        try:
            G.swap_items(emu, thing, target)
        except ActionTimeout as ex:
            res["swap_error"] = str(ex)[:1500]
            return {"error": res["swap_error"]}
        return {"thing_index_after": cursor_row_at(emu, vn, thing),
                "target_index_after": cursor_row_at(emu, vn, target)}
    sw = rec.do(f"swap_items({thing},{target})  [variant {variant}]", swap)
    if "swap_error" in res:
        return finish_variant(rec, emu, route, variant, failed="swap")
    names = {k: sw[k]["name_text"] for k in ("thing_index_after", "target_index_after")}
    where = target if names["target_index_after"] == "TM22" else (
        thing if names["thing_index_after"] == "TM22" else None)
    if where is None:
        rec.log.append({"error": f"TM22 not on screen at {thing} or {target} after the swap: {names}"})
        return finish_variant(rec, emu, route, variant, failed="locate")
    t = rec.do(f"toss {TOSS_6B} at list index {where} (TM22 as shown on screen)",
               lambda: toss_traced(emu, where, TOSS_6B))
    if "error" in t:
        return finish_variant(rec, emu, route, variant, failed="toss")
    return finish_variant(rec, emu, route, variant)


def finish_variant(rec: Recorder, emu, route: str, variant: str,
                   failed: str | None = None) -> dict:
    try:
        close_and_save(rec, emu, "6b", save=SAVE_6B_STATE[variant] and failed is None)
        finish_door(rec, emu, route)
        last = rec.log[-1]["extra"]
        rec.log.append({"variant": variant, "failed_step": failed,
                        "final_wCurMap": last["final_wCurMap"],
                        "is_hall_of_fame": last["is_hall_of_fame"]})
    except ActionTimeout as ex:
        rec.log.append({"variant": variant, "failed_step": failed or "close/door",
                        "error": str(ex)[:1500]})
    write(f"e3_{route}_steps.json", rec.log)
    return {"final": rec.log[-1]}


# ---- party overlap (H8) ------------------------------------------------------------------
def party_overlap(vn: VarNames) -> None:
    syms = symbols()
    e = open_emu("state_5c")
    out = []
    try:
        _overlap_rows(e, syms, vn, out)
    finally:
        e.close()
    write("e3_party_overlap.json", {"from_state": "state_5c", "slots": out})


def _overlap_rows(e, syms, vn: VarNames, out: list) -> None:
    for i in range(6, 11):
        row = {"slot_1based": i + 1, "index": i}
        for k, r in party_slot_ranges(syms, i).items():
            vars_: list[str] = []
            for a in r:
                b = vn.base(a)
                if not vars_ or vars_[-1] != b:
                    vars_.append(b)
            data = e.read_bytes(r.start, len(r))
            row[k] = {"range": f"${r.start:04X}-${r.stop - 1:04X}",
                      "start": syms.describe(r.start), "end": syms.describe(r.stop - 1),
                      "start_var": vn(r.start), "end_var": vn(r.stop - 1), "vars": vars_,
                      "bytes_state_5c": data.hex(" "), "text_state_5c": decode(data)}
        out.append(row)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["overlap", "6a", "6b", "6b_main", "6b_alt"])
    a = ap.parse_args()
    vn = VarNames(symbols())
    t0 = time.time()
    if a.what == "overlap":
        party_overlap(vn)
        r = {}
    elif a.what == "6a":
        r = run_6a(vn)
    elif a.what == "6b":
        r = run_6b(vn)
    else:
        r = run_6b_variant(vn, a.what.split("_")[1])
    tp = OUT / "e3_timings.json"
    t = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    t[a.what] = round(time.time() - t0, 1)
    # wall-clock times are not deterministic: kept out of the evidence files
    tp.write_text(json.dumps(t, indent=2), encoding="utf-8")
    if a.what in ROUTE_STATE:  # only routes that wrote a state
        st = STATES / f"{ROUTE_STATE[a.what]}.state"
        print(st.name, hashlib.sha1(st.read_bytes()).hexdigest())
    print(json.dumps(r, ensure_ascii=False, default=str)[:2000])


if __name__ == "__main__":
    main()
