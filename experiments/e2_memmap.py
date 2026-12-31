"""E2: memory map of the 5c state, the 6a first swap, 255-slot bag table, toss sampling.
Data only.

Outputs (results/):
  e2_ff_vars.json        named WRAM vars that are all 0xFF at state_5c
  e2_key_vars.json       key vars at state_5c and after_swap_6a, party slot 7..10 overlaps
  e2_bag_slots.csv       255 list indices: game addresses/names (mem.layouts, wraps at 128),
                         linear wBagItems+2i reference, values at state_5c
                         and at after_swap_6a, item names
  e2_swap_6a_diff.json   named WRAM diff of the party swap 9<->8 (notes 6a, first step)
  e2_toss_samples.json   toss-1 sampling from after_swap_6a (+ list reachability pass)
  e2_timings.json        wall-clock timings (not evidence; nondeterministic)
Names: `name`/`*_name` = Symbols.describe (first label at the address in file order);
`var`/`*_var` = VarNames below (prefers an alias not ending in Start/End).
Checkpoint: states/after_swap_6a.state (state_5c -> party menu -> swap 9<->8 -> overworld).
"""
import bisect
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from actions.core import ActionTimeout, wait_overworld
from emu.pyboy_backend import open_emu, symbols
from mem import names as N
from mem.layouts import bag_slot_table, named_diff, party_slot_ranges, popcount

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
WRAM = (0xC000, 0xE000)
SWAP_6A = (9, 8)  # notes (6a): "swap PM #10 with #9" (0-based 9 <-> 8)

# pokeyellow data/items/names.asm (ids $01..$61), constants/item_constants.asm
# (HM01-05 = $C4-$C8, TM01-50 = $C9-$FA). Everything else: "glitch".
_ITEM_NAMES = [
    "MASTER BALL", "ULTRA BALL", "GREAT BALL", "POKé BALL", "TOWN MAP", "BICYCLE", "?????",
    "SAFARI BALL", "POKéDEX", "MOON STONE", "ANTIDOTE", "BURN HEAL", "ICE HEAL", "AWAKENING",
    "PARLYZ HEAL", "FULL RESTORE", "MAX POTION", "HYPER POTION", "SUPER POTION", "POTION",
    "BOULDERBADGE", "CASCADEBADGE", "THUNDERBADGE", "RAINBOWBADGE", "SOULBADGE", "MARSHBADGE",
    "VOLCANOBADGE", "EARTHBADGE", "ESCAPE ROPE", "REPEL", "OLD AMBER", "FIRE STONE",
    "THUNDERSTONE", "WATER STONE", "HP UP", "PROTEIN", "IRON", "CARBOS", "CALCIUM",
    "RARE CANDY", "DOME FOSSIL", "HELIX FOSSIL", "SECRET KEY", "?????", "BIKE VOUCHER",
    "X ACCURACY", "LEAF STONE", "CARD KEY", "NUGGET", "PP UP", "POKé DOLL", "FULL HEAL",
    "REVIVE", "MAX REVIVE", "GUARD SPEC.", "SUPER REPEL", "MAX REPEL", "DIRE HIT", "COIN",
    "FRESH WATER", "SODA POP", "LEMONADE", "S.S.TICKET", "GOLD TEETH", "X ATTACK", "X DEFEND",
    "X SPEED", "X SPECIAL", "COIN CASE", "OAK's PARCEL", "ITEMFINDER", "SILPH SCOPE",
    "POKé FLUTE", "LIFT KEY", "EXP.ALL", "OLD ROD", "GOOD ROD", "SUPER ROD", "PP UP", "ETHER",
    "MAX ETHER", "ELIXER", "MAX ELIXER", "B2F", "B1F", "1F", "2F", "3F", "4F", "5F", "6F",
    "7F", "8F", "9F", "10F", "11F", "B4F"]


def item_name(i: int) -> str:
    if 1 <= i <= len(_ITEM_NAMES):
        return _ITEM_NAMES[i - 1]
    if 0xC4 <= i <= 0xC8:
        return f"HM{i - 0xC3:02d}"
    if 0xC9 <= i <= 0xFA:
        return f"TM{i - 0xC8:02d}"
    return "(end 0xFF)" if i == 0xFF else "glitch"


