"""E5: make Owned != 152 with party SWITCHes (incl. rival-name bytes). Data only.

Usage:
  python experiments/e5_owned.py predict     # results/e5_predictions.json (offline, no input)
  python experiments/e5_owned.py runs        # results/e5_runs.json, e5_*.png
  python experiments/e5_owned.py rival_sim   # results/e5_rival_sim.json (memory-write SIMULATION)
  python experiments/e5_owned.py rival_real  # results/e5_rival_real.json, states/e5_gary_*.state
  python experiments/e5_owned.py all         # all four, in this order

Model: mem.layouts.simulate_switch = SwitchPartyMon_InitVarOrSwapData step by step
(pokeyellow engine/menus/start_sub_menus.asm:735-856). Pair (a, b) = actions.game.swap_party(a, b):
slot a is picked first (wMenuItemToSwap - 1), b is the cursor slot (wCurrentMenuItem) when A is
pressed again. Plus an EMPIRICAL cursor rule (measured, see `CURSOR_RULE`): after the swap the
party-menu cursor leaves $ED (▶) at party_cursor_addr(b) and $7F at party_cursor_addr(a).

Owned = popcount(wPokedexOwned..wPokedexOwnedEnd), as E4. Names: `var` = e2_memmap.VarNames.
Committed states are only read; per-pair states live in a temporary directory.
"""
import argparse
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from actions.core import ActionTimeout, _screen, hold_until, select_menu_item, wait_overworld, wait_until
from actions.classify import classify_sram
from emu.pyboy_backend import open_emu, symbols
from experiments import e3_routes as E3
from experiments import e4_hof as E4
from experiments.e2_memmap import VarNames, runs_by_var
from mem import layouts as L
from mem import names as N
from mem.layouts import named_diff, party_slot_ranges, popcount
from mem.text import decode

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
WRAM = (0xC000, 0xE000)
OWNED = range(0xD2F6, 0xD309)       # wPokedexOwned..wPokedexOwnedEnd-1 (19 bytes)
SEEN = range(0xD309, 0xD31C)
RIVAL = range(0xD349, 0xD354)       # wRivalName (NAME_LENGTH)
PLAYER = range(0xD157, 0xD162)      # wPlayerName
SAVED_MAIN = range(0xD2F6, 0xDEE1)  # wMainDataStart..wBoxDataEnd-1 (sMainData + sCurBoxData)
OVERWORLD_MAP = range(0xC6E8, 0xCBFC)  # wOverworldMap..wOverworldMapEnd-1
REQUIRED = ((12, 19), (13, 20), (6, 13))
FIRST_SLOTS = (6, 7, 9, 12, 13)     # slots with a field inside wPokedexOwned
CURSOR_RULE = {"after_swap": {"b": 0xED, "a": 0x7F},
               "basis": "measured on (12,19), (13,20), (6,13) from before_door_6b before the "
                        "experiment was written (wTopMenuItemY = 1, wTopMenuItemX = 0); applied "
                        "only where the address is outside wTileMap"}

# Route-critical bytes (a change here can break or alter the walk to the door, the warp or
# the Hall of Fame pages). Derived from E3/E4 (notes/FINDINGS.md H6, E4) and the code:
CRITICAL = (
    ("map state", 0xD35D, 0xD36F,
     "wCurMap..wCurMapConnections: current map, view pointer, wYCoord/wXCoord, block coords, "
     "wLastMap (the LAST_MAP door's destination, home/overworld.asm:506-509), wCurMapTileset "
     "(CheckIfInOutsideMap, :686-691), height/width, data/text/script pointers"),
    ("warps", 0xD3AD, 0xD3B9,
     "wNumberOfWarps + wWarpEntries[0..2] (Red's house 1F has 3 warps, "
     "data/maps/objects/RedsHouse1F.asm:7-10); CheckWarpsNoCollision/CheckWarpsCollision loop "
     "over wNumberOfWarps entries only (home/overworld.asm:360-445)"),
    ("status flags", 0xD727, 0xD735,
     "wStatusFlags1..7, wMovementFlags: forced-warp bit (home/overworld.asm:395-397), "
     "scripted movement / joypad disable bits"),
    ("walk state", 0xD6FF, 0xD6FF, "wWalkBikeSurfState"),
    ("map script", 0xDA38, 0xDA38, "wCurMapScript"),
    ("HoF party", 0xD163, 0xD163,
     "wPartySpecies[0]: AnimateHallOfFame shows one page per species until $FF "
     "(engine/movie/hall_of_fame.asm:39-44); $FF = 0 pages as in E4"),
)
NOT_CRITICAL = (
    "wDestinationWarpID: written from the warp entry before use (WarpFound1, home/overworld.asm:449-451)",
    "wWarpEntries[3..31]: past wNumberOfWarps = 3, never read",
    "wNumBagItems / wBagItems / wPlayerMoney / wRivalName: the bag is not opened after "
    "before_door_6b; E4 showed money only changes the MONEY digits",
    "wPokedexSeen: only printed (E4 seen_151_only)",
    "wSpriteSet..wSpriteSetID: rewritten when the menu closes (measured in the probe and in "
    "e5_runs.json `close_diff`)",
)


