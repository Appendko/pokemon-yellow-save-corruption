"""Boot with a given SRAM and classify the outcome.

Rule (cited by E1):
  'destroyed' on boot                  -> 5a
  main menu without CONTINUE           -> none
  CONTINUE -> in game, wPartyCount==0  -> 5b  (normal full save: party is empty at this point)
  CONTINUE -> in game, wPartyCount==FF -> 5c
  anything else                        -> other
  (including a boot that hangs, or CONTINUE that never reaches a controllable
   overworld; then "error" is set)

"In game" = after CONTINUE and A on the save-info box, the overworld loop polls the
joypad with input enabled and no box on screen (actions.game.wait_overworld).
party_count / num_bag_items / dex_seen / dex_owned are None when the game was not entered.
"""
from __future__ import annotations

from actions.core import (ActionTimeout, hold_until, select_menu_item, wait_overworld,
                          wait_until)
from actions.game import boot_to_main_menu
from mem import names as N
from mem.layouts import popcount


def _result(category: str, emu, **extra) -> dict:
    return {"category": category, "party_count": None, "num_bag_items": None,
            "dex_seen": None, "dex_owned": None, "screen": emu.screen_text(), **extra}


def classify_sram(sram: bytes) -> dict:
    from emu.pyboy_backend import open_emu
    emu = open_emu(sram=sram)
    try:
        try:
            boot = boot_to_main_menu(emu)
            if boot == "destroyed":
                return _result("5a", emu)
            if boot == "new_only":
                return _result("none", emu)
            select_menu_item(emu, "CONTINUE")
            # DisplayContinueGameInfo box (PLAYER/BADGES/POKéDEX/TIME); its input loop
            # reads hJoyHeld (engine/menus/main_menu.asm .inputLoop), so hold A.
            wait_until(emu, lambda: emu.has_text("PLAYER"), max_frames=300)
            hold_until(emu, "a", lambda: not emu.has_text("PLAYER"), max_frames=120)
            wait_overworld(emu, max_frames=1500)
        except ActionTimeout as e:
            return _result("other", emu, error=str(e))
        pc = emu.u8(N.W_PARTY_COUNT)
        return {
            "category": {0x00: "5b", 0xFF: "5c"}.get(pc, "other"),
            "party_count": pc,
            "num_bag_items": emu.u8(N.W_NUM_BAG_ITEMS),
            "dex_seen": popcount(emu.read(N.W_POKEDEX_SEEN, N.DEX_FLAG_BYTES)),
            "dex_owned": popcount(emu.read(N.W_POKEDEX_OWNED, N.DEX_FLAG_BYTES)),
            "screen": emu.screen_text(),
        }
    finally:
        emu.close()
