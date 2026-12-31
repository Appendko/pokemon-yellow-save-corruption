"""E4: Hall of Fame garbage text. Baseline trace (routes 6a and 6b-main) + ablation. Data only.

Usage:
  python experiments/e4_hof.py            # results/e4_baseline.json, e4_ablation.json, e4_*.png

Every run starts from a committed checkpoint (states/before_door_6a.state or
before_door_6b.state: menus closed, controllable on Red's house 1F, wLastMap = 0x76).
Ablation pokes are written to WRAM right after loading, before walking. Then:
walk_to(3,7) -> hold DOWN until wCurMap changes (same as e3_routes.exit_door) -> press A
only until AnimateHallOfFame is entered (Prof. Oak's text in the HoF room needs it,
scripts/HallOfFame.asm:77-104); from there on no input at all (the HoF sequence and the
player stats use DelayFrames only, engine/movie/hall_of_fame.asm) -- except a text prompt
during the stats (a <CONT> in a real rating text waits for A), which is answered with A
and logged (`text_prompts_answered`).

Source (pokeyellow):
  HoFDisplayPlayerStats engine/movie/hall_of_fame.asm:226-266 (DisplayDexRating in HoF
  mode; three HoFPrintTextAndDelay: DexSeenOwnedText, DexRatingText, wDexRatingText).
  DisplayDexRating engine/events/pokedex_rating.asm:1-52, DexRatingsTable :58-74.

Names: WRAM `var` = experiments.e2_memmap.VarNames (E2's rule); ROM labels are bank-aware
(bank 0 for $0000-$3FFF, hLoadedROMBank for $4000-$7FFF), non-local labels only.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from actions.core import mash_until
from emu.pyboy_backend import open_emu, symbols
from experiments.e2_memmap import VarNames
from mem import names as N
from mem.layouts import popcount
from mem.text import decode

OUT = config.ROOT / "results"
DOOR_X, DOOR_Y = 3, 7  # data/maps/objects/RedsHouse1F.asm:9 warp_event 3, 7, LAST_MAP, 1
ROUTES = {"6a": "before_door_6a", "6b": "before_door_6b"}

RATING_ROUTINE = "DisplayDexRating"
FOUND_RATING = "DisplayDexRating.foundRating"   # hl -> pointer bytes of the matched entry
RATING_HOF = "DisplayDexRating.hallOfFame"      # hl = text pointer (copy source)
RATING_DONE = "DisplayDexRating.doneCopying"    # de = last byte written ('@')
RATINGS_TABLE = "DexRatingsTable"
PLACE_STRING = "PlaceString"
PRINT_TEXT = "PrintText"
PRINT_BCD = "PrintBCDNumber"
ANIMATE_HOF = "AnimateHallOfFame"
HOF_MON_PAGE = "HoFDisplayAndRecordMonInfo"
HOF_FADE = "HoFFadeOutScreenAndMusic"  # hit 1 = start of AnimateHallOfFame, hit 2 = after stats
LOADED_BANK = "hLoadedROMBank"
W_DEX_RATING_TEXT = "wDexRatingText"
OWNED_DONE = re.compile(r"Owned:\d")  # the owned number has started printing
SHOT_DELAY = 30
PIKACHU = 0x54  # constants/pokemon_constants.asm:93 (internal index)


# ---- ablation pokes: each returns a list of the writes it made ---------------------------
def _w(emu, vn, name, data: bytes, off: int = 0) -> dict:
    a = emu.resolve(name) + off
    before = emu.read(a, len(data))
    emu.write(a, data)
    return {"addr": f"${a:04X}", "var": vn(a), "before": before.hex(" "), "after": data.hex(" ")}


def poke_owned_151(emu, vn):
    """clear bit 0 of wPokedexOwned[0] (#001) -> owned 151; seen untouched"""
    a = emu.resolve(N.W_POKEDEX_OWNED)
    return [_w(emu, vn, N.W_POKEDEX_OWNED, bytes([emu.u8(a) & 0xFE]))]


def poke_seen_151(emu, vn):
    """clear bit 0 of wPokedexSeen[0] -> seen 151; owned untouched"""
    a = emu.resolve(N.W_POKEDEX_SEEN)
    return [_w(emu, vn, N.W_POKEDEX_SEEN, bytes([emu.u8(a) & 0xFE]))]


def poke_party_valid(emu, vn):
    """wPartyCount 0 + species terminator at wPartySpecies[0] (an empty but valid party)"""
    return [_w(emu, vn, N.W_PARTY_COUNT, b"\x00"), _w(emu, vn, N.W_PARTY_SPECIES, b"\xff")]


def poke_party_one_mon(emu, vn):
    """extra: a 1-mon party (count 1, species PIKACHU + terminator, struct species/level,
    nickname) so the HoF shows a mon page; other struct bytes left as they are"""
    nick = bytes([0x8F, 0x88, 0x8A, 0x80, 0x82, 0x87, 0x94, 0x50])  # "PIKACHU@"
    return [_w(emu, vn, N.W_PARTY_COUNT, b"\x01"),
            _w(emu, vn, N.W_PARTY_SPECIES, bytes([PIKACHU, 0xFF])),
            _w(emu, vn, "wPartyMon1Species", bytes([PIKACHU])),
            _w(emu, vn, "wPartyMon1Level", bytes([5])),
            _w(emu, vn, N.W_PARTY_MON_NICKS, nick)]


def poke_dex_normal(emu, vn):
    """wPokedexOwned / wPokedexSeen all 0 (a fresh game's values; E1 state_5c had 0/0)"""
    z = bytes(N.DEX_FLAG_BYTES)
    return [_w(emu, vn, N.W_POKEDEX_OWNED, z), _w(emu, vn, N.W_POKEDEX_SEEN, z)]


def poke_money_valid(emu, vn):
    """wPlayerMoney = 00 30 00 (valid BCD, the new-game value)"""
    return [_w(emu, vn, N.W_PLAYER_MONEY, bytes([0x00, 0x30, 0x00]))]


VARIANTS = {
    "baseline": [],
    "owned_151": [poke_owned_151],
    "seen_151_only": [poke_seen_151],
    "party_valid": [poke_party_valid],
    "party_one_mon": [poke_party_one_mon],
    "dex_normal": [poke_dex_normal],
    "money_valid": [poke_money_valid],
    "all_fixed": [poke_party_valid, poke_dex_normal, poke_money_valid],
}


# ---- naming ------------------------------------------------------------------------------
class Namer:
    def __init__(self, syms, vn: VarNames):
        self.syms, self.vn = syms, vn
        self._rom: dict[int, list] = {}

    def rom(self, addr: int, bank: int) -> str:
        if addr >= 0x4000 and bank == 0:
            bank = 1
        b = 0 if addr < 0x4000 else bank
        if b not in self._rom:
            lo, hi = (0, 0x4000) if b == 0 else (0x4000, 0x8000)
            self._rom[b] = self.syms.in_range(lo, hi, bank=b)
        best = None
        for s in self._rom[b]:
            if s.addr > addr:
                break
            best = s
        if best is None:
            return f"{b:02X}:{addr:04X}"
        off = addr - best.addr
        return f"{b:02X}:{best.name}" + (f"+0x{off:02X}" if off else "")

    def __call__(self, addr: int, bank: int) -> str:
        if addr < 0x8000:
            return self.rom(addr, bank)
        if 0xC000 <= addr < 0xE000:
            return self.vn(addr)
        return self.syms.describe(addr)


def rom_bytes() -> bytes:
    return config.DEFAULT.rom_path.read_bytes()


def rom_at(rom: bytes, bank: int, addr: int, n: int) -> bytes:
    off = addr if addr < 0x4000 else bank * 0x4000 + (addr - 0x4000)
    return rom[off:off + n]


def static_table_walk(rom: bytes, owned: int, bank: int, table: int) -> dict:
    """Replay DisplayDexRating.findRating on the ROM bytes (pokedex_rating.asm:12-25):
    3-byte entries (threshold, ptr lo, ptr hi) until owned < threshold."""
    a, steps = table, []
    while True:
        thr = rom_at(rom, bank, a, 1)[0]
        lo, hi = rom_at(rom, bank, a + 1, 2)
        steps.append({"entry": f"${a:04X}", "threshold": thr, "ptr": f"${hi << 8 | lo:04X}"})
        if owned < thr:
            return {"owned": owned, "steps": len(steps), "last_entries": steps[-4:],
                    "text_ptr": hi << 8 | lo}
        a += 3


# ---- one run -------------------------------------------------------------------------------
def tiles(emu, row: int, c0: int, c1: int) -> bytes:
    tm = emu.tilemap()
    return tm[row * N.TILEMAP_W + c0: row * N.TILEMAP_W + c1]


def exit_door(emu) -> int:
    """e3_routes.exit_door's core: hold DOWN until wCurMap changes (frames returned)."""
    start, f0 = emu.u8(N.W_CUR_MAP), emu.frame
    emu.hold("down")
    try:
        for _ in range(240):
            if emu.u8(N.W_CUR_MAP) != start:
                return emu.frame - f0
            emu.step(1)
    finally:
        emu.release_all()
    raise RuntimeError(f"map never changed (still {start:#x})")


def run_variant(route: str, name: str, pokes, namer: Namer, rom: bytes,
                trace: bool = False) -> dict:
    emu = open_emu(ROUTES[route])
    try:
        return _run(emu, route, name, pokes, namer, rom, trace)
    finally:
        emu.close()


def _run(emu, route, name, pokes, namer, rom, trace, state=None, tag=None) -> dict:
    """`state` / `tag` override the recorded state path and the screenshot prefix (E5 runs
    from states that are not in ROUTES)."""
    syms, vn = emu.symbols, namer.vn
    writes = []
    for p in pokes:
        writes += p(emu, vn)

    def dex():
        return {"seen": popcount(emu.read(N.W_POKEDEX_SEEN, N.DEX_FLAG_BYTES)),
                "owned": popcount(emu.read(N.W_POKEDEX_OWNED, N.DEX_FLAG_BYTES))}
    vars_before = dex() | {"wPartyCount": emu.u8(N.W_PARTY_COUNT),
                           "wPartySpecies[0..6]": emu.read(N.W_PARTY_SPECIES, 7).hex(" "),
                           "wPlayerMoney": emu.read(N.W_PLAYER_MONEY, 3).hex(" "),
                           "wLastMap": f"0x{emu.u8(N.W_LAST_MAP):02X}"}
    tag = tag or f"e4_{route}_{name}"
    st = {"in_hof": False, "in_stats": False, "fade": 0, "done": False}
    rec: dict = {"rating": {}, "print_text": [], "place_string": [], "print_bcd": [],
                 "text_cmd": 0}
    final: dict = {}
    t0 = {"frame": None}

    def bank():
        return emu.u8(LOADED_BANK)

    def rel():
        return emu.frame - t0["frame"] if t0["frame"] is not None else None

    def on_animate():
        st["in_hof"] = True

    def on_mon_page():  # one per party mon shown (AnimateHallOfFame.partyMonLoop)
        st["mon_pages"] = st.get("mon_pages", 0) + 1

    def on_rating():
        st["in_stats"] = True
        t0["frame"] = emu.frame
        r = emu.regs()
        rec["rating"]["entry"] = {"frame": 0, "regs": {k: f"${r[k]:04X}" for k in
                                                       ("A", "BC", "DE", "HL", "SP")},
                                  "rom_bank": bank()}

    def on_found():
        hl = emu.regs()["HL"]
        b = bank()
        thr = rom_at(rom, b, hl - 1, 1)[0]
        lo, hi = rom_at(rom, b, hl, 2)
        rec["rating"]["found"] = {
            "rom_bank": b, "entry_addr": f"${hl - 1:04X}", "entry_label": namer(hl - 1, b),
            "threshold": thr, "hDexRatingNumMonsSeen": emu.u8("hDexRatingNumMonsSeen"),
            "hDexRatingNumMonsOwned": emu.u8("hDexRatingNumMonsOwned"),
            "text_ptr": f"${hi << 8 | lo:04X}", "text_ptr_label": namer(hi << 8 | lo, b)}

    def on_hof_copy():
        hl = emu.regs()["HL"]
        rec["rating"]["copy_src"] = {"HL": f"${hl:04X}", "label": namer(hl, bank()),
                                     "rom_bank": bank()}

    def on_done_copy():
        de = emu.regs()["DE"]
        start = emu.resolve(W_DEX_RATING_TEXT)
        rec["rating"]["copy_end"] = {
            "DE": f"${de:04X}", "var": vn(de), "bytes_copied_incl_at": de - start + 1,
            "wDexRatingText_first16": emu.read(start, 16).hex(" ")}

    def on_print_text():
        if not st["in_stats"]:
            return
        hl = emu.regs()["HL"]
        rec["print_text"].append({"frame": rel(), "HL": f"${hl:04X}",
                                  "label": namer(hl, bank())})

    def on_text_cmd():
        if st["in_stats"]:
            rec["text_cmd"] += 1

    def on_place():
        if not st["in_stats"]:
            return
        r = emu.regs()
        de, hl, b = r["DE"], r["HL"], bank()
        e = {"frame": rel(), "DE": f"${de:04X}", "DE_label": namer(de, b),
             "HL": f"${hl:04X}", "HL_tile": f"({(hl - 0xC3A0) % 20},{(hl - 0xC3A0) // 20})"
             if 0xC3A0 <= hl < 0xC508 else vn(hl), "rom_bank": b}
        src = emu.read(de, 48) if de >= 0x8000 else rom_at(rom, b, de, 48)
        e["text"] = decode(src)
        start = emu.resolve(W_DEX_RATING_TEXT)
        cs = rec["rating"].get("copy_src")
        if cs and start <= de < start + 0x300:
            s = int(cs["HL"][1:], 16) + (de - start)
            e["copied_from"] = f"${s:04X} " + namer(s, cs["rom_bank"])
        rec["place_string"].append(e)

    def on_bcd():
        if not st["in_stats"]:
            return
        r = emu.regs()
        rec["print_bcd"].append({"frame": rel(), "DE": f"${r['DE']:04X}",
                                 "DE_var": vn(r["DE"]), "C": f"0x{r['C']:02X}",
                                 "value": emu.read(r["DE"], 3).hex(" ")})

    def capture(kind: str):
        p = f"{tag}_{kind}.png"
        emu.screenshot(OUT / p)
        return {"frame": rel(), "screenshot": f"results/{p}", "screen": emu.screen_text()}

    def on_fade():
        st["fade"] += 1
        if st["fade"] == 2:  # HoFDisplayPlayerStats returned (hall_of_fame.asm:85-86)
            final.update(capture("final"))
            final["money_tiles_row10"] = tiles(emu, 10, 1, 11).hex(" ")
            final["hTextID"] = emu.u8("hTextID")  # printed by NullChar's TextIDErrorText
            st["in_stats"], st["done"] = False, True

    prompt_span = G._routine_span(emu, N.WAIT_FOR_TEXT_SCROLL_BUTTON_PRESS)
    prompts: list = []

    def on_joypad_poll():
        # a text prompt (WaitForTextScrollButtonPress) polls JoypadLowSensitivity; the
        # caller (return address on the stack) tells it apart (as actions.game._settle_list)
        if not st["in_stats"]:
            return
        lo, hi = emu.read_bytes(emu.regs()["SP"], 2)
        if (lo | hi << 8) in prompt_span:
            st["prompt"] = True

    hooks = [(N.JOYPAD_LOW_SENSITIVITY, on_joypad_poll), (ANIMATE_HOF, on_animate), (HOF_MON_PAGE, on_mon_page), (RATING_ROUTINE, on_rating), (FOUND_RATING, on_found),
             (RATING_HOF, on_hof_copy), (RATING_DONE, on_done_copy), (HOF_FADE, on_fade),
             (PRINT_BCD, on_bcd)]
    if trace:
        hooks += [(PRINT_TEXT, on_print_text), (PLACE_STRING, on_place),
                  ("TextCommandProcessor", on_text_cmd)]
    registered = []
    shots: dict = {}
    seen_at: dict = {}
    snaps: list = []
    try:
        for hname, cb in hooks:
            s = syms[hname]
            emu.add_exec_hook(s.bank, s.addr, cb)
            registered.append(s)
        G.walk_to(emu, DOOR_X, DOOR_Y, order="yx")
        door_frames = exit_door(emu)
        warped_to = emu.u8(N.W_CUR_MAP)
        mash_until(emu, "a", lambda: st["in_hof"], max_frames=4000)
        f_hof = emu.frame
        last = None
        while not st["done"] and emu.frame - f_hof < 60 * 60:
            emu.step(1)
            if not st["in_stats"]:
                continue
            scr = emu.screen_text()
            if st.get("prompt"):
                # the stats screen is waiting for A (a <CONT> in the rating text): answer it
                prompts.append({"frame": rel(), "rows_12_17": scr[12:18]})
                emu.press("a", 2)
                st["prompt"] = False
                continue
            joined = "\n".join(scr)
            # screenshot SHOT_DELAY frames after the text first appears in wTileMap (the LCD
            # lags the tilemap, and the number is still being printed)
            for kind, hit in (("owned", OWNED_DONE.search(joined)), ("rating", "Rating:" in joined)):
                if hit and kind not in seen_at:
                    seen_at[kind] = rel()
                if (trace and kind in seen_at and kind not in shots   # baselines only
                        and rel() >= seen_at[kind] + SHOT_DELAY):
                    shots[kind] = capture(kind) | {"text_first_in_tilemap": seen_at[kind]}
            box = scr[12:18]
            if box != last:
                snaps.append({"frame": rel(), "rows_12_17": box})
                last = box
    finally:
        for s in registered:
            try:
                emu.remove_exec_hook(s.bank, s.addr)
            except Exception:
                pass
    text = "\n".join(final.get("screen", []))
    money = tiles_text = None
    if final:
        tiles_text = final["money_tiles_row10"]
        money = decode(bytes.fromhex(final["money_tiles_row10"]), stop_at_terminator=False)
    out = {"route": route, "variant": name, "state": state or f"states/{ROUTES[route]}.state",
           "writes": writes, "vars_before": vars_before,
           "door_frames": door_frames, "warped_to": f"0x{warped_to:02X}",
           "reached_stats": bool(rec["rating"]), "finished": st["done"],
           "has_error_word": "error" in text,
           "hof_mon_pages": st.get("mon_pages", 0),
           "text_prompts_answered": prompts,
           "rating": rec["rating"], "print_bcd": rec["print_bcd"],
           "money_row10_tiles_c1_10": tiles_text, "money_row10_decoded": money,
           "screens": {"owned": shots.get("owned"), "rating": shots.get("rating"),
                       "final": final or None},
           "box_snapshots": snaps}
    if trace:
        out["trace"] = {"print_text": rec["print_text"], "place_string": rec["place_string"],
                        "text_command_processor_calls": rec["text_cmd"]}
    return out


def summary_row(r: dict) -> dict:
    f = r["rating"].get("found", {})
    ce = r["rating"].get("copy_end", {})
    return {"route": r["route"], "variant": r["variant"],
            "seen": r["vars_before"]["seen"], "owned": r["vars_before"]["owned"],
            "wPartyCount": r["vars_before"]["wPartyCount"],
            "wPlayerMoney": r["vars_before"]["wPlayerMoney"],
            "reached_stats": r["reached_stats"], "has_error_word": r["has_error_word"],
            "rating_threshold": f.get("threshold"), "text_ptr": f.get("text_ptr"),
            "text_ptr_label": f.get("text_ptr_label"),
            "bytes_copied": ce.get("bytes_copied_incl_at"),
            "text_prompts": len(r["text_prompts_answered"]),
            "hof_mon_pages": r["hof_mon_pages"],
            "money_row10": r["money_row10_decoded"],
            "final_rows_12_17": (r["screens"]["final"] or {}).get("screen", [])[12:18]}


def main() -> None:
    syms = symbols()
    need = (RATING_ROUTINE, FOUND_RATING, RATING_HOF, RATING_DONE, RATINGS_TABLE, PLACE_STRING,
            PRINT_TEXT, PRINT_BCD, ANIMATE_HOF, HOF_MON_PAGE, HOF_FADE, LOADED_BANK, W_DEX_RATING_TEXT,
            "hDexRatingNumMonsSeen", "hDexRatingNumMonsOwned", "TextCommandProcessor")
    missing = [n for n in need if n not in syms]
    if missing:
        raise SystemExit(f"missing symbols: {missing}")
    vn = VarNames(syms)
    namer = Namer(syms, vn)
    rom = rom_bytes()
    tb = syms[RATINGS_TABLE]
    walks = {}
    for owned in (151, 152):
        w = static_table_walk(rom, owned, tb.bank, tb.addr)
        p = w["text_ptr"]
        end = rom.index(0x50, p) if p < 0x4000 else None
        w["text_ptr_label"] = namer(p, tb.bank)
        w["bytes_to_first_0x50"] = (end - p) if end is not None else None
        w["text_ptr"] = f"${p:04X}"
        walks[str(owned)] = w
    timings = {}
    t = time.time()
    base = {}
    for route in ROUTES:
        base[route] = run_variant(route, "baseline", [], namer, rom, trace=True)
    timings["baseline_s"] = round(time.time() - t, 1)
    (OUT / "e4_baseline.json").write_text(json.dumps(
        {"static_table_walk": walks, "runs": base}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    t = time.time()
    abl = []
    for route in ROUTES:
        for vname, pokes in VARIANTS.items():
            if vname != "baseline":
                abl.append(run_variant(route, vname, pokes, namer, rom))
    timings["ablation_s"] = round(time.time() - t, 1)
    summary = [summary_row(r) for r in [base["6a"], base["6b"]] + abl]
    for r in abl:
        r.pop("box_snapshots", None)
    (OUT / "e4_ablation.json").write_text(json.dumps(
        {"summary": summary, "runs": abl}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    for s in summary:
        print(s["route"], s["variant"], s["seen"], s["owned"], s["wPartyCount"],
              s["wPlayerMoney"], "err" if s["has_error_word"] else "ok", s["text_ptr_label"],
              repr(s["money_row10"]))
    (OUT / "e4_timings.json").write_text(json.dumps(timings, indent=2), encoding="utf-8")
    print(timings)


if __name__ == "__main__":
    main()
