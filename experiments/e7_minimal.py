"""E7: minimal-input route. Phase A = SIMULATION (labeled memory writes), Phase B = real run.

Usage:
  python experiments/e7_minimal.py predict  # results/e7_predict.json (offline model, no input)
  python experiments/e7_minimal.py sim      # results/e7_sim.json, e7_sim_*.png
  python experiments/e7_minimal.py real     # results/e7_real.json, e7_real_*.png, states/e7_real_*.state
  python experiments/e7_minimal.py view     # results/e7_user_view.json (reads e7_sim.json, e7_real.json)
  python experiments/e7_minimal.py all      # predict, sim, real, view in this order

Route = E6's (FINDINGS 「E6」) with fewer inputs:
  rival name "? " (2 chars + START; '?' $E6 = TM30 as id, space $7F = qty 127 -> toss 9);
  ONE party-menu visit from state_5c: swap_party(3, 6) then swap_party(8, 9) without leaving the
  menu (after a SWITCH the game jumps back to HandlePartyMenuInput with wCurrentMenuItem kept,
  home/pokemon.asm `.handleSwap`), close; bag: swap_items(22, 35), toss 9 at 35 (wLastMap -> 0x76);
  close; door; Hall of Fame. No party swap after the bag.
Cross-check: the E6 order from state_5c ((9, 8), close, bag, (3, 6)).

Phase A starts from the committed states/state_5c.state and WRITES wRivalName = name + $50 + $00
fill (11 bytes; `writes` has before/after), then only normal input. Phase B is a real new game.
Pairs (a, b) = actions.game.swap_party(a, b): 0-based, a picked first (as E5/E6). Bag indices are
0-based from the top of the list. Committed states are only read.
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
from actions.classify import classify_sram
from actions.core import ActionTimeout, wait_overworld
from emu.pyboy_backend import open_emu, symbols
from experiments import e3_routes as E3
from experiments import e4_hof as E4
from experiments import e5_owned as E5
from experiments import e6_rival_toss as E6
from experiments.e2_memmap import VarNames, runs_by_var
from mem import layouts as L
from mem import names as N
from mem.layouts import bag_slot_addr
from mem.text import decode

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
START_STATE = "state_5c"
HOF = N.MAP_HALL_OF_FAME
SRC, DST = E6.SRC, E6.DST          # 22, 35
ROWS = (20, 21, 22, 23, 24, 25, 33, 34, 35, 36, 37, 38)
NAMES = {"q_sp": bytes([0xE6, 0x7F]),                    # "? "  (primary)
         "q_6sp": bytes([0xE6]) + bytes([0x7F]) * 6,     # "?" + 6 spaces
         "pk_6sp": bytes([0xE1]) + bytes([0x7F]) * 6,    # "<PK>" + 6 spaces
         "pk_sp": bytes([0xE1, 0x7F])}                   # "<PK> "
PRIMARY = "q_sp"
ONE_VISIT = ((3, 6), (8, 9))       # 4th <-> 7th, then 9th <-> 10th (1-based), same visit
E6_FIRST, E6_LAST = (9, 8), (3, 6)  # E6 order: (9, 8), close, bag, (3, 6)
CHANGED_EXPECTED = ((0xD2F6, 0xD30B), (0xCCA2, 0xCCC2))  # brief: dex flags, switch temp buffer


def buffer(name: bytes) -> bytes:
    """wRivalName as the naming screen leaves it for `name` (brief): name + '@' + $00 fill."""
    return name + b"\x50" + bytes(N.NAME_LENGTH - len(name) - 1)


def write(name: str, obj) -> None:
    (OUT / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=sorted),
                            encoding="utf-8")


def wram(emu) -> bytes:
    return E5.wram(emu)


def at(img: bytes, addr: int, n: int = 1) -> bytes:
    return img[addr - 0xC000:addr - 0xC000 + n]


def image_facts(syms, img: bytes) -> dict:
    (a22, q22), (a35, q35) = bag_slot_addr(syms, SRC), bag_slot_addr(syms, DST)
    return {"owned": E5.owned_of(img), "seen": E5.seen_of(img),
            "wNumBagItems": f"0x{at(img, syms.addr(N.W_NUM_BAG_ITEMS))[0]:02X}",
            "index22": f"{at(img, a22)[0]:02X} {at(img, q22)[0]:02X}",
            "index35": f"{at(img, a35)[0]:02X} {at(img, q35)[0]:02X}",
            "wLastMap": f"0x{at(img, syms.addr(N.W_LAST_MAP))[0]:02X}",
            "wRivalName": at(img, syms.addr(N.W_RIVAL_NAME), N.NAME_LENGTH).hex(" ")}


def ranges(addrs: list[int]) -> list[str]:
    out, run = [], []
    for a in sorted(addrs):
        if run and a != run[-1] + 1:
            out.append(run)
            run = []
        run.append(a)
    if run:
        out.append(run)
    return [f"${r[0]:04X}-${r[-1]:04X}" if len(r) > 1 else f"${r[0]:04X}" for r in out]


# ---- predictions (model only) ------------------------------------------------------------------
def predict_name(syms, vn, img5c: bytes, name: bytes) -> dict:
    """Both orders on the SWITCH model (E5.predict_image = simulate_switch + cursor rule) and E6's
    bag model, from state_5c's WRAM with wRivalName = buffer(name)."""
    rv = syms.addr(N.W_RIVAL_NAME)
    img = bytearray(img5c)
    img[rv - 0xC000:rv - 0xC000 + N.NAME_LENGTH] = buffer(name)
    img = bytes(img)
    crit = E5.critical_addrs()
    n = name[1] - HOF
    # one visit: (3,6) -> (8,9) -> bag
    p1 = E5.predict_image(syms, img, *ONE_VISIT[0])
    p2 = E5.predict_image(syms, p1, *ONE_VISIT[1])
    one_final = E6.bag_model(p2, n, syms)
    # E6 order: (9,8) -> bag -> (3,6)
    q1 = E5.predict_image(syms, img, *E6_FIRST)
    q2 = E6.bag_model(q1, n, syms)
    e6_final = E5.predict_image(syms, q2, *E6_LAST)
    diff = [0xC000 + k for k in range(0x2000) if one_final[k] != e6_final[k]]
    inside = [a for a in diff if any(lo <= a <= hi for lo, hi in CHANGED_EXPECTED)]
    changed_one = [0xC000 + k for k in range(0x2000) if one_final[k] != img[k]]
    return {
        "name": name.hex(" "), "name_text": decode(name), "buffer": buffer(name).hex(" "),
        "toss_n": n,
        "one_visit": {"after_party": image_facts(syms, p2), "final": image_facts(syms, one_final),
                      "steps": [E5.assess(syms, vn, img, *ONE_VISIT[0], crit),
                                E5.assess(syms, vn, p1, *ONE_VISIT[1], crit)]},
        "e6_order": {"after_first_party": image_facts(syms, q1),
                     "final": image_facts(syms, e6_final),
                     "steps": [E5.assess(syms, vn, img, *E6_FIRST, crit),
                               E5.assess(syms, vn, q2, *E6_LAST, crit)]},
        "orders_differ_at": ranges(diff),
        "orders_differ_vars": sorted({vn.base(a) for a in diff}),
        "orders_differ_outside_expected": ranges([a for a in diff if a not in inside]),
        "orders_differ_critical": sorted({crit[a] for a in diff if a in crit}),
        "one_visit_changed_critical": sorted({f"{crit[a]}: {vn(a)}" for a in changed_one
                                               if a in crit}),
        "_img": img, "_one_final": one_final, "_e6_final": e6_final}