def critical_addrs() -> dict[int, str]:
    out = {}
    for cat, lo, hi, _ in CRITICAL:
        for a in range(lo, hi + 1):
            out[a] = cat
    return out


def wram(emu) -> bytes:
    return emu.read_bytes(WRAM[0], WRAM[1] - WRAM[0])


def owned_of(img: bytes) -> int:
    return popcount(img[OWNED.start - WRAM[0]:OWNED.stop - WRAM[0]])


def seen_of(img: bytes) -> int:
    return popcount(img[SEEN.start - WRAM[0]:SEEN.stop - WRAM[0]])


def cursor_writes(syms, a: int, b: int) -> dict[int, int]:
    tm_end = syms.addr(N.W_TILEMAP) + N.TILEMAP_W * N.TILEMAP_H
    out = {}
    for slot, val in ((a, CURSOR_RULE["after_swap"]["a"]), (b, CURSOR_RULE["after_swap"]["b"])):
        ad = L.party_cursor_addr(syms, slot)
        if ad >= tm_end:
            out[ad] = val
    return out


def predict_image(syms, img: bytes, a: int, b: int) -> bytes:
    m = bytearray(L.simulate_switch(syms, img, a, b))
    for ad, v in cursor_writes(syms, a, b).items():
        m[L.wram_index(ad)] = v
    return bytes(m)


_PROV: dict = {}


def provenance(syms, a: int, b: int) -> list[int | None]:
    """Source CPU address (echo folded to $C000-$DFFF) of each wPokedexOwned byte after
    SWITCH(a, b): the model is run on two tag images (high / low address byte). None =
    written by the cursor rule."""
    if not _PROV:
        _PROV["hi"] = bytes(((WRAM[0] + k) >> 8) for k in range(0x2000))
        _PROV["lo"] = bytes(((WRAM[0] + k) & 0xFF) for k in range(0x2000))
    hi = L.simulate_switch(syms, _PROV["hi"], a, b)
    lo = L.simulate_switch(syms, _PROV["lo"], a, b)
    cw = cursor_writes(syms, a, b)
    out = []
    for ad in OWNED:
        k = ad - WRAM[0]
        out.append(None if ad in cw or (ad + 0x2000) in cw else hi[k] << 8 | lo[k])
    return out


def assess(syms, vn, img: bytes, a: int, b: int, crit: dict[int, str]) -> dict:
    """One pair on one WRAM image: predicted Owned/Seen, critical/side-effect bytes, flags."""
    touched = L.switch_touched(syms, a, b)
    echo = any(t >= 0xE000 for t in touched)
    try:
        after = predict_image(syms, img, a, b)
    except L.UnmodeledAddress as ex:
        return {"a": a, "b": b, "unmodeled": str(ex)}
    changed = [WRAM[0] + k for k in range(0x2000) if after[k] != img[k]]
    crit_changed = sorted({f"{crit[x]}: {vn(x)}" for x in changed if x in crit})
    saved_other = [x for x in changed if x in SAVED_MAIN and x not in OWNED and x not in SEEN]
    cur = {s: L.party_cursor_addr(syms, s) for s in (a, b)}
    src = provenance(syms, a, b)
    rival_bytes = [i for i, s in enumerate(src) if s is not None and s in RIVAL]
    return {
        "a": a, "b": b, "owned": owned_of(after), "seen": seen_of(after),
        "owned_bytes": after[OWNED.start - WRAM[0]:OWNED.stop - WRAM[0]].hex(" "),
        "critical_changed": crit_changed,
        "echo_ram": echo,
        "cursor_addrs": {str(s): f"${c:04X}" for s, c in cur.items()},
        "cursor_in_overworld_map": any(c in OVERWORLD_MAP or (c - 0x2000) in OVERWORLD_MAP
                                       for c in cur.values()),
        "saved_other_changed": len(saved_other),
        "saved_other_vars": sorted({vn.base(x) for x in saved_other}),
        "owned_from_rival_name": [f"wPokedexOwned+{i} <- {vn(src[i])}" for i in rival_bytes],
        "owned_sources": sorted({vn.base(s) if s is not None else "cursor" for s in src}),
    }