class VarNames:
    """addr -> 'label+off' preferring, among labels sharing an address, the first that
    is not a *Start/*End marker (Symbols.describe takes the first in file order, e.g.
    wPokedexOwnedEnd for wPokedexSeen). Memoised; WRAM only."""

    def __init__(self, syms):
        groups: dict[int, list[str]] = {}
        for s in syms.in_range(*WRAM):
            groups.setdefault(s.addr, []).append(s.name)
        self.addrs = sorted(groups)
        self.name = {}
        for a, ns in groups.items():
            pref = [n for n in ns if not (n.endswith("End") or n.endswith("Start"))]
            self.name[a] = (pref or ns)[0]
        self._memo: dict[int, str] = {}

    def __call__(self, addr: int) -> str:
        if addr not in self._memo:
            k = bisect.bisect_right(self.addrs, addr) - 1
            if k < 0:
                self._memo[addr] = f"${addr:04X}"
            else:
                base = self.addrs[k]
                off = addr - base
                self._memo[addr] = self.name[base] + (f"+0x{off:02X}" if off else "")
        return self._memo[addr]

    def base(self, addr: int) -> str:
        return self(addr).split("+")[0]


def ff_vars(syms, vn: "VarNames", wram: bytes) -> list[dict]:
    labels = syms.in_range(*WRAM)
    out = []
    for k, s in enumerate(labels):
        end = labels[k + 1].addr if k + 1 < len(labels) else WRAM[1]
        if end <= s.addr:
            continue
        chunk = wram[s.addr - WRAM[0]:end - WRAM[0]]
        if chunk and all(b == 0xFF for b in chunk):
            out.append({"name": syms.describe(s.addr), "var": vn(s.addr),
                        "addr": f"${s.addr:04X}", "len": len(chunk)})
    return out


def wram_of(emu) -> bytes:
    return emu.read_bytes(WRAM[0], WRAM[1] - WRAM[0])


def key_vars(emu, syms) -> dict:
    seen = emu.read(N.W_POKEDEX_SEEN, N.DEX_FLAG_BYTES)
    owned = emu.read(N.W_POKEDEX_OWNED, N.DEX_FLAG_BYTES)
    bag0 = syms.addr(N.W_BAG_ITEMS)
    return {
        "wPartyCount": f"0x{emu.u8(N.W_PARTY_COUNT):02X}",
        # 6 species + terminator (PARTY_LENGTH + 1)
        "wPartySpecies[0:7]": emu.read(N.W_PARTY_SPECIES, 7).hex(" "),
        "wNumBagItems": f"0x{emu.u8(N.W_NUM_BAG_ITEMS):02X}",
        "wBagItems[0:6]": emu.read_bytes(bag0, 6).hex(" "),
        "dex_seen": popcount(seen),
        "dex_owned": popcount(owned),
        "wPokedexSeen": seen.hex(" "),
        "wPokedexOwned": owned.hex(" "),
        "wPlayerMoney": emu.read(N.W_PLAYER_MONEY, 3).hex(" "),
        "wCurMap": f"0x{emu.u8(N.W_CUR_MAP):02X}",
    }


def slot_overlaps(syms, vn: VarNames, slots) -> dict:
    """party_slot_ranges per slot -> covered named vars (first/last byte + var list)."""
    out = {}
    for i in slots:
        d = {}
        for field, r in party_slot_ranges(syms, i).items():
            vars_ = []
            for a in r:
                b = vn.base(a)
                if not vars_ or vars_[-1] != b:
                    vars_.append(b)
            d[field] = {"range": f"${r.start:04X}-${r.stop - 1:04X}", "first": vn(r.start),
                        "last": vn(r.stop - 1), "vars": vars_}
        out[f"slot{i}"] = d
    return out


def runs_by_var(diff: list[dict], vn: VarNames) -> list[dict]:
    """Group a named diff into runs of the same base var."""
    out: list[dict] = []
    for d in diff:
        a = int(d["addr"][1:], 16)
        b = vn.base(a)
        if out and out[-1]["var"] == b:
            r = out[-1]
            r["n"] += 1
            r["to"] = d["addr"]
            r["after"].add(d["after"])
            r["before"].add(d["before"])
        else:
            out.append({"var": b, "from": d["addr"], "to": d["addr"], "n": 1,
                        "before": {d["before"]}, "after": {d["after"]}})
    for r in out:
        r["before"] = sorted(r["before"])
        r["after"] = sorted(r["after"])
    return out