def cmd_predict() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    e = open_emu(START_STATE)
    try:
        img5c = wram(e)
    finally:
        e.close()
    preds = {t: predict_name(syms, vn, img5c, nm) for t, nm in NAMES.items()}
    for p in preds.values():
        for k in ("_img", "_one_final", "_e6_final"):
            p.pop(k)
    out = {"model": "E5.predict_image (mem.layouts.simulate_switch + E5 CURSOR_RULE) and "
                    "E6.bag_model (swap 22<->35, toss n at 35)",
           "start": f"states/{START_STATE}.state + wRivalName = name + $50 + $00 fill",
           "state_5c_wram_sha1": hashlib.sha1(img5c).hexdigest(),
           "one_visit": [list(p) for p in ONE_VISIT],
           "e6_order": {"before_bag": list(E6_FIRST), "after_bag": list(E6_LAST)},
           "expected_diff_ranges": [f"${lo:04X}-${hi:04X}" for lo, hi in CHANGED_EXPECTED],
           "critical": "E5.critical_addrs()", "names": preds}
    write("e7_predict.json", out)
    return out


# ---- party visit (measured) ---------------------------------------------------------------------
def party_visit(emu, syms, vn, pairs, prefix: str) -> dict:
    """Party menu open (polling): swap each pair in turn WITHOUT leaving the menu. Per pick: the
    cursor item before moving, moves and direction; after each swap: wCurrentMenuItem,
    wMenuItemToSwap, and the model check (E5.model_mismatch on the image before that swap).
    E6.swap_party_traced (same inputs as swap_party) screenshots each stage as {prefix}_{a}_{b}_*."""
    w_open = wram(emu)
    steps, prev = [], w_open
    for k, (a, b) in enumerate(pairs):
        cur0 = emu.u8(N.W_CURRENT_MENU_ITEM)
        rec = {"pair": [a, b], "mons_1based": [a + 1, b + 1],
               "first_pick": {"cursor_started_at": cur0, "moves": abs(a - cur0),
                              "direction": "down" if a > cur0 else "up" if a < cur0 else "none"}}
        pred = E5.predict_image(syms, prev, a, b)
        try:
            tr = E6.swap_party_traced(emu, a, b, f"{prefix}_{a}_{b}")
            tr.pop("cursor_moves_to_first", None)   # assumes a start at 0; see first_pick
            rec["trace"] = tr
            rec["second_pick"] = {k2: tr["at_second"][k2] for k2 in
                                  ("cursor_started_at", "moves", "direction")}
        except ActionTimeout as ex:
            rec["swap_error"] = str(ex)[:1500]
            steps.append(rec)
            return {"steps": steps, "error": True}
        got = wram(emu)
        mm = E5.model_mismatch(syms, vn, prev, pred, got)
        rec["after"] = {"wCurrentMenuItem": emu.u8(N.W_CURRENT_MENU_ITEM),
                        "wMenuItemToSwap": emu.u8("wMenuItemToSwap"),
                        "menu_still_open": emu.has_text("Choose"),
                        "owned": E5.owned_of(got), "seen": E5.seen_of(got),
                        "predicted_owned": E5.owned_of(pred), "predicted_seen": E5.seen_of(pred)}
        rec["model_mismatch_except_wStatusFlags5"] = [m for m in mm if m["var"] != "wStatusFlags5"]
        rec["model_mismatch_wStatusFlags5"] = [m for m in mm if m["var"] == "wStatusFlags5"]
        rec["cursor_rule_check"] = E5.cursor_check(syms, a, b, got)
        steps.append(rec)
        prev = got
    chain = w_open
    for a, b in pairs:
        chain = E5.predict_image(syms, chain, a, b)
    mm = E5.model_mismatch(syms, vn, w_open, chain, prev)
    return {"steps": steps,
            "total_cursor_moves": sum(s["first_pick"]["moves"] + s.get("second_pick", {}).get("moves", 0)
                                      for s in steps),
            "chained_model_mismatch_except_wStatusFlags5":
                [m for m in mm if m["var"] != "wStatusFlags5"],
            "_w_open": w_open, "_w_end": prev}