def is_safe(r: dict) -> bool:
    return ("unmodeled" not in r and r["owned"] < 152 and not r["critical_changed"]
            and not r["echo_ram"] and not r["cursor_in_overworld_map"])


def rank_key(r: dict):
    # fewest other saved-data bytes changed, then the lowest first slot (fewer cursor moves)
    return (r["saved_other_changed"], r["a"], r["b"])


def predict_state(syms, vn, state: str) -> dict:
    e = open_emu(state)
    try:
        img = wram(e)
    finally:
        e.close()
    crit = critical_addrs()
    rows = []
    for a in FIRST_SLOTS:
        for b in range(255):
            if b == a:
                continue
            rows.append(assess(syms, vn, img, a, b, crit))   # a picked first
            rows.append(assess(syms, vn, img, b, a, crit))   # b picked first
    uniq = {}
    for r in rows:
        uniq[(r["a"], r["b"])] = r
    rows = [uniq[k] for k in sorted(uniq)]
    safe = sorted((r for r in rows if is_safe(r)), key=rank_key)
    lower = [r for r in rows if "unmodeled" not in r and r["owned"] < 152]
    return {
        "state": f"states/{state}.state",
        "wram_sha1": hashlib.sha1(img).hexdigest(),
        "owned_before": owned_of(img), "seen_before": seen_of(img),
        "rival_name_before": img[RIVAL.start - WRAM[0]:RIVAL.stop - WRAM[0]].hex(" "),
        "required": [uniq[p] for p in REQUIRED],
        "counts": {"pairs": len(rows), "owned_lt_152": len(lower), "safe": len(safe),
                   "owned_lt_152_but_echo": sum(r["echo_ram"] for r in lower),
                   "owned_lt_152_but_critical": sum(bool(r["critical_changed"]) for r in lower),
                   "owned_lt_152_but_cursor_in_overworld_map":
                       sum(r["cursor_in_overworld_map"] for r in lower)},
        "safe_ranked": safe[:20],
        "rival_sourced": sorted((r for r in rows if r.get("owned_from_rival_name")),
                                key=lambda r: (not is_safe(r), rank_key(r)))[:20],
        "all_pairs": [{k: r.get(k) for k in ("a", "b", "owned", "seen", "echo_ram",
                                             "cursor_in_overworld_map", "saved_other_changed")}
                      | {"critical": len(r.get("critical_changed", []))} for r in rows],
    }


def geometry(syms, vn) -> dict:
    out = {"player_name": f"${PLAYER.start:04X}-${PLAYER.stop - 1:04X}",
           "wPartyCount": f"${syms.addr(N.W_PARTY_COUNT):04X}",
           "player_name_note": "linear addresses: the lowest byte any slot field can reach is "
                               f"wPartySpecies + 0 = ${syms.addr(N.W_PARTY_SPECIES):04X} (species "
                               "of slot 0); struct/OT/nick bases are higher and indices >= 0 with "
                               "16-bit adds, so no field's address lies in wPlayerName. Through "
                               "echo RAM see player_name_covered_by_echo",
           "highest_slot_fields": {k: f"${r.start:04X}-${r.stop - 1:04X}"
                                   for k, r in party_slot_ranges(syms, 254).items()},
           "owned_covered_by": [], "rival_covered_by": [], "player_name_covered_by": [],
           "player_name_covered_by_echo": [],
           "echo_note": "echo RAM $E000-$FDFF mirrors $C000-$DDFF; a slot field at $E000+ "
                        "touches the mirrored WRAM byte"}
    for i in range(255):
        for k, r in party_slot_ranges(syms, i).items():
            folded = (range(r.start - 0x2000, r.stop - 0x2000) if r.start >= 0xE000
                      else range(0))
            for name, tgt, span in (("owned_covered_by", OWNED, r),
                                    ("rival_covered_by", RIVAL, r),
                                    ("player_name_covered_by", PLAYER, r),
                                    ("player_name_covered_by_echo", PLAYER, folded)):
                lo, hi = max(span.start, tgt.start), min(span.stop, tgt.stop)
                if lo < hi:
                    out[name].append({"slot": i, "field": k,
                                      "range": f"${r.start:04X}-${r.stop - 1:04X}",
                                      "overlap": f"${lo:04X}-${hi - 1:04X}"})
    return out


