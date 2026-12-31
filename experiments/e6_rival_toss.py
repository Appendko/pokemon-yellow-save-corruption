"""E6: rival-name toss route. Phase A = SIMULATION (labeled memory writes), Phase B = real run.

Usage:
  python experiments/e6_rival_toss.py sim    # results/e6_sim.json, e6_sim_*.png
  python experiments/e6_rival_toss.py real   # results/e6_real.json, e6_real_*.png, states/e6_real_*.state
  python experiments/e6_rival_toss.py view   # results/e6_user_view.json (reads e6_sim.json, e6_real.json)
  python experiments/e6_rival_toss.py all    # sim, real, view in this order

Route (FINDINGS 「E6 前置分析」): bag list index 22 = (wRivalName+0 id, +1 qty) ($D349/$D34A),
index 35 = (wXBlockCoord, wLastMap) ($D363/$D364). swap_items(22, 35) puts name[0] as the id and
name[1] as the qty on wLastMap; tossing N = qty - 0x76 leaves wLastMap = 0x76 (HALL_OF_FAME).
Then a party SWITCH makes Owned < 152 (E4/E5) before walking out of the door.

Phase A starts from the committed states/after_swap_6a.state (E2: state_5c + swap_party(9, 8),
menu closed) and WRITES wRivalName+0..+6 (the `writes` field has before/after bytes) -- no
naming screen. Phase B is a real new game: delete save -> new_game with the name typed on the
naming screen (actions.game.type_name) -> E1 save cut -> CONTINUE -> swap_party(9, 8) -> bag swap
-> toss -> party swap -> door -> Hall of Fame. Committed states are only read.

Party pairs (a, b) = actions.game.swap_party(a, b) (0-based, a picked first), as E5.
Names: `var` = e2_memmap.VarNames; `game_diff` = E3's GAME_DIFF_EXCLUDE rule.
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
from actions.core import ActionTimeout, menu_tap, select_menu_item, wait_menu_polling, wait_overworld, wait_until
from emu.pyboy_backend import open_emu, symbols
from experiments import e3_routes as E3
from experiments import e4_hof as E4
from experiments import e5_owned as E5
from experiments.e2_memmap import VarNames, runs_by_var
from mem import layouts as L
from mem import names as N
from mem.layouts import bag_slot_addr, named_diff, popcount
from mem.text import decode

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
START_STATE = "after_swap_6a"
HOF = N.MAP_HALL_OF_FAME
SRC, DST = 22, 35          # bag list indices: name[0..1] and (wXBlockCoord, wLastMap)
NEIGHBOURS = (20, 21, 22, 23, 24, 33, 34, 35, 36, 37)
FILLER = bytes([0x81, 0x8B, 0x94, 0x84, 0x50])   # "BLUE@": ids $81/$94/$50 at index 23-24
FIRST = {"q": (0xE6, "?"), "male": (0xEF, "♂"), "pk": (0xE1, "<PK>"), "times": (0xF1, "×")}
SECOND = {"sp": (0x7F, "space"), "A": (0x80, "A")}
PRIMARY = "q_sp"            # "? BLUE": TM30 x127, toss 9 (the brief's preference)
E5_PAIRS = ((1, 9), (3, 6), (3, 7), (7, 14))   # E5's measured-good pairs (6b)
RIVAL = E5.RIVAL
OWNED = E5.OWNED


def names() -> dict[str, bytes]:
    return {f"{f}_{s}": bytes([FIRST[f][0], SECOND[s][0]]) + FILLER
            for f in FIRST for s in SECOND}


def toss_n(name: bytes) -> int:
    return name[1] - HOF


def write(name: str, obj) -> None:
    (OUT / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=sorted),
                            encoding="utf-8")


def wram(emu) -> bytes:
    return E5.wram(emu)


def gdiff(emu, vn, before: bytes, after: bytes) -> dict:
    game, excl = E3.split_diff(named_diff(emu.symbols, 0xC000, before, after), vn)
    return {"game_diff_vars": runs_by_var(game, vn), "game_diff": game,
            "excluded_summary": excl}


def shot(emu, name: str) -> str:
    emu.screenshot(OUT / name)
    return f"results/{name}"


def slot_info(emu, i: int) -> dict:
    a, q = bag_slot_addr(emu.symbols, i)
    return {"index": i, "id_addr": f"${a:04X}", "id": f"0x{emu.u8(a):02X}",
            "qty_addr": f"${q:04X}", "qty": emu.u8(q)}


def key(emu) -> dict:
    return E3.key_vars(emu) | {"wRivalName": emu.read(N.W_RIVAL_NAME, 11).hex(" "),
                               "wPlayerMoney": emu.read(N.W_PLAYER_MONEY, 3).hex(" ")}


# ---- user view ---------------------------------------------------------------------------
def look_rows(emu, vn, prefix: str, indices=NEIGHBOURS) -> list[dict]:
    """Cursor to each index in turn; the row as drawn (name/qty text and tiles), the window,
    any text prompts answered on the way, and a screenshot at the source/target rows."""
    out = []
    for i in indices:
        log = G.scroll_bag_to(emu, i)
        rows = E3.window_rows(emu, vn)
        cur = next(r for r in rows if r["display_slot"] == i)
        e = {"index_from_top": i, "row_1based": i + 1, "name_text": cur["name_text"],
             "qty_text": cur["qty_text"], "name_tiles": cur["name_tiles"],
             "qty_tiles": cur["qty_tiles"], "effective_id": cur["effective_id"],
             "effective_qty": cur["effective_qty"], "effective_qty_var": cur["effective_qty_var"],
             "window": [{"index": r["display_slot"], "name_text": r["name_text"],
                         "qty_text": r["qty_text"]} for r in rows],
             "prompts_on_the_way": log}
        if i in (SRC, DST):
            e["screenshot"] = shot(emu, f"{prefix}_row{i:03d}.png")
        out.append(e)
    return out


def toss_with_view(emu, slot: int, n: int, prefix: str) -> dict:
    """E3.toss_traced's record (same fields; PyBoy allows one hook per address, so the chooser
    hook is reimplemented here). The chooser screenshot comes from chooser_view (the LCD lags
    the tilemap, and toss confirms right after reaching n)."""
    syms = emu.symbols
    sym = syms[E3.QTY_CHOOSER_LOOP]
    chooser: dict = {}

    def cb():
        if emu.u8(N.W_ITEM_QUANTITY) != n:
            return
        if "tiles" not in chooser:
            tl = E3._tiles(emu, 10, 15, 19)
            chooser.update({"wItemQuantity": n, "wMaxItemQuantity": emu.u8(N.W_MAX_ITEM_QUANTITY),
                            "tiles_15_10": tl.hex(" "), "text": E3._text(tl), "tiles": True})
    ea, eq = bag_slot_addr(syms, slot)
    t = {"list_index": slot, "id_addr": f"${ea:04X}", "qty_addr": f"${eq:04X}",
         "id_before": f"0x{emu.u8(ea):02X}", "qty_before": emu.u8(eq), "toss": n}
    plog: list[str] = []
    emu.add_exec_hook(sym.bank, sym.addr, cb)
    try:
        t["threw_away_screen"] = G.toss(emu, slot, n, log=plog)
    except ActionTimeout as ex:
        t["error"] = str(ex)[:1500]
    finally:
        emu.remove_exec_hook(sym.bank, sym.addr)
    chooser.pop("tiles", None)
    t["chooser_at_n"] = chooser or None
    t["prompt_log"] = plog
    t["id_after"] = f"0x{emu.u8(ea):02X}"
    t["qty_after"] = emu.u8(eq)
    t["tossable"] = "error" not in t
    t["refused_too_important"] = "too important" in t.get("error", "")
    return t


def chooser_view(state: Path, slot: int, n: int, prefix: str) -> dict:
    """VIEW-ONLY replay from the state saved just before the toss: open the quantity chooser
    for `slot` with the same poll-gated presses as actions.game.toss, set n, wait 30 frames
    (the LCD catches up with the tilemap), screenshot, then back out with B. Nothing here
    feeds the route."""
    e = open_emu()
    try:
        e.load_state(state)
        G.scroll_bag_to(e, slot)
        menu_tap(e, "a")
        select_menu_item(e, "TOSS")
        wait_until(e, lambda: G._qty_chooser_open(e), max_frames=300)
        wait_menu_polling(e)
        presses = 0
        while e.u8(N.W_ITEM_QUANTITY) != n and presses < 256:
            menu_tap(e, "up")
            presses += 1
        e.step(30)
        return {"replay": "view only, from the state just before the toss", "up_presses": presses,
                "wItemQuantity": e.u8(N.W_ITEM_QUANTITY), "screen": e.screen_text(),
                "screenshot": shot(e, f"{prefix}_chooser.png")}
    finally:
        e.close()


def swap_party_traced(emu, a: int, b: int, prefix: str) -> dict:
    """actions.game.swap_party(a, b) with the same calls, plus the screen at each stage
    (party menu cursor on a, the STATS/SWITCH menu, cursor on b, after the swap)."""
    out = {"pair": [a, b], "mons_1based": [a + 1, b + 1], "cursor_moves_to_first": a}
    G._menu_to(emu, a)
    out["at_first"] = {"wCurrentMenuItem": emu.u8(N.W_CURRENT_MENU_ITEM),
                       "cursor_addr": f"${L.party_cursor_addr(emu.symbols, a):04X}",
                       "cursor_on_screen": a < 9, "screen": emu.screen_text(),
                       "screenshot": shot(emu, f"{prefix}_party_first.png")}
    menu_tap(emu, "a")
    select_menu_item(emu, "SWITCH", confirm=False)
    out["submenu"] = {"screen": emu.screen_text(), "screenshot": shot(emu, f"{prefix}_party_submenu.png")}
    menu_tap(emu, "a")
    wait_until(emu, lambda: emu.has_text("Move"), max_frames=300)
    wait_menu_polling(emu)
    start = emu.u8(N.W_CURRENT_MENU_ITEM)
    G._menu_to(emu, b)
    out["at_second"] = {"cursor_started_at": start, "moves": abs(b - start),
                        "direction": "down" if b > start else "up",
                        "cursor_on_screen": b < 9, "screen": emu.screen_text(),
                        "screenshot": shot(emu, f"{prefix}_party_second.png")}
    menu_tap(emu, "a")
    wait_until(emu, lambda: emu.has_text("Choose"), max_frames=300)
    wait_menu_polling(emu)
    out["after"] = {"screen": emu.screen_text(), "screenshot": shot(emu, f"{prefix}_party_after.png")}
    return out


# ---- bag route (shared by Phase A and B) -------------------------------------------------
def bag_route(emu, vn, name: bytes, prefix: str, user_view: bool, rows=NEIGHBOURS) -> dict:
    """Overworld -> open_bag -> [look at `rows`] -> swap_items(22, 35) -> toss N at 35 -> close."""
    rec: dict = {"n": toss_n(name)}
    w0 = wram(emu)
    G.open_bag(emu)
    rec["slots_before"] = [slot_info(emu, i) for i in (SRC, DST)]
    if user_view:
        rec["rows_before_swap"] = look_rows(emu, vn, f"{prefix}_before", rows)
    w1 = wram(emu)
    try:
        G.swap_items(emu, SRC, DST)
    except ActionTimeout as ex:
        rec["swap_error"] = str(ex)[:1500]
        rec["swap_error_screenshot"] = shot(emu, f"{prefix}_swap_error.png")
        return rec
    w2 = wram(emu)
    rec["slots_after_swap"] = [slot_info(emu, i) for i in (SRC, DST)]
    rec["swap"] = gdiff(emu, vn, w1, w2)
    rec["swap_screen"] = emu.screen_text()
    rec["swap_screenshot"] = shot(emu, f"{prefix}_after_swap.png")
    if user_view:
        rec["rows_after_swap"] = look_rows(emu, vn, f"{prefix}_after", (SRC, DST))
    w3 = wram(emu)
    if user_view:
        with tempfile.TemporaryDirectory() as td:
            st = Path(td) / "before_toss.state"
            emu.save_state(st)
            rec["chooser_view"] = chooser_view(st, DST, rec["n"], prefix)
    t = toss_with_view(emu, DST, rec["n"], prefix)
    w4 = wram(emu)
    rec["toss"] = t | gdiff(emu, vn, w3, w4)
    rec["toss_screenshot"] = shot(emu, f"{prefix}_after_toss.png")
    if not t["tossable"]:
        rec["refused_screen"] = emu.screen_text()
        return rec
    G.close_menus(emu)
    wait_overworld(emu)
    w5 = wram(emu)
    rec["after_close"] = key(emu) | {"owned": E5.owned_of(w5), "seen": E5.seen_of(w5)}
    rec["route_diff"] = gdiff(emu, vn, w0, w5)
    return rec


# ---- predictions ----------------------------------------------------------------------------
def bag_model(img: bytes, n: int, syms) -> bytes:
    """swap_items(22, 35) then toss n at 35 on a WRAM image (E3: only these 4 bytes / 1 byte)."""
    m = bytearray(img)
    (a1, q1), (a2, q2) = bag_slot_addr(syms, SRC), bag_slot_addr(syms, DST)
    for x, y in ((a1, a2), (q1, q2)):
        m[x - 0xC000], m[y - 0xC000] = m[y - 0xC000], m[x - 0xC000]
    m[q2 - 0xC000] = (m[q2 - 0xC000] - n) % 256
    return bytes(m)


BAG_LIST_BYTES = range(0xD31C, 0xD365)   # wNumBagItems .. index 35's qty (wLastMap)


def predict_pairs(syms, vn, img_after_toss: bytes, img_before_bag: bytes, n: int) -> dict:
    """Party pairs for the 6a context. 'after' = party swap after the bag route (assessed on
    the post-toss image, as E5); 'before' = party swap before the bag route: the pair must
    leave wNumBagItems and list indices 0..35 untouched, and the final image is compared
    with the 'after' order."""
    crit = E5.critical_addrs()
    rows = {}
    for a in E5.FIRST_SLOTS:
        for b in range(255):
            if b != a:
                for p in ((a, b), (b, a)):
                    rows[p] = E5.assess(syms, vn, img_after_toss, p[0], p[1], crit)
    for p in E5_PAIRS:
        rows.setdefault(p, E5.assess(syms, vn, img_after_toss, p[0], p[1], crit))
    safe = sorted((r for r in rows.values() if E5.is_safe(r)), key=E5.rank_key)

    def order_check(a, b):
        sw = E5.predict_image(syms, img_before_bag, a, b)
        touched_bag = sorted({vn.base(x) for x in BAG_LIST_BYTES
                              if sw[x - 0xC000] != img_before_bag[x - 0xC000]})
        # both orders modeled from the same pre-bag image (switch model + bag model)
        before_final = bag_model(sw, n, syms)
        after_final = E5.predict_image(syms, bag_model(img_before_bag, n, syms), a, b)
        diff = [f"${0xC000 + k:04X}" for k in range(0x2000) if before_final[k] != after_final[k]]
        return {"before_order_touches_bag_list": touched_bag,
                "final_images_equal": not diff, "final_image_diff": diff[:40]}
    e5p = []
    for a, b in E5_PAIRS:
        r = rows[(a, b)]
        e5p.append(r | {"safe": E5.is_safe(r)} | order_check(a, b))
    top = []
    seen = {tuple(sorted(p)) for p in E5_PAIRS}
    for r in safe:
        u = tuple(sorted((r["a"], r["b"])))
        if u not in seen:
            seen.add(u)
            top.append(r | order_check(r["a"], r["b"]))
        if len(top) == 3:
            break
    rival = sorted((r for r in rows.values() if r.get("owned_from_rival_name") and E5.is_safe(r)),
                   key=E5.rank_key)[:5]
    lower = [r for r in rows.values() if "unmodeled" not in r and r["owned"] < 152]
    return {"counts": {"pairs": len(rows), "owned_lt_152": len(lower), "safe": len(safe)},
            "e5_pairs": e5p, "top_safe_new": top,
            "rival_sourced_safe": [r | order_check(r["a"], r["b"]) for r in rival],
            "safe_ranked": safe[:20]}


def _rival_max_bits(offs) -> int:
    """Most set bits rival offsets `offs` can carry for a naming-screen name of length L (best
    L): char (offset < L) <= 7, terminator $50 = 2, residue (offset > L) <= 8."""
    return max(sum(7 if o < ln else 2 if o == ln else 8 for o in offs) for ln in range(1, 8))


def owned_bound(syms, vn, img=None) -> dict:
    """Upper bound of Owned when Owned bytes come from a naming-screen rival name: for every
    pair (a, b) in 0..254 whose fields cover both wPokedexOwned and wRivalName (directly or via
    echo), the rival offsets that land in Owned (E5.provenance). For a name of length L (1-7):
    offset < L is a keyboard char (<= 7 bits, loses >= 1), offset L is the terminator $50
    (2 bits, loses 6), offset > L is wStringBuffer residue (counted as $FF). Every other Owned
    byte is counted as $FF. max_owned = 152 - min over L of the loss."""
    def covers(i, tgt):
        for r in L.party_slot_ranges(syms, i).values():
            for lo in (r.start, r.start - 0x2000 if r.start >= 0xE000 else None):
                if lo is not None and lo < tgt.stop and lo + len(r) > tgt.start:
                    return True
        return False
    own = [i for i in range(255) if covers(i, OWNED)]
    riv = [i for i in range(255) if covers(i, RIVAL)]
    best, worst_case, n_pairs, sets, context = None, None, 0, {}, []
    for a in range(255):
        for b in range(255):
            if a == b or not ((a in own or b in own) and (a in riv or b in riv)):
                continue
            src = E5.provenance(syms, a, b)
            offs = tuple(sorted(s - RIVAL.start for s in src if s is not None and s in RIVAL))
            if not offs:
                continue
            n_pairs += 1
            loss = min(sum(1 if o < ln else 6 if o == ln else 0 for o in offs) for ln in range(1, 8))
            sets.setdefault(offs, []).append([a, b])
            if img is not None:
                after = E5.predict_image(syms, img, a, b)
                other = sum(bin(after[ad - 0xC000]).count("1") for ad, sr in zip(OWNED, src)
                            if sr is None or sr not in RIVAL)
                r = E5.assess(syms, vn, img, a, b, E5.critical_addrs())
                context.append({"pair": [a, b], "rival_offsets_in_owned": list(offs),
                                "owned_bits_from_other_sources": other,
                                "max_owned_with_any_name": other + _rival_max_bits(offs),
                                "safe": E5.is_safe(r), "critical_changed": len(r["critical_changed"]),
                                "echo_ram": r["echo_ram"]})
            if best is None or 152 - loss > best:
                best, worst_case = 152 - loss, {"pair": [a, b], "rival_offsets_in_owned": list(offs)}
    return {"rule": "generic: every Owned byte not from wRivalName counted as $FF; per L: char "
                    "loses >= 1 bit, terminator loses 6, residue (offset > L) loses 0",
            "context_rule": "context (img = states/after_swap_6a.state before the bag route): Owned "
                            "bytes not from wRivalName = the SWITCH model's bytes; rival bytes at "
                            "their best (char 7 bits, terminator 2, residue 8)",
            "pairs_with_rival_bytes_in_owned": n_pairs,
            "max_owned_upper_bound": best, "attained_by": worst_case,
            "min_rival_bytes_in_owned": min(len(k) for k in sets),
            "offset_sets": [{"rival_offsets": list(k), "pairs": len(v), "example": v[0]}
                            for k, v in sorted(sets.items(), key=lambda kv: (len(kv[0]), kv[0]))][:40],
            "context": sorted(context, key=lambda c: -c["max_owned_with_any_name"]),
            "context_max_owned": max((c["max_owned_with_any_name"] for c in context), default=None),
            "context_max_owned_safe": max((c["max_owned_with_any_name"] for c in context
                                           if c["safe"]), default=None)}


# ---- Phase A -----------------------------------------------------------------------------------
def sim_name(syms, vn, tag: str, name: bytes, td: Path) -> dict:
    prefix = f"e6_sim_{tag}"
    emu = open_emu(START_STATE)
    rec: dict = {"tag": tag, "simulation": True, "name": name.hex(" "),
                 "name_text": decode(name), "first_char_item": E3.item_name(name[0])}
    try:
        rec["writes"] = [E4._w(emu, vn, N.W_RIVAL_NAME, name)]
        rec["wRivalName_after_write"] = emu.read(N.W_RIVAL_NAME, 11).hex(" ")
        img_before_bag = wram(emu)
        rec["route"] = bag_route(emu, vn, name, prefix, user_view=(tag == PRIMARY))
        if "after_close" in rec["route"]:
            st = td / f"{tag}_after_toss.state"
            emu.save_state(st)
            rec["_state"] = str(st)
            rec["_img_before_bag"] = img_before_bag
            rec["_img_after_toss"] = wram(emu)
    finally:
        emu.close()
    return rec


def run_pair(syms, vn, namer, rom, label: str, a: int, b: int, tag: str, state_path: Path) -> dict:
    """E5.run_pair from a state file, screenshots results/e6_{tag}_*; `state` = label (the
    Phase A post-toss states are temporary files, not committed checkpoints)."""
    r = E5.run_pair(syms, vn, namer, rom, label, a, b, tag, state_path=state_path, prefix="e6")
    r["state"] = label
    return r


def control_run(namer, rom, state: Path, tag: str) -> dict:
    e = open_emu()
    try:
        e.load_state(state)
        h = E4._run(e, "6a", "control", [], namer, rom, True,
                    state=f"Phase A {tag} after toss, no party swap", tag=f"e6_sim_{tag}_control")
        return E5.hof_summary(h)
    finally:
        e.close()


def cmd_sim() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    out: dict = {"simulation": True,
                 "method": f"load states/{START_STATE}.state; WRITE wRivalName+0..+6 = name "
                           "(7 bytes; +7..+10 kept); open_bag; swap_items(22, 35); toss N = "
                           "qty - 0x76 at 35; close; then party swap / door / Hall of Fame",
                 "filler": FILLER.hex(" "), "names": {}}
    e = open_emu(START_STATE)
    try:
        out["owned_bound"] = owned_bound(syms, vn, wram(e))
    finally:
        e.close()
    with tempfile.TemporaryDirectory() as tds:
        td = Path(tds)
        runs = {t: sim_name(syms, vn, t, nm, td) for t, nm in names().items()}
        prim = runs[PRIMARY]
        if "_state" not in prim:
            raise SystemExit(f"primary name {PRIMARY} did not complete the bag route")
        pred = predict_pairs(syms, vn, prim["_img_after_toss"], prim["_img_before_bag"],
                             prim["route"]["n"])
        out["prediction_primary"] = pred
        measure = [("e5_pair", (r["a"], r["b"])) for r in pred["e5_pairs"] if r["safe"]]
        measure += [("top_safe", (r["a"], r["b"])) for r in pred["top_safe_new"]]
        if pred["rival_sourced_safe"]:
            p = (pred["rival_sourced_safe"][0]["a"], pred["rival_sourced_safe"][0]["b"])
            if p not in [x for _, x in measure]:
                measure.append(("rival_sourced", p))
        out["measured_pairs"] = [[k, list(p)] for k, p in measure]
        st = Path(prim["_state"])
        prim["party_runs"] = [{"kind": k} | run_pair(
            syms, vn, namer, rom, f"Phase A {PRIMARY} after toss (temporary state)", a, b,
            f"sim_{PRIMARY}_{a}_{b}", st) for k, (a, b) in measure]
        prim["control_no_party_swap"] = control_run(namer, rom, st, PRIMARY)
        chosen = choose_pair(prim["party_runs"])
        out["chosen_pair"] = chosen
        if chosen is not None:
            out["order_measured"] = order_measured(syms, vn, names()[PRIMARY], *chosen, st)
        # the chosen pair for every other name that tossed
        for t, r in runs.items():
            if t == PRIMARY or "_state" not in r or chosen is None:
                continue
            a, b = chosen
            img = r["_img_after_toss"]
            r["prediction_chosen"] = E5.assess(syms, vn, img, a, b, E5.critical_addrs())
            r["party_run"] = run_pair(syms, vn, namer, rom, f"Phase A {t} after toss (temporary state)",
                                      a, b, f"sim_{t}_{a}_{b}", Path(r["_state"]))
        for r in runs.values():
            for k in ("_state", "_img_before_bag", "_img_after_toss"):
                r.pop(k, None)
    out["names"] = runs
    out["summary"] = [sim_row(r) for r in runs.values()]
    out["party_summary"] = [E5.run_row(r) for r in prim.get("party_runs", [])]
    write("e6_sim.json", out)
    return out


def order_measured(syms, vn, name: bytes, a: int, b: int, post_toss: Path) -> dict:
    """Measured both orders for one pair: 'after' = post-toss state -> open_party -> swap ->
    close; 'before' = after_swap_6a + the same name write -> open_party -> swap -> close ->
    bag route. Final WRAM compared outside E3's GAME_DIFF_EXCLUDE."""
    imgs = {}
    e = open_emu()
    try:
        e.load_state(post_toss)
        G.open_party(e)
        G.swap_party(e, a, b)
        G.close_menus(e)
        wait_overworld(e)
        imgs["after"] = wram(e)
    finally:
        e.close()
    e = open_emu(START_STATE)
    try:
        writes = [E4._w(e, vn, N.W_RIVAL_NAME, name)]   # SIMULATION write, as sim_name
        G.open_party(e)
        G.swap_party(e, a, b)
        G.close_menus(e)
        wait_overworld(e)
        rt = bag_route(e, vn, name, f"e6_sim_order_{a}_{b}", user_view=False)
        imgs["before"] = wram(e)
    finally:
        e.close()
    game, _ = E3.split_diff(named_diff(syms, 0xC000, imgs["after"], imgs["before"]), vn)
    return {"pair": [a, b], "simulation": True, "writes_before_order": writes,
            "before_order_route": {k: rt.get(k) for k in ("slots_after_swap", "after_close")}
            | {"toss_tossable": rt.get("toss", {}).get("tossable")},
            "owned": {k: E5.owned_of(v) for k, v in imgs.items()},
            "game_diff_after_vs_before": game}


