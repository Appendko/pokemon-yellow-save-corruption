"""E1: power-cut sweep. Data only (conclusions go to notes/FINDINGS.md).

frame 0 = the frame A is first held on YES (actions.game.save_until_yes /
save_and_cut). "offset k" = the SRAM after k frames have been stepped from frame 0,
i.e. exactly what save_and_cut(emu, k) returns (A held for the first two stepped
frames, then released -- save_and_cut's convention). Every cut comes from the one
checkpoint states/before_save.state.

PyBoy has no memory-write hook, so the write order is observed with per-frame SRAM
diffs (resolution: one frame) plus exec hooks on the save routines (which frame each
routine is entered in).

Outputs (results/): e1_sweep.csv, e1_sweep.json, e1_frame_diffs.json,
e1_save_routine_frames.json, e1_sram/<offset>_<cat>[_last].bin (run boundaries only),
e1_screens/*.png, e1_state_5c.png; states/state_5c.state.
"""
import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from actions.classify import classify_sram
from actions.core import hold_until, select_menu_item, wait_overworld, wait_until
from emu.pyboy_backend import open_emu, symbols
from mem import names as N
from mem.layouts import sram_sections

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
FPS = 59.7275  # DMG/CGB single-speed frame rate (4194304 / 70224)
A_HOLD_FRAMES = 2  # save_and_cut holds A for 2 stepped frames, then releases

# save/load routines to time with exec hooks (engine/menus/save.asm, bank $1c)
SAVE_ROUTINES = ("SaveGameData", "SaveMainData", "SaveCurrentBoxData",
                 "SavePartyAndDexData", "CalcCheckSum", "DisableSRAM", "EnableSRAM")


# ---- SRAM byte -> label (named sections + unlabeled gaps) ---------------------
def sram_labels(syms) -> list[tuple[int, int, str]]:
    """(flat_start, flat_end, label) covering all 4 banks with no holes. Named
    sections come from sram_sections (aliases joined with '/'); bytes before a bank's
    first label (e.g. bank 1 $A000-$A597) get an '(unlabeled)' range label."""
    spans = []
    for sec in sram_sections(syms):
        name = "/".join([sec["name"], *sec["aliases"]])
        spans.append((sec["bank"], sec["start"], sec["end"], f"bank{sec['bank']}:{name}"))
    out = []
    for bank in range(N.SRAM_BANKS):
        mine = sorted(s for s in spans if s[0] == bank)
        cur = 0xA000
        for _, start, end, label in mine:
            if start > cur:
                out.append((cur, start, f"bank{bank}:${cur:04X}-${start - 1:04X} (unlabeled)", bank))
            out.append((start, end, label, bank))
            cur = end
        if cur < 0xC000:
            out.append((cur, 0xC000, f"bank{bank}:${cur:04X}-$BFFF (unlabeled)", bank))
    flat = []
    for start, end, label, bank in out:
        base = bank * N.SRAM_BANK_SIZE - 0xA000
        flat.append((base + start, base + end, label))
    assert flat[0][0] == 0 and flat[-1][1] == N.SRAM_SIZE
    assert all(a[1] == b[0] for a, b in zip(flat, flat[1:])), "label spans must tile SRAM"
    return flat


def section_diff(labels, base: bytes, cur: bytes) -> dict[str, int]:
    """bytes differing, counted per label; every changed byte is counted somewhere."""
    counts: dict[str, int] = {}
    if base == cur:
        return counts
    for start, end, label in labels:
        if base[start:end] == cur[start:end]:
            continue
        n = sum(1 for k in range(start, end) if base[k] != cur[k])
        counts[label] = n
    return counts


def section_non_ff(labels, sram: bytes) -> dict[str, int]:
    return section_diff(labels, b"\xff" * N.SRAM_SIZE, sram)


# ---- sweep ------------------------------------------------------------------
def sweep(max_offset: int, screenshots: bool = True) -> tuple[bytes, list[bytes], list[dict]]:
    """One emulator, one pass: SRAM + screen flags after each of 0..max_offset frames."""
    emu = open_emu("before_save")
    try:
        baseline = emu.dump_sram()
        G.save_until_yes(emu)
        emu.hold("a")                 # frame 0 = the next stepped frame (save_and_cut)
        srams, screen = [], []
        for off in range(max_offset + 1):
            srams.append(emu.dump_sram())
            # wTileMap text (the LCD shows it after the next BG-map transfer)
            screen.append({"yes_no_on_screen": emu.has_text("YES") and emu.has_text("NO"),
                           "save_prompt_on_screen": emu.has_text("Would you like"),
                           "saving_on_screen": emu.has_text("Saving"),
                           "saved_on_screen": emu.has_text("saved")})
            if screenshots and off % 30 == 0:
                emu.screenshot(OUT / "e1_screens" / f"{off:04d}.png")
            if off == A_HOLD_FRAMES:
                emu.release_all()
            emu.step(1)
    finally:
        emu.close()
    return baseline, srams, screen