def cmd_predict() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    res = {"model": "mem.layouts.simulate_switch + CURSOR_RULE", "cursor_rule": CURSOR_RULE,
           "pair_meaning": "(a, b) = swap_party(a, b): a picked first, b = cursor slot",
           "scan": "a in FIRST_SLOTS x b in 0..254, both orders",
           "safe_rule": "owned < 152, no CRITICAL byte changed, no echo-RAM access "
                        "(slot fields >= $E000 mirror $C000-$DDFF: audio, sprite state, OAM "
                        "buffer, tilemap), party cursor not inside wOverworldMap",
           "critical": [{"category": c, "range": f"${lo:04X}-${hi:04X}", "why": w}
                        for c, lo, hi, w in CRITICAL],
           "not_critical": list(NOT_CRITICAL),
           "geometry": geometry(syms, vn),
           "states": {s: predict_state(syms, vn, s) for s in ("before_door_6b", "before_door_6a")}}
    write("e5_predictions.json", res)
    return res


# ---- emulator runs ---------------------------------------------------------------------
def model_mismatch(syms, vn, before: bytes, pred: bytes, got: bytes) -> list[dict]:
    """Bytes where the measured WRAM after swap_party differs from the model, outside
    E3's GAME_DIFF_EXCLUDE, plus wSwitchPartyMonTempBuffer (inside it). Cursor addresses
    inside the exclusion list are NOT compared here; cursor_check covers them."""
    tmp = syms.addr(L.W_SWITCH_TEMP)
    out = []
    for k in range(0x2000):
        if pred[k] == got[k]:
            continue
        ad = WRAM[0] + k
        if E3.excluded_category(ad) and not (tmp <= ad < tmp + N.PARTYMON_STRUCT_LENGTH):
            continue
        out.append({"addr": f"${ad:04X}", "var": vn(ad), "before": f"0x{before[k]:02X}",
                    "model": f"0x{pred[k]:02X}", "measured": f"0x{got[k]:02X}"})
    return out


def cursor_check(syms, a, b, got: bytes) -> list[dict]:
    return [{"addr": f"${ad:04X}", "rule": f"0x{v:02X}", "measured": f"0x{got[L.wram_index(ad)]:02X}"}
            for ad, v in cursor_writes(syms, a, b).items()]


def dex(img: bytes) -> dict:
    return {"owned": owned_of(img), "seen": seen_of(img),
            "owned_bytes": img[OWNED.start - WRAM[0]:OWNED.stop - WRAM[0]].hex(" ")}


def game_diff(syms, vn, before: bytes, after: bytes) -> tuple[list, dict]:
    return E3.split_diff(named_diff(syms, WRAM[0], before, after), vn)


def hof_summary(h: dict) -> dict:
    row = E4.summary_row(h)
    keep = ("seen", "owned", "reached_stats", "has_error_word", "rating_threshold", "text_ptr",
            "text_ptr_label", "bytes_copied", "text_prompts", "hof_mon_pages", "money_row10",
            "final_rows_12_17")
    return {k: row[k] for k in keep} | {
        "finished": h["finished"], "warped_to": h["warped_to"],
        "rating_found": h["rating"].get("found"),
        "screens": {k: (v or {}).get("screenshot") for k, v in h["screens"].items()},
        "owned_screen_rows_12_17": ((h["screens"].get("owned") or {}).get("screen") or [])[12:18],
        "rating_screen_rows_12_17": ((h["screens"].get("rating") or {}).get("screen") or [])[12:18],
        "text_prompts_answered": h["text_prompts_answered"]}