def after_party(emu, syms, vn, w_before: bytes) -> dict:
    G.close_menus(emu)
    wait_overworld(emu)
    w = wram(emu)
    game, _ = E3.split_diff(L.named_diff(syms, 0xC000, w_before, w), vn)
    return {"key": E6.key(emu), "facts": image_facts(syms, w),
            "slots": [E6.slot_info(emu, i) for i in (SRC, DST)],
            "game_diff_vars": runs_by_var(game, vn), "_w": w}


def door_hof(syms, vn, namer, rom, st: Path, label: str, tag: str) -> dict:
    """E5.run_pair's tail without a party swap: walk to the door mat, E3.exit_door (hooks,
    screenshot results/e7_{tag}_after_door.png); at the Hall of Fame, E4._run from the same
    state (results/e7_{tag}_{owned,rating,final}.png)."""
    rec: dict = {"state": label}
    e = open_emu()
    try:
        e.load_state(st)
        try:
            G.walk_to(e, E3.DOOR_X, E3.DOOR_Y, order="yx")
        except ActionTimeout as ex:
            rec["walk_error"] = str(ex)[:1500]
            return rec
        d = E3.exit_door(e, tag, prefix="e7")
        rec["door"] = {k: d[k] for k in ("map_changed_after_frames", "hooks", "final_wCurMap",
                                         "is_hall_of_fame", "key", "screenshot")}
    finally:
        e.close()
    if not rec["door"]["is_hall_of_fame"]:
        return rec
    e = open_emu()
    try:
        e.load_state(st)
        try:
            h = E4._run(e, "6a", tag, [], namer, rom, True, state=label, tag=f"e7_{tag}")
            rec["hof"] = E5.hof_summary(h)
        except ActionTimeout as ex:
            rec["hof_error"] = str(ex)[:1500]
    finally:
        e.close()
    return rec


