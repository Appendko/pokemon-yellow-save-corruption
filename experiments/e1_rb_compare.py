"""E1 add-on: Yellow-side timing check for the pokered vs pokeyellow save-path comparison.
Data only (conclusions go to notes/FINDINGS.md).

Same checkpoint and inputs as experiments/e1_cut_sweep.py (states/before_save.state,
save_until_yes, A held on stepped frames 0-1, offset 0 = first stepped frame with A
held on YES). Exec hooks record in which stepped frame (k -> k+1, "offset k") each
routine on the path from YES to "Saving..." is entered. DelayFrames loops back to its
own entry, so every iteration is a hit; register C is recorded (the remaining count).

Only Yellow is run: no Red/Blue ROM is available; the R/B side is source-only.

Output: results/e1_rb_compare_yellow.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from emu.pyboy_backend import open_emu, symbols

ROUTINES = ["TwoOptionMenu_RestoreScreenTiles", "DelayFrames", "SaveGameData",
            "DisableSRAM", "PrintText", "PrintLetterDelay"]
A_HOLD_FRAMES = 2
N_FRAMES = 50


def main() -> None:
    syms = symbols()
    emu = open_emu("before_save")
    hits: list[dict] = []
    f0 = None

    def make_cb(name):
        def cb():
            if f0 is None:
                return
            h = {"routine": name, "offset": emu.frame - f0}
            if name == "DelayFrames":
                h["C"] = emu.regs()["C"]
            hits.append(h)
        return cb

    flags_addr = syms.addr("wLetterPrintingDelayFlags")
    try:
        before = {"wLetterPrintingDelayFlags": emu.u8(flags_addr),
                  "wSaveFileStatus": emu.u8(syms.addr("wSaveFileStatus")),
                  "wOptions": emu.u8(syms.addr("wOptions"))}
        for name in ROUTINES:
            s = syms[name]
            emu.add_exec_hook(s.bank, s.addr, make_cb(name))
        f0 = G.save_until_yes(emu)
        at_yes = {"wLetterPrintingDelayFlags": emu.u8(flags_addr)}
        per_frame = []
        emu.hold("a")
        for k in range(N_FRAMES):
            if k == A_HOLD_FRAMES:
                emu.release_all()
            emu.step(1)
            per_frame.append({"offset": k + 1,
                              "wLetterPrintingDelayFlags": emu.u8(flags_addr),
                              "yes_no_on_screen": emu.has_text("YES") and emu.has_text("NO"),
                              "saving_on_screen": emu.has_text("Saving")})
        for name in ROUTINES:
            s = syms[name]
            emu.remove_exec_hook(s.bank, s.addr)
    finally:
        emu.close()

    out = {
        "frame0_definition": "offset 0 = first stepped frame with A held on YES",
        "hit_offset_meaning": "entered during stepped frame k -> k+1 (visible on screen/SRAM at offset k+1)",
        "symbols": {n: f"{syms[n].bank:02x}:{syms[n].addr:04x}" for n in ROUTINES},
        "checkpoint_values": before,
        "at_yes": at_yes,
        "hits": hits,
        "per_frame": per_frame,
    }
    path = config.ROOT / "results" / "e1_rb_compare_yellow.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