def run_pair(syms, vn, namer, rom, state: str, a: int, b: int, tag: str,
             prepare=None, state_path: Path | None = None, prefix: str = "e5") -> dict:
    """state -> [prepare(emu, vn) memory writes] -> open_party -> swap_party(a, b) -> close_menus
    -> walk_to door -> E3.exit_door -> (Hall of Fame) E4._run from the same post-close state.
    Screenshots are results/{prefix}_{tag}_*.png (E6 reuses this with prefix "e6")."""
    emu = open_emu(state) if state_path is None else open_emu()
    if state_path is not None:
        emu.load_state(state_path)
    rec: dict = {"tag": tag, "state": f"states/{state}.state", "pair": [a, b],
                 "meaning": f"swap_party({a}, {b}): slot {a} picked first"}
    with tempfile.TemporaryDirectory() as td:
        try:
            rec["writes"] = prepare(emu, vn) if prepare else []
            w0 = wram(emu)
            rec["before"] = dex(w0) | {"wLastMap": f"0x{emu.u8(N.W_LAST_MAP):02X}",
                                       "wRivalName": emu.read(N.W_RIVAL_NAME, 11).hex(" "),
                                       "wPlayerName": emu.read(N.W_PLAYER_NAME, 11).hex(" ")}
            G.open_party(emu)
            w_open = wram(emu)
            rec["party_menu"] = {k: emu.u8(k) for k in ("wTopMenuItemY", "wTopMenuItemX",
                                                         "wMaxMenuItem")}
            pred = predict_image(syms, w_open, a, b)
            rec["predicted"] = dex(pred) | {
                "wPlayerName": pred[PLAYER.start - WRAM[0]:PLAYER.stop - WRAM[0]].hex(" ")}
            try:
                G.swap_party(emu, a, b)
            except ActionTimeout as ex:
                rec["swap_error"] = str(ex)[:1500]
                emu.screenshot(OUT / f"{prefix}_{tag}_swap_error.png")
                rec["swap_error_screenshot"] = f"results/{prefix}_{tag}_swap_error.png"
                return rec
            w_sw = wram(emu)
            rec["after_swap"] = dex(w_sw) | {"wPlayerName": emu.read(N.W_PLAYER_NAME, 11).hex(" ")}
            mm = model_mismatch(syms, vn, w_open, pred, w_sw)
            rec["model_mismatch"] = mm
            rec["model_mismatch_except_wStatusFlags5"] = [m for m in mm if m["var"] != "wStatusFlags5"]
            rec["cursor_rule_check"] = cursor_check(syms, a, b, w_sw)
            emu.screenshot(OUT / f"{prefix}_{tag}_swap.png")
            rec["swap_screenshot"] = f"results/{prefix}_{tag}_swap.png"
            G.close_menus(emu)
            wait_overworld(emu)
            w_c = wram(emu)
            rec["after_close"] = dex(w_c) | {"key": E3.key_vars(emu)}
            cd, _ = game_diff(syms, vn, w_sw, w_c)
            rec["close_diff_vars"] = runs_by_var(cd, vn)
            gd, ex_sum = game_diff(syms, vn, w0, w_c)
            rec["game_diff_vars"] = runs_by_var(gd, vn)
            rec["game_diff"] = gd
            rec["excluded_summary"] = ex_sum
            st = Path(td) / "after_close.state"
            emu.save_state(st)
            try:
                G.walk_to(emu, E3.DOOR_X, E3.DOOR_Y, order="yx")
            except ActionTimeout as ex:
                rec["walk_error"] = str(ex)[:1500]
                emu.screenshot(OUT / f"{prefix}_{tag}_walk_error.png")
                rec["walk_error_screenshot"] = f"results/{prefix}_{tag}_walk_error.png"
                return rec
            door = E3.exit_door(emu, tag, prefix=prefix)
            rec["door"] = {k: door[k] for k in ("map_changed_after_frames", "hooks",
                                                "final_wCurMap", "is_hall_of_fame", "key", "screen",
                                                "screenshot")}
        finally:
            emu.close()
        if not rec["door"]["is_hall_of_fame"]:
            return rec
        e2 = open_emu()
        try:
            e2.load_state(st)
            try:
                h = E4._run(e2, "6b", tag, [], namer, rom, True,
                            state=f"{rec['state']} + swap_party({a}, {b}) + close_menus",
                            tag=f"{prefix}_{tag}")
                rec["hof"] = hof_summary(h)
            except ActionTimeout as ex:
                rec["hof_error"] = str(ex)[:1500]
        finally:
            e2.close()
    return rec