def hof_row(r: dict | None) -> dict | None:
    if not r:
        return None
    h = r.get("hof") or {}
    return {"final_wCurMap": (r.get("door") or {}).get("final_wCurMap"),
            "hof_owned": h.get("owned"), "hof_seen": h.get("seen"),
            "has_error_word": h.get("has_error_word"), "rating_text": h.get("text_ptr_label"),
            "text_prompts": h.get("text_prompts"), "money": h.get("money_row10"),
            "final_rows_12_17": h.get("final_rows_12_17"),
            "error": "walk" if r.get("walk_error") else "hof" if r.get("hof_error") else None}


def bag_row(rt: dict) -> dict:
    t = rt.get("toss", {})
    return {"rows_before_swap": [{k: x[k] for k in ("index_from_top", "name_text", "qty_text",
                                                    "effective_id", "effective_qty",
                                                    "prompts_on_the_way")}
                                 for x in rt.get("rows_before_swap") or []],
            "prompts_while_scrolling": sum(len([p for p in x["prompts_on_the_way"]
                                                if p.startswith("prompt")])
                                           for x in rt.get("rows_before_swap") or []),
            "slots_after_swap": rt.get("slots_after_swap"), "toss_n": rt.get("n"),
            "tossable": t.get("tossable"), "refused_too_important": t.get("refused_too_important"),
            "chooser_text": (t.get("chooser_at_n") or {}).get("text"),
            "toss_game_diff_vars": [d["var"] for d in t.get("game_diff_vars", [])],
            "wLastMap_after": (rt.get("after_close") or {}).get("wLastMap"),
            "swap_error": rt.get("swap_error")}


# ---- one full route from a state ----------------------------------------------------------------
def one_visit_route(emu, syms, vn, namer, rom, name_buf: bytes, prefix: str, tag: str,
                    td: Path, label: str) -> dict:
    """From the overworld: open_party -> ONE_VISIT swaps -> close -> E6.bag_route -> door -> HoF."""
    rec: dict = {}
    w0 = wram(emu)
    G.open_party(emu)
    pv = party_visit(emu, syms, vn, ONE_VISIT, prefix)
    rec["party_visit"] = {k: v for k, v in pv.items() if not k.startswith("_")}
    if pv.get("error"):
        return rec
    ap = after_party(emu, syms, vn, w0)
    rec["after_party"] = {k: v for k, v in ap.items() if k != "_w"}
    rec["after_party_model"] = None   # filled by caller (needs the prediction)
    rec["_w_after_party"] = ap["_w"]
    rec["bag_route"] = E6.bag_route(emu, vn, name_buf, prefix, user_view=True, rows=ROWS)
    if "after_close" not in rec["bag_route"]:
        return rec
    st = td / f"{tag}_after_toss.state"
    emu.save_state(st)
    rec["_state"] = st
    rec["_w_after_toss"] = wram(emu)
    rec["door_hof"] = door_hof(syms, vn, namer, rom, st, label, tag)
    return rec


def model_vs(syms, vn, pred_img: bytes, got: bytes, base: bytes) -> dict:
    """Measured vs model WRAM outside E3's GAME_DIFF_EXCLUDE (+ switch temp buffer)."""
    mm = E5.model_mismatch(syms, vn, base, pred_img, got)
    return {"mismatch_except_wStatusFlags5": [m for m in mm if m["var"] != "wStatusFlags5"],
            "mismatch_wStatusFlags5": [m for m in mm if m["var"] == "wStatusFlags5"]}


# ---- Phase A ------------------------------------------------------------------------------------
def sim_one_visit(syms, vn, namer, rom, tag: str, name: bytes, td: Path) -> dict:
    prefix = f"e7_sim_{tag}"
    rec: dict = {"tag": tag, "simulation": True, "order": "one_visit", "name": name.hex(" "),
                 "name_text": decode(name), "first_char_item": E3.item_name(name[0])}
    emu = open_emu(START_STATE)
    try:
        rec["writes"] = [E4._w(emu, vn, N.W_RIVAL_NAME, buffer(name))]   # SIMULATION write
        img = wram(emu)
        rec["route"] = one_visit_route(emu, syms, vn, namer, rom, buffer(name), prefix, f"sim_{tag}",
                                       td, f"Phase A {tag}: states/{START_STATE}.state + rival "
                                           "write + one-visit party + bag (temporary state)")
    finally:
        emu.close()
    p = predict_name(syms, vn, _img5c(), name)
    rec["model_start_equals_measured_start"] = p["_img"] == img
    rt = rec["route"]
    if "_w_after_party" in rt:
        p2 = E5.predict_image(syms, E5.predict_image(syms, p["_img"], *ONE_VISIT[0]), *ONE_VISIT[1])
        rt["after_party_model"] = model_vs(syms, vn, p2, rt["_w_after_party"], p["_img"])
    if "_w_after_toss" in rt:
        rt["after_toss_model"] = model_vs(syms, vn, p["_one_final"], rt["_w_after_toss"], p["_img"])
        rec["_w_final"] = rt["_w_after_toss"]
    for k in [k for k in rt if k.startswith("_")]:
        rt.pop(k)
    return rec