def sram_sequence_hash(srams: list[bytes]) -> str:
    h = hashlib.sha1()
    for sram in srams:
        h.update(sram)
    return h.hexdigest()


def routine_frames(syms, n_frames: int) -> dict:
    """Separate run (same checkpoint, same inputs): offset at which each save routine
    is entered, over stepped frames 0..n_frames-1. A hit recorded with offset k ran
    during the stepped frame k -> k+1, so its writes show up first in the SRAM of
    offset k+1. Stepped one frame per call: emu.frame only advances per step() call."""
    emu = open_emu("before_save")
    hits: list[dict] = []
    f0 = None

    def make_cb(name):
        def cb():
            hits.append({"routine": name, "offset": emu.frame - f0 if f0 is not None else None})
        return cb
    try:
        for name in SAVE_ROUTINES:
            s = syms[name]
            emu.add_exec_hook(s.bank, s.addr, make_cb(name))
        f0 = G.save_until_yes(emu)
        hits.clear()                  # ignore anything before frame 0
        emu.hold("a")
        for k in range(n_frames):
            if k == A_HOLD_FRAMES:
                emu.release_all()
            emu.step(1)
        for name in SAVE_ROUTINES:
            s = syms[name]
            emu.remove_exec_hook(s.bank, s.addr)
    finally:
        emu.close()
    syms_info = {n: f"{syms[n].bank:02x}:{syms[n].addr:04x}" for n in SAVE_ROUTINES}
    return {"frame0_definition": "offset 0 = first stepped frame with A held on YES",
            "hit_offset_meaning": "entered during stepped frame k -> k+1 (visible in SRAM at offset k+1)",
            "stepped_frames": n_frames, "symbols": syms_info, "hits": hits}


def equivalence(srams: list[bytes], offsets: list[int]) -> list[dict]:
    out = []
    for k in offsets:
        if k >= len(srams):
            continue
        emu = open_emu("before_save")
        try:
            got = G.save_and_cut(emu, k)
        finally:
            emu.close()
        out.append({"offset": k, "save_and_cut_equals_sweep": got == srams[k]})
        if got != srams[k]:
            raise RuntimeError(f"sweep offset {k} != save_and_cut({k}): frame-0 convention broken")
    return out


def make_state_5c(sram: bytes) -> dict:
    e = open_emu(sram=sram)
    try:
        boot = G.boot_to_main_menu(e)
        select_menu_item(e, "CONTINUE")
        wait_until(e, lambda: e.has_text("PLAYER"), max_frames=300)
        hold_until(e, "a", lambda: not e.has_text("PLAYER"), max_frames=120)
        wait_overworld(e, max_frames=1500)
        e.save_state(STATES / "state_5c.state")
        e.screenshot(OUT / "e1_state_5c.png")
        info = {"boot": boot, "wPartyCount": e.u8(N.W_PARTY_COUNT),
                "wNumBagItems": e.u8(N.W_NUM_BAG_ITEMS), "wCurMap": e.u8(N.W_CUR_MAP),
                "wXCoord": e.u8(N.W_X_COORD), "wYCoord": e.u8(N.W_Y_COORD)}
    finally:
        e.close()
    # the saved state must itself be controllable
    e = open_emu("state_5c")
    try:
        wait_overworld(e, max_frames=120)
        info["reload_controllable"] = True
        info["reload_wPartyCount"] = e.u8(N.W_PARTY_COUNT)
        info["reload_wPartySpecies_0_6"] = e.read(N.W_PARTY_SPECIES, 7).hex()
    finally:
        e.close()
    return info