def chosen_pairs(pred: dict) -> dict:
    s = pred["states"]["before_door_6b"]
    req = {tuple(sorted(p)) for p in REQUIRED}
    top, seen = [], set(req)
    for r in s["safe_ranked"]:
        u = tuple(sorted((r["a"], r["b"])))
        if u not in seen:
            seen.add(u)
            top.append((r["a"], r["b"]))
        if len(top) == 3:
            break
    rival = next(((r["a"], r["b"]) for r in s["rival_sourced"] if is_safe(r)), None)
    return {"required": list(REQUIRED), "top_safe": top, "rival": rival}


def load_predictions() -> dict:
    return json.loads((OUT / "e5_predictions.json").read_text(encoding="utf-8"))


def cmd_runs() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    ch = chosen_pairs(load_predictions())
    pairs = [("required", p) for p in ch["required"]] + [("top_safe", p) for p in ch["top_safe"]]
    if ch["rival"] and ch["rival"] not in [p for _, p in pairs]:
        pairs.append(("rival", ch["rival"]))
    pairs.append(("echo_player_name", ECHO_CHECK))
    runs = []
    for kind, (a, b) in pairs:
        r = run_pair(syms, vn, namer, rom, "before_door_6b", a, b, f"6b_{a}_{b}")
        runs.append({"kind": kind} | r)
    res = {"chosen": ch, "runs": runs, "summary": [run_row(r) for r in runs]}
    write("e5_runs.json", res)
    return res


def run_row(r: dict) -> dict:
    h = r.get("hof") or {}
    return {"tag": r["tag"], "kind": r.get("kind"), "pair": r["pair"],
            "predicted_owned": (r.get("predicted") or {}).get("owned"),
            "measured_owned_after_swap": (r.get("after_swap") or {}).get("owned"),
            "measured_owned_after_close": (r.get("after_close") or {}).get("owned"),
            "model_mismatch_except_wStatusFlags5": len(r.get("model_mismatch_except_wStatusFlags5", [])),
            "error": r.get("swap_error") and "swap" or r.get("walk_error") and "walk"
                     or r.get("hof_error") and "hof" or None,
            "final_wCurMap": (r.get("door") or {}).get("final_wCurMap"),
            "hof_owned": h.get("owned"), "hof_error_word": h.get("has_error_word"),
            "rating_text": h.get("text_ptr_label"), "text_prompts": h.get("text_prompts"),
            "money": h.get("money_row10"), "final_rows_12_17": h.get("final_rows_12_17")}


# ---- rival name ------------------------------------------------------------------------
def preset_rival_buffer(syms, name: str) -> bytes:
    """The 11 bytes ChooseRivalName leaves in wRivalName for a preset: GetDefaultName copies
    NAME_BUFFER_LENGTH (20) bytes from the name's start in DefaultNamesRivalList to
    wNameBuffer (engine/movie/oak_speech/oak_speech2.asm:192-214), OakSpeechSlidePicLeft copies
    NAME_LENGTH (11) of them to wRivalName (:75-77). Read from the ROM."""
    rom = E4.rom_bytes()
    s = syms["DefaultNamesRivalList"]
    data = E4.rom_at(rom, s.bank, s.addr, 64)
    names = []
    i = 0
    while len(names) < 4:
        j = data.index(0x50, i)
        names.append((i, decode(data[i:j + 1])))
        i = j + 1
    start = next(off for off, n in names if n == name)
    return data[start:start + N.NAME_LENGTH]


# slot 185's struct ($F136-$F161) mirrors $D136-$D161 (incl. wPlayerName); one measured check
ECHO_CHECK = (9, 185)
RIVAL_SIM_NAMES = ("GARY", "JOHN")
REAL_RIVAL = "GARY"