_IMG5C: dict = {}


def _img5c() -> bytes:
    if "img" not in _IMG5C:
        e = open_emu(START_STATE)
        try:
            _IMG5C["img"] = wram(e)
        finally:
            e.close()
    return _IMG5C["img"]


def sim_e6_order(syms, vn, namer, rom, name: bytes, td: Path) -> dict:
    """Cross-check: state_5c + write -> (9, 8) -> close -> bag -> (3, 6) via E5.run_pair -> HoF."""
    tag = f"{PRIMARY}_e6order"
    prefix = f"e7_sim_{tag}"
    rec: dict = {"tag": tag, "simulation": True, "order": "e6", "name": name.hex(" "),
                 "name_text": decode(name)}
    st = td / f"{tag}_after_toss.state"
    emu = open_emu(START_STATE)
    try:
        rec["writes"] = [E4._w(emu, vn, N.W_RIVAL_NAME, buffer(name))]   # SIMULATION write
        w0 = wram(emu)
        G.open_party(emu)
        pv = party_visit(emu, syms, vn, (E6_FIRST,), prefix)
        rec["party_first"] = {k: v for k, v in pv.items() if not k.startswith("_")}
        if pv.get("error"):
            return rec
        ap = after_party(emu, syms, vn, w0)
        rec["after_first_party"] = {k: v for k, v in ap.items() if k != "_w"}
        rec["bag_route"] = E6.bag_route(emu, vn, buffer(name), prefix, user_view=False)
        if "after_close" in rec["bag_route"]:
            emu.save_state(st)
    finally:
        emu.close()
    if st.exists():
        e = open_emu()
        try:   # the final pre-door WRAM of this order (same inputs as run_pair's swap + close)
            e.load_state(st)
            G.open_party(e)
            G.swap_party(e, *E6_LAST)
            G.close_menus(e)
            wait_overworld(e)
            rec["_w_final"] = wram(e)
        finally:
            e.close()
        rec["party_run"] = E5.run_pair(syms, vn, namer, rom, "temporary", *E6_LAST, f"sim_{tag}",
                                       state_path=st, prefix="e7")
        rec["party_run"]["state"] = f"Phase A {tag} after toss (temporary state)"
    return rec