def make_after_swap(syms, vn: VarNames) -> dict:
    e = open_emu("state_5c")
    before = wram_of(e)
    G.open_party(e)
    e.screenshot(OUT / "e2_party_menu_5c.png")
    party_menu = {"screen": e.screen_text(), "wCurrentMenuItem": e.u8(N.W_CURRENT_MENU_ITEM),
                  "wMaxMenuItem": e.u8("wMaxMenuItem")}
    G.swap_party(e, *SWAP_6A)
    G.close_menus(e)
    wait_overworld(e)
    after = wram_of(e)
    path = STATES / "after_swap_6a.state"
    e.save_state(path)
    kv = key_vars(e, syms)
    e.screenshot(OUT / "e2_after_swap_6a.png")
    e.close()
    diff = named_diff(syms, WRAM[0], before, after)
    for d in diff:
        d["var"] = vn(int(d["addr"][1:], 16))
    # which changed bytes fall inside the two swapped slots' party ranges
    in_slot = {}
    for i in SWAP_6A:
        for field, r in party_slot_ranges(syms, i).items():
            hit = [d for d in diff if int(d["addr"][1:], 16) in r]
            in_slot[f"slot{i}.{field}"] = {
                "range": f"${r.start:04X}-${r.stop - 1:04X}", "changed": len(hit),
                "vars_changed": [x for x in runs_by_var(hit, vn)]}
    # net effect check: did the two 44-byte struct ranges simply exchange contents?
    s_i, s_j = (party_slot_ranges(syms, i)["struct"] for i in SWAP_6A)

    def sl(w, r):
        return w[r.start - WRAM[0]:r.stop - WRAM[0]]
    struct_exchange = {
        "ranges": [f"${r.start:04X}-${r.stop - 1:04X}" for r in (s_i, s_j)],
        "after_i_equals_before_j": sl(after, s_i) == sl(before, s_j),
        "after_j_equals_before_i": sl(after, s_j) == sl(before, s_i),
        "before_i": sl(before, s_i).hex(" "), "before_j": sl(before, s_j).hex(" ")}
    (OUT / "e2_swap_6a_diff.json").write_text(json.dumps({
        "procedure": "load state_5c; G.open_party; G.swap_party(emu, 9, 8); G.close_menus; "
                     "actions.core.wait_overworld; WRAM $C000-$DFFF before/after",
        "state_sha1": hashlib.sha1(path.read_bytes()).hexdigest(),
        "wram_after_sha1": hashlib.sha1(after).hexdigest(),
        "changed_bytes": len(diff),
        "runs_by_var": runs_by_var(diff, vn),
        "in_swapped_slot_ranges": in_slot,
        "struct_exchange_check": struct_exchange,
        "party_menu_at_open": party_menu,
        "diff": diff,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"key": kv, "wram": after}


def reachability() -> dict:
    """One pass 0 -> 254 -> 0 with scroll_bag_to, from after_swap_6a."""
    e = open_emu("after_swap_6a")
    G.open_bag(e)
    out = {"wListCount": e.u8(N.W_LIST_COUNT), "reached": [], "log": [], "error": None}
    try:
        for s in (254, 0):
            out["log"] += G.scroll_bag_to(e, s)
            out["reached"].append(G.bag_cursor_slot(e))
    except ActionTimeout as ex:
        out["error"] = str(ex)[:1500]
    e.close()
    return out


# Slots that did NOT match the pre-fix 16-bit layouts model (wBagItems + 2i) in the
# first E2 run; kept as regression samples for the corrected model (mem.layouts
# effective_slot), even though their wrapped qty is < 2.
REGRESSION_SLOTS = (136, 140, 169, 217, 226)


def toss_sample(syms, vn: "VarNames", t: dict) -> dict:
    """Toss 1 from list index t["slot"]; pass = in the bag span only the qty byte at
    mem.layouts' address (the game-touched, wrapped one) changed, by -1 mod 256."""
    e = open_emu("after_swap_6a")
    before = wram_of(e)
    try:
        G.open_bag(e)
        log: list[str] = []
        screen = G.toss(e, t["slot"], 1, log=log)
    except ActionTimeout as ex:
        r = {"slot": t["slot"], "effective_slot": t["effective_slot"], "error": str(ex)[:600]}
        e.close()
        return r
    after = wram_of(e)
    e.close()
    diff = named_diff(syms, WRAM[0], before, after)
    qa = f"${t['qty_addr']:04X}"
    qty = [d for d in diff if d["addr"] == qa]
    qty_ok = bool(qty) and int(qty[0]["after"], 16) == (int(qty[0]["before"], 16) - 1) % 256
    base = syms.addr(N.W_BAG_ITEMS)
    lo, hi = base, base + N.BAG_SLOT_SIZE * N.BAG_MAX_SLOTS - 1  # whole linear 255-slot span
    other_bag = [d for d in diff if lo <= int(d["addr"][1:], 16) <= hi and d["addr"] != qa]
    lin_q = base + N.BAG_SLOT_SIZE * t["slot"] + 1
    return {"slot": t["slot"], "effective_slot": t["effective_slot"],
            "id": f"0x{before[t['id_addr'] - WRAM[0]]:02X}",
            "item": item_name(before[t["id_addr"] - WRAM[0]]),
            "qty_addr": qa, "qty_name": t["qty_name"], "qty_var": vn(t["qty_addr"]),
            "qty_before_after": [qty[0]["before"], qty[0]["after"]] if qty else None,
            "passed": qty_ok and not other_bag, "qty_ok": qty_ok,
            "linear_qty_addr_changed": any(int(d["addr"][1:], 16) == lin_q for d in diff)
            if lin_q != t["qty_addr"] else None,
            "other_bag_changes": [d | {"var": vn(int(d["addr"][1:], 16))} for d in other_bag],
            "non_bag_changes": len([d for d in diff if d not in other_bag and d["addr"] != qa]),
            "prompt_log": log, "screen": screen}


def main() -> None:
    t_all = time.time()
    timings: dict[str, float] = {}
    syms = symbols()
    vn = VarNames(syms)
    table = bag_slot_table(syms)

    # ---- state_5c ----------------------------------------------------------------
    emu = open_emu("state_5c")
    wram5c = wram_of(emu)
    (OUT / "e2_ff_vars.json").write_text(json.dumps(ff_vars(syms, vn, wram5c), indent=2),
                                         encoding="utf-8")
    key = {"state_5c": key_vars(emu, syms)}
    emu.close()
    key["party_slot_overlaps"] = slot_overlaps(syms, vn, range(6, 11))

    # ---- after_swap_6a -----------------------------------------------------------
    sw = make_after_swap(syms, vn)
    key["after_swap_6a"] = sw["key"]
    wsw = sw["wram"]
    (OUT / "e2_key_vars.json").write_text(json.dumps(key, indent=2, ensure_ascii=False),
                                          encoding="utf-8")

    def v(w, a):
        return w[a - WRAM[0]]

    with open(OUT / "e2_bag_slots.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["slot", "id_addr", "id_name", "id_val", "qty_addr", "qty_name", "qty_val",
                    "id_var", "qty_var", "id_val_after_swap_6a", "item_after_swap_6a",
                    "qty_val_after_swap_6a", "effective_slot", "linear_id_addr",
                    "linear_id_var", "linear_qty_var"])
        base = syms.addr(N.W_BAG_ITEMS)
        for t in table:
            ia, qa = t["id_addr"], t["qty_addr"]
            lin = base + N.BAG_SLOT_SIZE * t["slot"]
            w.writerow([t["slot"], f"${ia:04X}", t["id_name"], f"0x{v(wram5c, ia):02X}",
                        f"${qa:04X}", t["qty_name"], v(wram5c, qa), vn(ia), vn(qa),
                        f"0x{v(wsw, ia):02X}", item_name(v(wsw, ia)), v(wsw, qa),
                        t["effective_slot"], f"${lin:04X}", vn(lin), vn(lin + 1)])

    # ---- sampling from after_swap_6a ---------------------------------------------
    first_ff = next((t["slot"] for t in table if v(wsw, t["id_addr"]) == 0xFF), None)
    t0 = time.time()
    reach = reachability()
    timings["reachability"] = round(time.time() - t0, 1)
    candidates = [t for t in table if (v(wsw, t["qty_addr"]) >= 2 and v(wsw, t["id_addr"]) != 0xFF)
                  or t["slot"] in REGRESSION_SLOTS]
    samples, ok = [], 0
    t0 = time.time()
    for t in candidates:  # few candidates: try them all (spread over the whole table)
        r = toss_sample(syms, vn, t)
        ok += bool(r.get("passed"))
        samples.append(r)
        print("slot", t["slot"], t["effective_slot"], r.get("passed"),
              r.get("error", "")[:80], flush=True)
    (OUT / "e2_toss_samples.json").write_text(json.dumps({
        "from_state": "after_swap_6a",
        "wNumBagItems": f"0x{v(wsw, syms.addr(N.W_NUM_BAG_ITEMS)):02X}",
        "first_ff_id_slot": first_ff,
        "reachability": reach,
        "address_model": "mem.layouts.bag_slot_addr: wBagItems + (2*slot mod 256) "
                         "(effective_slot = slot mod 128)",
        "candidate_rule": "id != 0xFF and qty >= 2 at the game address (all list indices "
                          "0..254), plus REGRESSION_SLOTS",
        "regression_slots": list(REGRESSION_SLOTS),
        "regression_passed": [s["slot"] for s in samples
                              if s["slot"] in REGRESSION_SLOTS and s.get("passed")],
        "passed_by_range": {"slot<128": sum(bool(s.get("passed")) for s in samples if s["slot"] < 128),
                            "slot>=128": sum(bool(s.get("passed")) for s in samples if s["slot"] >= 128)},
        "candidates": [t["slot"] for t in candidates],
        "passed": ok, "tried": len(samples),
        "completed": sum("error" not in s for s in samples),
        "refused_or_error": [s["slot"] for s in samples if "error" in s],
        "samples": samples}, indent=2, ensure_ascii=False), encoding="utf-8")
    timings["sampling"] = round(time.time() - t0, 1)
    timings["total"] = round(time.time() - t_all, 1)
    # wall-clock times are not deterministic: kept out of the evidence files
    (OUT / "e2_timings.json").write_text(json.dumps(timings, indent=2), encoding="utf-8")
    print("passed", ok, "of", len(samples), timings)


if __name__ == "__main__":
    main()
