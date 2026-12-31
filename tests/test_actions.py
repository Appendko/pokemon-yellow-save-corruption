import pytest
from actions.core import tap, wait_until, mash_until, select_menu_item, ActionTimeout
from mem import names as N

pytestmark = pytest.mark.rom


@pytest.fixture
def emu():
    from emu.pyboy_backend import open_emu
    e = open_emu()
    yield e
    e.close()


def test_wait_until_timeout(emu):
    with pytest.raises(ActionTimeout):
        wait_until(emu, lambda: False, max_frames=5)


def test_boot_to_main_menu_and_select_option(emu):
    # fresh SRAM is not a valid save -> main menu shows NEW GAME / OPTION
    mash_until(emu, "start", lambda: emu.has_text("NEW GAME"), max_frames=4000)
    select_menu_item(emu, "OPTION")
    wait_until(emu, lambda: emu.has_text("TEXT SPEED"), max_frames=120)


def test_new_game_reaches_2f_with_fast_text(emu):
    from actions import game as G
    G.boot_to_main_menu(emu)
    G.set_text_speed_fast(emu)
    G.new_game(emu)
    assert emu.u8(N.W_CUR_MAP) == N.MAP_REDS_HOUSE_2F
    assert emu.u8(N.W_OPTIONS) & 0x0F == N.TEXT_DELAY_FAST
    assert emu.u8(N.W_PARTY_COUNT) == 0


def test_goto_save_point_reaches_1f(emu):
    from actions import game as G
    G.boot_to_main_menu(emu)
    G.set_text_speed_fast(emu)
    G.new_game(emu)
    G.goto_save_point(emu)
    assert emu.u8(N.W_CUR_MAP) == N.MAP_REDS_HOUSE_1F


def test_full_save_classifies_as_5b(emu):
    from actions import game as G
    from actions.classify import classify_sram
    G.boot_to_main_menu(emu)
    G.set_text_speed_fast(emu)
    G.new_game(emu)
    G.goto_save_point(emu)
    sram = G.save_and_cut(emu, frame_offset=900)   # well after "saved the game"
    r = classify_sram(sram)
    assert r["category"] == "5b", r


def test_untouched_sram_classifies_as_none():
    from actions.classify import classify_sram
    assert classify_sram(b"\xff" * N.SRAM_SIZE)["category"] == "none"


# ---- shared save-point checkpoint (built once per module from power-on) ------
@pytest.fixture(scope="module")
def save_point(tmp_path_factory):
    from emu.pyboy_backend import open_emu
    from actions import game as G
    e = open_emu()
    G.boot_to_main_menu(e)
    G.set_text_speed_fast(e)
    G.new_game(e)
    G.goto_save_point(e)
    path = tmp_path_factory.mktemp("states") / "save_point.state"
    e.save_state(path)
    e.close()
    return path


def test_save_and_cut_frame0_contract_and_determinism(emu, save_point):
    from actions import game as G
    emu.load_state(save_point)
    before = emu.dump_sram()
    emu.load_state(save_point)
    assert G.save_and_cut(emu, frame_offset=0) == before   # A not yet handled at frame 0
    runs = []
    for _ in range(2):
        emu.load_state(save_point)
        runs.append(G.save_and_cut(emu, frame_offset=30))   # inside the SRAM write window
    assert runs[0] == runs[1]
    assert runs[0] != before
    with pytest.raises(ValueError):
        G.save_and_cut(emu, frame_offset=-1)


# test-only bag contents (ids: constants/item_constants.asm)
MASTER_BALL, ULTRA_BALL, GREAT_BALL, POKE_BALL, HM01, ANTIDOTE, POTION = (
    0x01, 0x02, 0x03, 0x04, 0xC4, 0x0B, 0x14)
BAG = [(MASTER_BALL, 1), (ULTRA_BALL, 2), (GREAT_BALL, 3), (POKE_BALL, 4),
       (POTION, 5), (ANTIDOTE, 6), (HM01, 1)]


def _stock_bag(emu, items):
    from mem.layouts import bag_slot_addr
    emu.write(N.W_NUM_BAG_ITEMS, len(items))
    for i, (it, q) in enumerate(items):
        a, qa = bag_slot_addr(emu.symbols, i)
        emu.write(a, it)
        emu.write(qa, q)
    a, _ = bag_slot_addr(emu.symbols, len(items))
    emu.write(a, 0xFF)