def cmd_sim() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    out: dict = {"simulation": True,
                 "method": f"load states/{START_STATE}.state; WRITE wRivalName = name + $50 + $00 "
                           "fill (11 bytes); open_party; swap_party(3, 6); swap_party(8, 9) (same "
                           "visit); close; open_bag; swap_items(22, 35); toss 9 at 35; close; "
                           "door; Hall of Fame",
                 "names": {}}
    with tempfile.TemporaryDirectory() as tds:
        td = Path(tds)
        for t, nm in NAMES.items():
            out["names"][t] = sim_one_visit(syms, vn, namer, rom, t, nm, td)
        out["e6_order_cross_check"] = sim_e6_order(syms, vn, namer, rom, NAMES[PRIMARY], td)
    x = out["e6_order_cross_check"]
    one, e6 = out["names"][PRIMARY].get("_w_final"), x.pop("_w_final", None)
    if one is not None and e6 is not None:
        game, excl = E3.split_diff(L.named_diff(syms, 0xC000, e6, one), vn)
        raw = [0xC000 + k for k in range(0x2000) if one[k] != e6[k]]
        tmp = syms.addr(L.W_SWITCH_TEMP)
        out["orders_measured"] = {
            "compared": "final pre-door WRAM: one visit (after toss + close) vs E6 order (after "
                        "(3, 6) + close), both from state_5c + the same rival write",
            "game_diff_vars": runs_by_var(game, vn), "excluded_summary": excl,
            "raw_diff_in_saved_data": ranges([a for a in raw if a in E5.SAVED_MAIN]),
            "raw_diff_in_switch_temp": ranges([a for a in raw if tmp <= a < tmp + N.PARTYMON_STRUCT_LENGTH]),
            "raw_diff_critical": sorted({c for a, c in E5.critical_addrs().items() if a in raw}),
            "owned": {"one_visit": E5.owned_of(one), "e6_order": E5.owned_of(e6)},
            "seen": {"one_visit": E5.seen_of(one), "e6_order": E5.seen_of(e6)},
            # off-tilemap party cursor addresses the E5 cursor rule writes (index 9 -> $C51C):
            # model predicts $ED (one visit, b = 9) vs $7F (E6 order, a = 9)
            "cursor_rule_addrs_final": {
                f"${ad:04X}": {"one_visit": f"0x{one[ad - 0xC000]:02X}",
                               "e6_order": f"0x{e6[ad - 0xC000]:02X}"}
                for ad in sorted({ad for pr in ONE_VISIT + (E6_FIRST, E6_LAST)
                                  for ad in E5.cursor_writes(syms, *pr)})}}
    for r in out["names"].values():
        r.pop("_w_final", None)
    out["summary"] = [sim_row(r) for r in out["names"].values()]
    out["e6_order_summary"] = {
        "after_first_party_owned": (x.get("after_first_party") or {}).get("facts", {}).get("owned"),
        "bag": bag_row(x.get("bag_route", {})),
        "party_run": E5.run_row(x["party_run"]) if "party_run" in x else None}
    write("e7_sim.json", out)
    return out


def sim_row(r: dict) -> dict:
    rt = r.get("route", {})
    pv = rt.get("party_visit", {})
    return {"tag": r["tag"], "name": r["name"], "name_text": r["name_text"],
            "party_steps": [{"pair": s["pair"], "first_pick": s["first_pick"],
                             "second_pick": s.get("second_pick"),
                             "after": s.get("after"),
                             "model_mismatch": len(s.get("model_mismatch_except_wStatusFlags5", []))}
                            for s in pv.get("steps", [])],
            "total_cursor_moves": pv.get("total_cursor_moves"),
            "after_party": (rt.get("after_party") or {}).get("facts"),
            "after_party_model_mismatch": len(((rt.get("after_party_model") or {})
                                               .get("mismatch_except_wStatusFlags5")) or []),
            "after_toss_model_mismatch": len(((rt.get("after_toss_model") or {})
                                              .get("mismatch_except_wStatusFlags5")) or []),
            "bag": bag_row(rt.get("bag_route", {})),
            "hof": hof_row(rt.get("door_hof"))}


# ---- Phase B ------------------------------------------------------------------------------------
def cmd_real() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    name = NAMES[PRIMARY]
    pre = "e7_real"
    out: dict = {"simulation": False, "name": name.hex(" "), "name_text": decode(name), "steps": {}}
    st_save, st_5c = STATES / f"{pre}_before_save.state", STATES / f"{pre}_state_5c.state"
    st_toss = STATES / f"{pre}_after_toss.state"
    e = open_emu(sram=bytes(N.SRAM_SIZE))
    try:
        G.delete_save(e)
        out["steps"]["boot_after_delete"] = G.boot_to_main_menu(e)
        G.set_text_speed_fast(e)
        nlog: list = []
        try:
            G.new_game(e, rival=name, naming_log=nlog)
        except ActionTimeout as ex:
            out["steps"]["new_game_error"] = str(ex)[:1500]
            out["steps"]["naming_log"] = nlog
            write("e7_real.json", out)
            return out
        out["steps"]["naming_log"] = nlog
        out["steps"]["after_new_game"] = {"wRivalName": e.read(N.W_RIVAL_NAME, 11).hex(" "),
                                          "wRivalName_text": decode(e.read(N.W_RIVAL_NAME, 11)),
                                          "brief_buffer": buffer(name).hex(" "),
                                          "equals_brief_buffer": e.read(N.W_RIVAL_NAME, 11) == buffer(name),
                                          "wPlayerName": decode(e.read(N.W_PLAYER_NAME, 11)),
                                          "wPlayerID": e.read("wPlayerID", 2).hex(" ")}
        G.goto_save_point(e)
        e.save_state(st_save)
    finally:
        e.close()
    tried, sram5c = [], None
    for off in [31] + [k for k in range(26, 41) if k != 31]:
        e = open_emu(f"{pre}_before_save")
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
        write("e7_real.json", out)
        return out
    out["steps"]["state_5c"] = E5.boot_continue_state(sram5c, st_5c)
    e = open_emu(f"{pre}_state_5c")
    try:
        img = wram(e)
        p = predict_name_from(syms, vn, img)
        with tempfile.TemporaryDirectory() as tds:
            r = one_visit_route(e, syms, vn, namer, rom, img[syms.addr(N.W_RIVAL_NAME) - 0xC000:
                                                            syms.addr(N.W_RIVAL_NAME) - 0xC000 + 11],
                                pre, "real", Path(tds), f"states/{st_toss.name}")
            if "_state" in r:
                Path(st_toss).write_bytes(Path(r["_state"]).read_bytes())
        if "_w_after_party" in r:
            r["after_party_model"] = model_vs(syms, vn, p["after_party_img"], r["_w_after_party"], img)
        if "_w_after_toss" in r:
            r["after_toss_model"] = model_vs(syms, vn, p["final_img"], r["_w_after_toss"], img)
        for k in [k for k in r if k.startswith("_")]:
            r.pop(k)
        out["prediction"] = p["facts"]
        out["route"] = r
    finally:
        e.close()
    out["summary"] = sim_row({"tag": "real", "name": out["name"], "name_text": out["name_text"],
                              "route": out["route"]})
    sim = OUT / "e7_sim.json"
    if sim.exists():
        out["vs_simulation"] = compare(json.loads(sim.read_text(encoding="utf-8")), out)
    out["states"] = {q.name: hashlib.sha1(q.read_bytes()).hexdigest()
                     for q in (st_save, st_5c, st_toss) if q.exists()}
    write("e7_real.json", out)
    return out


