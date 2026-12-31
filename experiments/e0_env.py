"""E0: environment check. Data only."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from actions import game as G
from emu.pyboy_backend import open_emu, symbols
from mem import names as N
from mem.layouts import sram_sections
from mem.text import decode

OUT = config.ROOT / "results"
STATES = config.ROOT / "states"
BANK = 0x2000


def non_ff_regions(sram: bytes, syms) -> list[dict]:
    """Runs of non-0xFF bytes, labelled with the sram_sections that contain them
    (raw bank/offset where no section covers them)."""
    secs = sram_sections(syms)
    runs, i = [], 0
    while i < len(sram):
        if sram[i] == 0xFF:
            i += 1
            continue
        j = i
        while j < len(sram) and sram[j] != 0xFF and j // BANK == i // BANK:
            j += 1
        bank, off = divmod(i, BANK)
        addr = 0xA000 + off
        sec = next((s["name"] for s in secs
                    if s["bank"] == bank and s["start"] <= addr < s["end"]), None)
        runs.append({"bank": bank, "offset": off, "addr": f"${addr:04X}", "length": j - i,
                     "section": sec, "values": sram[i:j][:16].hex()})
        i = j
    return runs


def main() -> None:
    res: dict = {"rom_sha1": config.sha1_of(config.DEFAULT.rom_path)}
    config.verify_rom()
    syms = symbols()
    res["missing_symbols"] = [n for n in N.REQUIRED_SYMBOLS if n not in syms]

    emu = open_emu(sram=bytes(N.SRAM_SIZE))           # start from all-zero SRAM
    G.delete_save(emu)
    sram = emu.dump_sram()
    (OUT / "e0_sram_after_delete.bin").write_bytes(sram)
    res["sram_after_delete"] = {
        "all_ff": sram == b"\xff" * N.SRAM_SIZE,
        "non_ff_count": sum(1 for b in sram if b != 0xFF),
        "non_ff_first": next((i for i, b in enumerate(sram) if b != 0xFF), None),
        "non_ff_regions": non_ff_regions(sram, syms),
    }
    res["boot_after_delete"] = G.boot_to_main_menu(emu)
    emu.save_state(STATES / "after_delete.state")

    G.set_text_speed_fast(emu)
    G.new_game(emu)
    G.goto_save_point(emu)
    emu.save_state(STATES / "before_save.state")
    emu.screenshot(OUT / "e0_before_save.png")
    res["known_vars"] = {
        "wPlayerName": decode(emu.read(N.W_PLAYER_NAME, 11)),
        "wCurMap": f"0x{emu.u8(N.W_CUR_MAP):02X}",
        "wPartyCount": emu.u8(N.W_PARTY_COUNT),
        "wNumBagItems": emu.u8(N.W_NUM_BAG_ITEMS),
        "wPlayerMoney": emu.read(N.W_PLAYER_MONEY, 3).hex(),
        "wOptions&0F": emu.u8(N.W_OPTIONS) & 0x0F,
    }
    res["expected_known_vars"] = {
        "wPlayerName": "YELLOW", "wCurMap": f"0x{N.MAP_REDS_HOUSE_1F:02X}",
        "wPartyCount": 0, "wNumBagItems": 0, "wPlayerMoney": "003000",
        "wOptions&0F": N.TEXT_DELAY_FAST,
    }
    res["known_vars_match"] = sum(res["known_vars"][k] == v
                                  for k, v in res["expected_known_vars"].items())
    emu.close()

    hashes = []
    for _ in range(2):
        e = open_emu("before_save")
        e.step(600)
        hashes.append(e.wram_hash())
        e.close()
    res["determinism"] = {"hashes": hashes, "equal": hashes[0] == hashes[1]}

    (OUT / "e0_env.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
