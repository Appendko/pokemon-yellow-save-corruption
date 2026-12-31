"""Single source of truth for symbol names and game constants.
If pokeyellow renames something, change it HERE only (E0 checks every name)."""

W_TILEMAP = "wTileMap"
W_PLAYER_NAME = "wPlayerName"
W_RIVAL_NAME = "wRivalName"
W_PARTY_COUNT = "wPartyCount"
W_PARTY_SPECIES = "wPartySpecies"
W_PARTY_MONS = "wPartyMons"
W_PARTY_MON_OT = "wPartyMonOT"
W_PARTY_MON_NICKS = "wPartyMonNicks"
W_POKEDEX_OWNED = "wPokedexOwned"
W_POKEDEX_SEEN = "wPokedexSeen"
W_NUM_BAG_ITEMS = "wNumBagItems"
W_BAG_ITEMS = "wBagItems"
W_PLAYER_MONEY = "wPlayerMoney"
W_CUR_MAP = "wCurMap"
W_LAST_MAP = "wLastMap"
W_CUR_MAP_TILESET = "wCurMapTileset"
W_X_COORD = "wXCoord"
W_Y_COORD = "wYCoord"
W_WALK_COUNTER = "wWalkCounter"
W_JOY_IGNORE = "wJoyIgnore"
W_STATUS_FLAGS5 = "wStatusFlags5"
W_OPTIONS = "wOptions"
W_CURRENT_MENU_ITEM = "wCurrentMenuItem"
W_LIST_SCROLL_OFFSET = "wListScrollOffset"
W_ITEM_QUANTITY = "wItemQuantity"
W_LIST_MENU_ID = "wListMenuID"
W_LIST_COUNT = "wListCount"  # list length copied from the list's first byte (DisplayListMenuID)
W_MENU_ITEM_TO_SWAP = "wMenuItemToSwap"
W_TOP_MENU_ITEM_X = "wTopMenuItemX"
W_MAX_ITEM_QUANTITY = "wMaxItemQuantity"

S_PLAYER_NAME = "sPlayerName"
S_MAIN_DATA = "sMainData"
S_MAIN_DATA_CHECKSUM = "sMainDataCheckSum"

# ROM routines (exec hooks)
JOYPAD_OVERWORLD = "JoypadOverworld"  # home/overworld.asm: polled only when the player can act
JOYPAD_LOW_SENSITIVITY = "JoypadLowSensitivity"  # home/joypad2.asm: HandleMenuInput's poll
# home/joypad2.asm: a text prompt's A/B wait (also polls via JoypadLowSensitivity)
WAIT_FOR_TEXT_SCROLL_BUTTON_PRESS = "WaitForTextScrollButtonPress"

REQUIRED_SYMBOLS = (
    W_TILEMAP, W_PLAYER_NAME, W_RIVAL_NAME, W_PARTY_COUNT, W_PARTY_SPECIES, W_PARTY_MONS,
    W_PARTY_MON_OT, W_PARTY_MON_NICKS, W_POKEDEX_OWNED, W_POKEDEX_SEEN,
    W_NUM_BAG_ITEMS, W_BAG_ITEMS, W_PLAYER_MONEY, W_CUR_MAP, W_LAST_MAP,
    W_CUR_MAP_TILESET, W_X_COORD, W_Y_COORD, W_WALK_COUNTER, W_JOY_IGNORE,
    W_STATUS_FLAGS5,
    W_OPTIONS, W_CURRENT_MENU_ITEM, W_LIST_SCROLL_OFFSET, W_ITEM_QUANTITY,
    W_LIST_MENU_ID, W_LIST_COUNT, W_MENU_ITEM_TO_SWAP, W_TOP_MENU_ITEM_X,
    W_MAX_ITEM_QUANTITY, S_PLAYER_NAME, S_MAIN_DATA, S_MAIN_DATA_CHECKSUM,
    JOYPAD_OVERWORLD, JOYPAD_LOW_SENSITIVITY, WAIT_FOR_TEXT_SCROLL_BUTTON_PRESS,
)

# constants/map_constants.asm (verified in Task 3 Step 1)
MAP_REDS_HOUSE_1F = 0x25
MAP_REDS_HOUSE_2F = 0x26
MAP_HALL_OF_FAME = 0x76

TEXT_DELAY_FAST = 1
ITEMLISTMENU = 3  # wListMenuID for the start-menu bag (constants/list_constants.asm)
LIST_MENU_CURSOR_X = 5  # wTopMenuItemX of list menus (home/list_menu.asm); start menu uses $0b
QTY_TIMES_TILE = 0xF1   # the quantity chooser's x sign, drawn at (16,10) (DisplayChooseQuantityMenu)
# wStatusFlags5 bits (constants/ram_constants.asm)
BIT_DISABLE_JOYPAD = 5           # _Joypad discards presses while set (wIgnoreInputCounter)
BIT_SCRIPTED_MOVEMENT_STATE = 7  # simulated joypad input in progress
TILEMAP_W, TILEMAP_H = 20, 18
PARTYMON_STRUCT_LENGTH = 0x2C
NAME_LENGTH = 11
DEX_FLAG_BYTES = 19
BAG_SLOT_SIZE = 2
BAG_MAX_SLOTS = 255
CURSOR_TILE = 0xED
SRAM_SIZE = 0x8000
SRAM_BANKS = 4
SRAM_BANK_SIZE = 0x2000