def cmd_rival_sim() -> dict:
    """SIMULATION: the rival name is written into WRAM (as if chosen at the naming menu);
    no naming screen is run. Bytes 0-4 of wRivalName are $FF in before_door_6b (E3's swap
    2 <-> 11); the written buffer replaces all 11 bytes, the rival pair only reads 5-10."""
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    a, b = chosen_pairs(load_predictions())["rival"]
    out = {"simulation": True,
           "method": "memory write: wRivalName <- preset_rival_buffer(name) right after loading "
                     "states/before_door_6b.state, then the same run as e5_runs.json",
           "pair": [a, b], "runs": []}
    for name in RIVAL_SIM_NAMES:
        buf = preset_rival_buffer(syms, name)

        def prep(emu, vn, buf=buf):
            return [E4._w(emu, vn, N.W_RIVAL_NAME, buf)]
        e = open_emu("before_door_6b")
        try:
            prep(e, vn)
            r = assess(syms, vn, wram(e), a, b, critical_addrs())
        finally:
            e.close()
        run = run_pair(syms, vn, namer, rom, "before_door_6b", a, b,
                       f"sim_{name.lower()}_{a}_{b}", prepare=prep)
        out["runs"].append({"name": name, "buffer": buf.hex(" "), "buffer_text": decode(buf),
                            "prediction": r} | run)
    out["summary"] = [run_row(r) | {"name": r["name"]} for r in out["runs"]]
    write("e5_rival_sim.json", out)
    return out


def boot_continue_state(sram: bytes, path: Path) -> dict:
    """e1_cut_sweep.make_state_5c's steps, saving to `path`."""
    e = open_emu(sram=sram)
    try:
        boot = G.boot_to_main_menu(e)
        select_menu_item(e, "CONTINUE")
        wait_until(e, lambda: e.has_text("PLAYER"), max_frames=300)
        hold_until(e, "a", lambda: not e.has_text("PLAYER"), max_frames=120)
        wait_overworld(e, max_frames=1500)
        e.save_state(path)
        return {"boot": boot, "wPartyCount": f"0x{e.u8(N.W_PARTY_COUNT):02X}",
                "wRivalName": e.read(N.W_RIVAL_NAME, 11).hex(" "),
                "wRivalName_text": decode(e.read(N.W_RIVAL_NAME, 11))}
    finally:
        e.close()