def choose_pair(party_runs: list[dict]):
    """First measured pair (in measuring order: E5 pairs, then new safe pairs) whose run
    reached the Hall of Fame with Owned < 152 and no 'error'."""
    for r in party_runs:
        h = r.get("hof") or {}
        if h.get("owned") is not None and h["owned"] < 152 and h.get("has_error_word") is False:
            return r["pair"]
    return None


def sim_row(r: dict) -> dict:
    rt = r.get("route", {})
    t = rt.get("toss", {})
    pr = r.get("party_run") or next((x for x in r.get("party_runs", [])), None) or {}
    return {"tag": r["tag"], "name": r["name"], "name_text": r["name_text"],
            "slot35_after_swap": (rt.get("slots_after_swap") or [None, None])[1],
            "toss_n": rt.get("n"), "tossable": t.get("tossable"),
            "refused_too_important": t.get("refused_too_important"),
            "chooser_text": (t.get("chooser_at_n") or {}).get("text"),
            "wLastMap_after": (rt.get("after_close") or {}).get("wLastMap"),
            "toss_game_diff_vars": [d["var"] for d in t.get("game_diff_vars", [])],
            "swap_error": rt.get("swap_error"),
            "party_run": E5.run_row(pr) if pr else None}


# ---- Phase B -----------------------------------------------------------------------------------
REAL_TAG = PRIMARY