def predict_name_from(syms, vn, img: bytes) -> dict:
    """The one-visit prediction on the real state_5c WRAM (rival name as typed)."""
    p1 = E5.predict_image(syms, img, *ONE_VISIT[0])
    p2 = E5.predict_image(syms, p1, *ONE_VISIT[1])
    rv = syms.addr(N.W_RIVAL_NAME)
    n = img[rv - 0xC000 + 1] - HOF
    fin = E6.bag_model(p2, n, syms)
    return {"after_party_img": p2, "final_img": fin,
            "facts": {"start": image_facts(syms, img), "after_party": image_facts(syms, p2),
                      "final": image_facts(syms, fin), "toss_n": n}}


def compare(sim: dict, real: dict) -> dict:
    s = sim["names"][PRIMARY]["route"]
    r = real["route"]

    def pick(rt):
        b = rt.get("bag_route", {})
        return {"party_after": [s2.get("after") for s2 in rt["party_visit"]["steps"]],
                "party_moves": [(s2["first_pick"]["moves"], (s2.get("second_pick") or {}).get("moves"))
                                for s2 in rt["party_visit"]["steps"]],
                "after_party_facts": {k: v for k, v in rt["after_party"]["facts"].items()
                                      if k != "wRivalName"},
                "slots_after_swap": b.get("slots_after_swap"),
                "swap_game_diff": [(d["addr"], d["before"], d["after"]) for d in b["swap"]["game_diff"]],
                "toss_game_diff": [(d["addr"], d["before"], d["after"]) for d in b["toss"]["game_diff"]],
                "rows_before_swap": [(x["index_from_top"], x["name_text"], x["qty_text"],
                                      x["prompts_on_the_way"]) for x in b.get("rows_before_swap", [])],
                "chooser_text": (b["toss"].get("chooser_at_n") or {}).get("text"),
                "after_close_wLastMap": b["after_close"]["wLastMap"],
                "after_close_wRivalName": b["after_close"]["wRivalName"],
                "hof": hof_row(rt.get("door_hof"))}
    try:
        a, b = pick(s), pick(r)
    except (KeyError, TypeError) as ex:   # a run stopped early: nothing to compare field by field
        return {"error": f"incomplete run: {ex!r}"}
    return {"sim": a, "real": b, "equal": {k: a[k] == b[k] for k in a}}