def test_bag_scroll_swap_toss(emu, save_point):
    from actions import game as G
    emu.load_state(save_point)
    _stock_bag(emu, BAG)
    G.open_bag(emu)
    assert G.read_bag(emu) == BAG
    assert G.scroll_bag_to(emu, 6) == []        # scrolls past the 3 visible rows
    assert G.bag_cursor_slot(emu) == 6 and emu.has_text("HM01")
    assert G.scroll_bag_to(emu, 0) == []
    G.swap_items(emu, 1, 4)
    exp = list(BAG)
    exp[1], exp[4] = exp[4], exp[1]
    assert G.read_bag(emu) == exp
    screen = G.toss(emu, 5, 4)                   # ANTIDOTE x6 -> x2
    assert any("Threw away" in r for r in screen)
    exp[5] = (ANTIDOTE, 2)
    assert G.read_bag(emu) == exp
    with pytest.raises(ActionTimeout) as ei:
        G.toss(emu, 6, 1)                        # HM: no quantity, refused
    assert "too important" in str(ei.value)
    G.close_menus(emu)
    assert emu.u8(N.W_CUR_MAP) == N.MAP_REDS_HOUSE_1F


# glitch item 0x89: its "name" (read past ItemNames) holds a text-prompt control
# character, so redrawing a list that shows it waits in WaitForTextScrollButtonPress
# (observed in E2 at bag slot 27 after the 6a party swap).
GLITCH_PROMPT_ITEM = 0x89


def test_bag_scroll_answers_prompts_in_glitch_names(emu, save_point):
    from actions import game as G
    emu.load_state(save_point)
    bag = [(POTION, 5)] * 4 + [(GLITCH_PROMPT_ITEM, 1)] + [(ANTIDOTE, 6)] * 4
    _stock_bag(emu, bag)
    G.open_bag(emu)
    log = G.scroll_bag_to(emu, 8)                # window 5..8: slot 4 scrolled past
    assert G.bag_cursor_slot(emu) == 8 and G.bag_list_open(emu)
    assert log and all(e.startswith("prompt:") for e in log)
    screen = G.toss(emu, 8, 1)                   # window 5..8 has no glitch item
    assert any("Threw away" in r for r in screen)
    assert G.read_bag(emu)[8] == (ANTIDOTE, 5)
    G.scroll_bag_to(emu, 0)
    assert G.bag_cursor_slot(emu) == 0
    G.close_menus(emu)
    assert emu.u8(N.W_CUR_MAP) == N.MAP_REDS_HOUSE_1F


def test_toss_answers_prompt_in_redraw(emu, save_point):
    from actions import game as G
    from actions.core import menu_tap
    emu.load_state(save_point)
    bag = [(POTION, 5)] * 4 + [(GLITCH_PROMPT_ITEM, 1)] + [(ANTIDOTE, 6)] * 4
    _stock_bag(emu, bag)
    G.open_bag(emu)
    log: list[str] = []
    screen = G.toss(emu, 5, 1, log=log)          # window 3..6 shows the glitch item
    assert any("Threw away" in r for r in screen)
    assert any("after toss" in e for e in log)  # the redraw after "Threw away" prompted
    assert G.read_bag(emu)[5] == (ANTIDOTE, 5)
    # toss returned with the list itself polling: a DOWN press now moves the cursor
    before = G.bag_cursor_slot(emu)
    menu_tap(emu, "down")
    assert G.bag_list_open(emu) and G.bag_cursor_slot(emu) == before + 1


def test_classify_boot_hang_is_other(monkeypatch):
    import actions.classify as C

    def hang(emu):
        raise ActionTimeout("boot hung")
    monkeypatch.setattr(C, "boot_to_main_menu", hang)
    r = C.classify_sram(b"\xff" * N.SRAM_SIZE)
    assert r["category"] == "other" and "boot hung" in r["error"]


def test_new_game_custom_rival_name_typed_on_naming_screen(emu):
    # "?" (symbol row), space, lower-case "b" (page switch), "LUE" back on the upper page
    from actions import game as G
    name = bytes([0xE6, 0x7F, 0xA1, 0x8B, 0x94, 0x84])
    G.boot_to_main_menu(emu)
    G.set_text_speed_fast(emu)
    log = []
    G.new_game(emu, rival=name, naming_log=log)
    assert emu.u8(N.W_CUR_MAP) == N.MAP_REDS_HOUSE_2F
    assert emu.read(N.W_RIVAL_NAME, 7) == name + b"\x50"
    assert [e["page"] for e in log[:6]] == ["upper", "upper", "lower", "upper", "upper", "upper"]
    assert log[-1] == {"submit": "start"}