def cmd_real() -> dict:
    syms = symbols()
    vn = VarNames(syms)
    namer = E4.Namer(syms, vn)
    rom = E4.rom_bytes()
    name = names()[REAL_TAG]
    sim = json.loads((OUT / "e6_sim.json").read_text(encoding="utf-8"))
    pair = sim.get("chosen_pair")
    if pair is None:
        raise SystemExit("Phase A chose no party pair; Phase B needs one")
    a, b = pair
    pre = "e6_real"
    out: dict = {"simulation": False, "name": name.hex(" "), "name_text": decode(name),
                 "pair": pair, "steps": {}}
    st_save, st_5c = STATES / f"{pre}_before_save.state", STATES / f"{pre}_state_5c.state"
    st_toss = STATES / f"{pre}_after_toss.state"
    e = open_emu(sram=bytes(N.SRAM_SIZE))
    try:
        G.delete_save(e)
        out["steps"]["boot_after_delete"] = G.boot_to_main_menu(e)
        G.set_text_speed_fast(e)
        nlog: list = []
        try:
            G.new_game(e, rival=name[:name.index(0x50)], naming_log=nlog)  # typed chars only
        except ActionTimeout as ex:
            out["steps"]["new_game_error"] = str(ex)[:1500]
            out["steps"]["naming_log"] = nlog
            write("e6_real.json", out)
            return out
        out["steps"]["naming_log"] = nlog
        out["steps"]["after_new_game"] = {"wRivalName": e.read(N.W_RIVAL_NAME, 11).hex(" "),
                                          "wRivalName_text": decode(e.read(N.W_RIVAL_NAME, 11)),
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
        write("e6_real.json", out)
        return out
    out["steps"]["state_5c"] = E5.boot_continue_state(sram5c, st_5c)
    e = open_emu(f"{pre}_state_5c")
    try:
        G.open_party(e)
        out["steps"]["party_swap_9_8"] = swap_party_traced(e, 9, 8, f"{pre}_9_8")
        G.close_menus(e)
        wait_overworld(e)
        out["steps"]["after_swap_9_8"] = key(e) | {"owned": popcount(e.read(N.W_POKEDEX_OWNED, 19))}
        out["steps"]["bag_route"] = bag_route(e, vn, name, pre, user_view=True)
        if "after_close" in out["steps"]["bag_route"]:
            e.save_state(st_toss)
            img = wram(e)
    finally:
        e.close()
    if not st_toss.exists() or "after_close" not in out["steps"]["bag_route"]:
        write("e6_real.json", out)
        return out
    out["prediction"] = E5.assess(syms, vn, img, a, b, E5.critical_addrs())
    # party-menu view of the chosen swap (same inputs as run_pair's swap_party)
    e = open_emu()
    try:
        e.load_state(st_toss)
        G.open_party(e)
        out["steps"]["party_swap_chosen_view"] = swap_party_traced(e, a, b, f"{pre}_{a}_{b}")
    finally:
        e.close()
    out["run"] = run_pair(syms, vn, namer, rom, f"states/{st_toss.name}", a, b, f"real_{a}_{b}",
                          st_toss)
    out["summary"] = E5.run_row(out["run"])
    out["vs_simulation"] = compare(sim, out)
    out["states"] = {p.name: hashlib.sha1(p.read_bytes()).hexdigest()
                     for p in (st_save, st_5c, st_toss) if p.exists()}
    write("e6_real.json", out)
    return out


def compare(sim: dict, real: dict) -> dict:
    s = sim["names"][REAL_TAG]
    sp = next((r for r in s.get("party_runs", []) if r["pair"] == real["pair"]), None)
    sr, rr = s["route"], real["steps"]["bag_route"]

    def pick(rt):
        return {"slots_before": rt.get("slots_before"), "slots_after_swap": rt.get("slots_after_swap"),
                "swap_game_diff": [(d["addr"], d["before"], d["after"]) for d in rt["swap"]["game_diff"]],
                "toss_game_diff": [(d["addr"], d["before"], d["after"]) for d in rt["toss"]["game_diff"]],
                "chooser_text": (rt["toss"].get("chooser_at_n") or {}).get("text"),
                "wLastMap": rt["after_close"]["wLastMap"], "wRivalName": rt["after_close"]["wRivalName"],
                "owned": rt["after_close"]["owned"]}
    a, b = pick(sr), pick(rr)
    return {"sim": a, "real": b,
            "equal": {k: a[k] == b[k] for k in a},
            "party_owned_bytes": {"sim": (sp or {}).get("after_swap", {}).get("owned_bytes"),
                                  "real": (real["run"].get("after_swap") or {}).get("owned_bytes")},
            "hof": {"sim": E5.run_row(sp) if sp else None, "real": E5.run_row(real["run"])}}


# ---- user view -------------------------------------------------------------------------------------
def user_view() -> dict:
    """The evidence for hands-on steps (what is on screen), from e6_sim.json (PRIMARY) and
    e6_real.json. No instructions are written here."""
    sim = json.loads((OUT / "e6_sim.json").read_text(encoding="utf-8"))
    real = json.loads((OUT / "e6_real.json").read_text(encoding="utf-8"))

    def bag(rt):
        t = rt["toss"]
        return {"rows_before_swap": rt.get("rows_before_swap"),
                "swap": {"select_on_index": SRC, "then_select_on_index": DST,
                         "screen_after": rt.get("swap_screen"), "screenshot": rt.get("swap_screenshot")},
                "rows_after_swap": rt.get("rows_after_swap"),
                "toss": {"index": DST, "n": rt["n"], "chooser_at_n": t.get("chooser_at_n"),
                         "chooser_view": rt.get("chooser_view"),
                         "threw_away_screen": t.get("threw_away_screen"),
                         "prompts": t.get("prompt_log"), "screenshot_after": rt.get("toss_screenshot")}}
    p = sim["names"][PRIMARY]
    rs = real["steps"]
    return {"note": "decoded with mem.text (· = tile outside the charmap). Conventions: bag "
                    "`index_from_top` is 0-based from the top of the list (`row_1based` = index + 1, "
                    "what a player counts); party `pair` is 0-based (`mons_1based` = slot + 1); naming "
                    "screen `row` is 1-5 (wCurrentMenuItem, 1 = top letter row) and `column` is "
                    "0-based (0 = leftmost key, column + 1 = 1-based)",
            "phase_a_primary": {"name": p["name_text"], "bag": bag(p["route"])},
            "phase_b": {"naming_screen": rs.get("naming_log"),
                        "party_swap_9_8": rs.get("party_swap_9_8"),
                        "bag": bag(rs["bag_route"]) if "toss" in rs.get("bag_route", {}) else None,
                        "party_swap_chosen": rs.get("party_swap_chosen_view"),
                        "hof_final_rows_12_17": (real.get("summary") or {}).get("final_rows_12_17")}}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["sim", "real", "view", "all"])
    a = ap.parse_args()
    todo = {"sim": ["sim"], "real": ["real"], "view": ["view"], "all": ["sim", "real", "view"]}[a.what]
    tp = OUT / "e6_timings.json"
    t = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    for w in todo:
        t0 = time.time()
        if w == "sim":
            r = cmd_sim()
            print("sim", json.dumps({"summary": r["summary"], "chosen": r["chosen_pair"],
                                     "party": r["party_summary"],
                                     "bound": {k: r["owned_bound"][k] for k in
                                               ("max_owned_upper_bound", "attained_by",
                                                "min_rival_bytes_in_owned")}},
                                    ensure_ascii=False, default=str)[:6000])
        elif w == "real":
            r = cmd_real()
            print("real", json.dumps({"summary": r.get("summary"), "vs": r.get("vs_simulation", {}).get("equal"),
                                      "steps": {k: v for k, v in r["steps"].items() if k in
                                                ("save_cut", "after_new_game", "new_game_error")}},
                                     ensure_ascii=False, default=str)[:4000])
        else:
            write("e6_user_view.json", user_view())
        t[w] = round(time.time() - t0, 1)
        tp.write_text(json.dumps(t, indent=2), encoding="utf-8")   # wall clock: not evidence


if __name__ == "__main__":
    main()