def sha(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


def cmd_rival_real() -> dict:
    """A real new game with rival REAL_RIVAL through the existing chain: E0 (delete save,
    text speed, new_game, stairs) -> E1 save cut at offset 31 (classified) -> CONTINUE ->
    E3 6b-main inputs (party swaps 1<->10, 9<->7; bag swap 30<->35; toss 68 at 35) -> close ->
    the rival pair -> door -> Hall of Fame."""
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    a, b = chosen_pairs(load_predictions())["rival"]
    tagn = REAL_RIVAL.lower()
    out: dict = {"simulation": False, "rival": REAL_RIVAL, "pair": [a, b], "steps": {}}
    st_save = STATES / f"e5_{tagn}_before_save.state"
    st_5c = STATES / f"e5_{tagn}_state_5c.state"
    st_door = STATES / f"e5_{tagn}_before_door_6b.state"
    # E0 chain
    e = open_emu(sram=bytes(N.SRAM_SIZE))
    try:
        G.delete_save(e)
        out["steps"]["boot_after_delete"] = G.boot_to_main_menu(e)
        G.set_text_speed_fast(e)
        G.new_game(e, rival=REAL_RIVAL)
        out["steps"]["after_new_game"] = {
            "wPlayerName": decode(e.read(N.W_PLAYER_NAME, 11)),
            "wRivalName": e.read(N.W_RIVAL_NAME, 11).hex(" "),
            "wRivalName_text": decode(e.read(N.W_RIVAL_NAME, 11)),
            "expected_buffer": preset_rival_buffer(syms, REAL_RIVAL).hex(" "),
            "wPlayerID": e.read("wPlayerID", 2).hex(" ")}
        G.goto_save_point(e)
        e.save_state(st_save)
    finally:
        e.close()
    # E1: save cut, classify; offset 31 first (E1's 5c), else the first 5c in 26..40
    tried = []
    sram5c = None
    for off in [31] + [k for k in range(26, 41) if k != 31]:
        e = open_emu(f"e5_{tagn}_before_save")
        try:
            sram = G.save_and_cut(e, off)
        finally:
            e.close()
        c = classify_sram(sram)
        tried.append({"offset": off, "category": c["category"]})
        if c["category"] == "5c":
            sram5c = sram
            break
    out["steps"]["save_cut"] = tried
    if sram5c is None:
        out["error"] = "no 5c offset found"
        write("e5_rival_real.json", out)
        return out
    out["steps"]["state_5c"] = boot_continue_state(sram5c, st_5c)
    # E3 6b-main inputs
    e = open_emu(f"e5_{tagn}_state_5c")
    try:
        log = []
        for desc, f in E3.PREFIX_6B:
            f(e)
            log.append(desc)
        thing, target = E3.SLOT_6B_THING, E3.SLOT_6B_TARGETS["main"]
        rows = {"thing": E3.cursor_row_at(e, vn, thing), "target": E3.cursor_row_at(e, vn, target)}
        out["steps"]["bag_rows_before_swap"] = {k: {x: v[x] for x in ("display_slot", "name_text",
                                                                       "qty_text", "effective_id",
                                                                       "effective_qty",
                                                                       "effective_qty_var")}
                                                for k, v in rows.items()}
        try:
            G.swap_items(e, thing, target)
            log.append(f"swap_items({thing},{target})")
            t = E3.toss_traced(e, target, E3.TOSS_6B)
            log.append(f"toss {E3.TOSS_6B} at {target}")
            out["steps"]["toss"] = {k: t.get(k) for k in ("list_index", "id_before", "qty_before",
                                                          "qty_after", "qty_addr", "error",
                                                          "chooser_at_n")}
            G.close_menus(e)
            wait_overworld(e)
            e.save_state(st_door)
        except ActionTimeout as ex:
            out["steps"]["chain_error"] = str(ex)[:1500]
        out["steps"]["chain_log"] = log
        out["steps"]["before_door"] = E3.key_vars(e) | {
            "wRivalName": e.read(N.W_RIVAL_NAME, 11).hex(" "),
            "owned": popcount(e.read(N.W_POKEDEX_OWNED, N.DEX_FLAG_BYTES))}
    finally:
        e.close()
    if "chain_error" in out["steps"]:
        write("e5_rival_real.json", out)
        return out
    e = open_emu(f"e5_{tagn}_before_door_6b")
    try:
        img = wram(e)
    finally:
        e.close()
    out["prediction"] = assess(syms, vn, img, a, b, critical_addrs())
    out["run"] = run_pair(syms, vn, namer, rom, f"e5_{tagn}_before_door_6b", a, b,
                          f"real_{tagn}_{a}_{b}")
    out["summary"] = run_row(out["run"])
    sim = OUT / "e5_rival_sim.json"
    if sim.exists():
        s = json.loads(sim.read_text(encoding="utf-8"))
        sr = next((r for r in s["runs"] if r["name"] == REAL_RIVAL), None)
        if sr:
            out["vs_simulation"] = {
                "sim_owned_bytes": sr["after_swap"]["owned_bytes"] if "after_swap" in sr else None,
                "real_owned_bytes": (out["run"].get("after_swap") or {}).get("owned_bytes"),
                "sim_hof": run_row(sr), "real_hof": out["summary"]}
    out["states"] = {p.name: sha(p) for p in (st_save, st_5c, st_door) if p.exists()}
    write("e5_rival_real.json", out)
    return out


def write(name: str, obj) -> None:
    (OUT / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["predict", "runs", "rival_sim", "rival_real", "all"])
    a = ap.parse_args()
    cmds = {"predict": cmd_predict, "runs": cmd_runs, "rival_sim": cmd_rival_sim,
            "rival_real": cmd_rival_real}
    todo = list(cmds) if a.what == "all" else [a.what]
    tp = OUT / "e5_timings.json"
    t = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    for w in todo:
        t0 = time.time()
        r = cmds[w]()
        t[w] = round(time.time() - t0, 1)
        tp.write_text(json.dumps(t, indent=2), encoding="utf-8")  # wall clock: not evidence
        print(w, json.dumps(summary(w, r), ensure_ascii=False, default=str)[:3000])


def summary(what: str, r: dict) -> dict:
    if what == "predict":
        return {s: {"counts": v["counts"],
                    "required": [(x["a"], x["b"], x["owned"], x["critical_changed"]) for x in v["required"]],
                    "safe_top": [(x["a"], x["b"], x["owned"], x["saved_other_changed"],
                                  x["saved_other_vars"]) for x in v["safe_ranked"][:6]],
                    "rival_top": [(x["a"], x["b"], x["owned"], is_safe(x), x["owned_from_rival_name"][:3])
                                  for x in v["rival_sourced"][:6]]}
                for s, v in r["states"].items()}
    if "summary" in r:
        return {"summary": r["summary"], "vs_simulation": r.get("vs_simulation"),
                "steps": r.get("steps")}
    return r


if __name__ == "__main__":
    main()