def main(max_offset: int) -> None:
    t_start = time.perf_counter()
    syms = symbols()
    labels = sram_labels(syms)
    baseline, srams, screen = sweep(max_offset)
    _, srams2, _ = sweep(max_offset, screenshots=False)   # determinism: same pass again
    determinism = {"what": "sha1 over the SRAM of offsets 0..max_offset, two independent sweeps",
                   "hashes": [sram_sequence_hash(srams), sram_sequence_hash(srams2)],
                   "equal": srams == srams2}
    del srams2
    t_sweep = time.perf_counter()

    cache: dict[bytes, dict] = {}
    rows, frame_diffs, runs = [], [], []
    prev = baseline
    for off, sram in enumerate(srams):
        if sram not in cache:
            cache[sram] = classify_sram(sram)
        r = cache[sram]
        changed = section_diff(labels, prev, sram)
        if changed:
            frame_diffs.append({"offset": off, "category": r["category"],
                                "changed_bytes_by_section": changed})
        rows.append({"offset": off, "category": r["category"],
                     "party_count": r.get("party_count"), "num_bag_items": r.get("num_bag_items"),
                     "dex_seen": r.get("dex_seen"), "dex_owned": r.get("dex_owned"),
                     **screen[off],
                     "changed_bytes_vs_prev": sum(changed.values()),
                     "diff_vs_baseline": json.dumps(section_diff(labels, baseline, sram))})
        if runs and runs[-1]["category"] == r["category"]:
            runs[-1]["last"] = off
        else:
            runs.append({"category": r["category"], "first": off, "last": off})
        prev = sram
    t_classify = time.perf_counter()

    sram_dir = OUT / "e1_sram"
    sram_dir.mkdir(parents=True, exist_ok=True)
    for f in sram_dir.glob("*.bin"):
        f.unlink()
    for run in runs:
        a, b = run["first"], run["last"]
        (sram_dir / f"{a:04d}_{run['category']}.bin").write_bytes(srams[a])
        if b != a:
            (sram_dir / f"{b:04d}_{run['category']}_last.bin").write_bytes(srams[b])
        run["frames"] = b - a + 1
        run["seconds"] = round(run["frames"] / FPS, 4)
        r = cache[srams[a]]
        run["classify_first"] = {k: r.get(k) for k in
                                 ("party_count", "num_bag_items", "dex_seen", "dex_owned",
                                  "screen", "error")}
        run["non_ff_vs_all_ff_first"] = section_non_ff(labels, srams[a])
        run["non_ff_vs_all_ff_last"] = section_non_ff(labels, srams[b])

    with open(OUT / "e1_sweep.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (OUT / "e1_frame_diffs.json").write_text(json.dumps(frame_diffs, indent=2), encoding="utf-8")

    first_5c = next((run["first"] for run in runs if run["category"] == "5c"), None)
    # equivalence sweep offset k == save_and_cut(k): offsets inside the write window
    write_offsets = [d["offset"] for d in frame_diffs]
    # first write, first 5c, last write (no writes at all: first and last offset)
    check = sorted({write_offsets[0], first_5c if first_5c is not None else write_offsets[-1],
                    write_offsets[-1]}) if write_offsets else [0, max_offset]
    eq = equivalence(srams, check)
    # the hook run covers every stepped frame up to the one producing the last SRAM write
    rf = routine_frames(syms, write_offsets[-1] if write_offsets else max_offset)
    (OUT / "e1_save_routine_frames.json").write_text(json.dumps(rf, indent=2), encoding="utf-8")

    state_info = make_state_5c(srams[first_5c]) if first_5c is not None else None
    t_end = time.perf_counter()

    summary = {
        "max_offset": max_offset, "fps": FPS,
        "baseline_all_ff": baseline == b"\xff" * N.SRAM_SIZE,
        "runs": [{k: v for k, v in run.items()} for run in runs],
        "first_5c": first_5c,
        "unique_srams_classified": len(cache),
        "screen_events": {
            "yes_no_gone_first_offset": next((k for k, s in enumerate(screen)
                                              if not s["yes_no_on_screen"]), None),
            "save_prompt_gone_first_offset": next((k for k, s in enumerate(screen)
                                                   if not s["save_prompt_on_screen"]), None),
            "saving_first_offset": next((k for k, s in enumerate(screen)
                                         if s["saving_on_screen"]), None),
            "saved_first_offset": next((k for k, s in enumerate(screen)
                                        if s["saved_on_screen"]), None),
        },
        "determinism": determinism,
        "equivalence_save_and_cut": eq,
        "state_5c": state_info,
        "timing_seconds": {"sweep": round(t_sweep - t_start, 1),
                           "classify": round(t_classify - t_sweep, 1),
                           "total": round(t_end - t_start, 1)},
    }
    (OUT / "e1_sweep.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                       encoding="utf-8")
    for run in runs:
        print(f"{run['category']:>5}: offsets {run['first']}-{run['last']} "
              f"({run['frames']} frames, {run['seconds']} s)")
    print(json.dumps({k: summary[k] for k in ("first_5c", "screen_events", "determinism",
                                              "equivalence_save_and_cut", "timing_seconds")},
                     indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-offset", type=int, default=600)
    main(ap.parse_args().max_offset)