# ---- user view ----------------------------------------------------------------------------------
def user_view() -> dict:
    sim = json.loads((OUT / "e7_sim.json").read_text(encoding="utf-8"))
    real = json.loads((OUT / "e7_real.json").read_text(encoding="utf-8"))

    def party(rt):
        out = []
        for s in rt["party_visit"]["steps"]:
            tr = s.get("trace", {})
            out.append({"pair": s["pair"], "mons_1based": s["mons_1based"],
                        "first_pick": s["first_pick"] | {k: tr.get("at_first", {}).get(k) for k in
                                                         ("wCurrentMenuItem", "cursor_on_screen",
                                                          "screenshot")},
                        "second_pick": s.get("second_pick", {}) | {k: tr.get("at_second", {}).get(k) for k in
                                                                    ("cursor_on_screen", "screenshot")},
                        "submenu_screenshot": tr.get("submenu", {}).get("screenshot"),
                        "after": s.get("after"),
                        "after_screenshot": tr.get("after", {}).get("screenshot")})
        return out

    def bag(rt):
        b = rt["bag_route"]
        t = b.get("toss", {})
        return {"rows_before_swap": b.get("rows_before_swap"),
                "swap": {"select_on_index": SRC, "then_select_on_index": DST,
                         "screen_after": b.get("swap_screen"), "screenshot": b.get("swap_screenshot")},
                "rows_after_swap": b.get("rows_after_swap"),
                "toss": {"index": DST, "n": b.get("n"), "chooser_at_n": t.get("chooser_at_n"),
                         "chooser_view": b.get("chooser_view"),
                         "threw_away_screen": t.get("threw_away_screen"),
                         "prompts": t.get("prompt_log"), "screenshot_after": b.get("toss_screenshot")}}
    p = sim["names"][PRIMARY]["route"]
    r = real["route"]
    return {"note": "decoded with mem.text (· = tile outside the charmap). Conventions: bag "
                    "`index_from_top` is 0-based from the top of the list (`row_1based` = index + 1, "
                    "what a player counts); party `pair` is 0-based (`mons_1based` = slot + 1), "
                    "cursor `moves` are presses of down/up from `cursor_started_at` (0-based "
                    "wCurrentMenuItem); naming screen `row` is 1-5 (1 = top letter row) and "
                    "`column` is 0-based (column + 1 = 1-based)",
            "phase_a_primary": {"name": sim["names"][PRIMARY]["name_text"], "party_visit": party(p),
                                "bag": bag(p), "hof_final_rows_12_17":
                                    (hof_row(p.get("door_hof")) or {}).get("final_rows_12_17"),
                                "hof_text_prompts": (hof_row(p.get("door_hof")) or {}).get("text_prompts"),
                                "hof_money_row10": (hof_row(p.get("door_hof")) or {}).get("money")},
            "phase_b": {"naming_screen": real["steps"].get("naming_log"),
                        "wRivalName_after_new_game": real["steps"].get("after_new_game"),
                        "party_visit": party(r), "bag": bag(r),
                        "hof_final_rows_12_17": (hof_row(r.get("door_hof")) or {}).get("final_rows_12_17"),
                        "hof_text_prompts": (hof_row(r.get("door_hof")) or {}).get("text_prompts"),
                        "hof_money_row10": (hof_row(r.get("door_hof")) or {}).get("money")}}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["predict", "sim", "real", "view", "all"])
    a = ap.parse_args()
    todo = ["predict", "sim", "real", "view"] if a.what == "all" else [a.what]
    tp = OUT / "e7_timings.json"
    t = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    for w in todo:
        t0 = time.time()
        if w == "predict":
            r = cmd_predict()
            print("predict", json.dumps({k: {"one": v["one_visit"]["after_party"],
                                             "one_final": v["one_visit"]["final"],
                                             "e6_final": v["e6_order"]["final"],
                                             "differ": v["orders_differ_at"],
                                             "outside": v["orders_differ_outside_expected"],
                                             "crit": v["orders_differ_critical"],
                                             "one_crit": v["one_visit_changed_critical"]}
                                         for k, v in r["names"].items()}, ensure_ascii=False)[:6000])
        elif w == "sim":
            r = cmd_sim()
            print("sim", json.dumps({"summary": r["summary"], "e6": r["e6_order_summary"]},
                                    ensure_ascii=False, default=str)[:8000])
        elif w == "real":
            r = cmd_real()
            print("real", json.dumps({"summary": r.get("summary"),
                                      "vs": (r.get("vs_simulation") or {}).get("equal"),
                                      "steps": {k: v for k, v in r["steps"].items() if k in
                                                ("save_cut", "after_new_game", "new_game_error")}},
                                     ensure_ascii=False, default=str)[:6000])
        else:
            write("e7_user_view.json", user_view())
        t[w] = round(time.time() - t0, 1)
        tp.write_text(json.dumps(t, indent=2), encoding="utf-8")   # wall clock: not evidence


if __name__ == "__main__":
    main()
