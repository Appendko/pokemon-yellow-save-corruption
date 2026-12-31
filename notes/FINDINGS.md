# FINDINGS

規則：每條結論都附 `results/` 證據路徑。推測要標「推測」，不知道的事列在「未解」。

## E0 環境驗證
- ROM SHA1 = cc7d03262ebfaf2f06772c1a480c7d9d5f4a38e1 與預期一致；`missing_symbols` 為空。證據：results/e0_env.json
- H1（刪檔把 SRAM 全填 0xFF）：從全 0x00 的 SRAM 開機並執行 delete_save 後，`all_ff` = true，`non_ff_count` = 0（32768 位元組皆為 0xFF）。證據：results/e0_sram_after_delete.bin、results/e0_env.json
- 刪檔後的 boot_to_main_menu 回傳 `new_only`（主選單只有 NEW GAME，未出現 "destroyed" 文字）。證據：results/e0_env.json
- 已知變數 6/6 與預期相符（wPlayerName=YELLOW、wCurMap=0x25、wPartyCount=0、wNumBagItems=0、wPlayerMoney=003000、wOptions&0F=1）。證據：results/e0_env.json
- 確定性：從 before_save 檢查點各跑 600 幀兩次，WRAM+SRAM 的 SHA1 相同（f305cb9e…1637）。證據：results/e0_env.json
- 檢查點：states/after_delete.state、states/before_save.state（1F、可移動、text speed FAST）；截圖 results/e0_before_save.png
- PyBoy 2.9.0：`memory[bank, 0xA000:0xC000]` 讀取卡匣 RAM 會丟 PyBoyOutOfBoundsException（end 不可為 0xC000） → `dump_sram`/`load_sram` 每個 bank 用 `[0xA000:0xBFFF]` 切片加最後一個位元組 `[0xBFFF]` 單獨處理（4 bank 全部可讀寫，約 0 秒）。
- PyBoy 2.9.0：`screen.image` 需要 Pillow，預設環境沒裝（Missing dependency Pillow） → 安裝 pillow 並寫入 requirements.txt / requirements.lock。
- PyBoy 2.9.0：`save_state`/`load_state` 已包含卡匣 RAM（證據：tests/test_pyboy_backend.py::test_state_restores_sram） → 不需要 `.sram` 附屬檔。
## E1 斷電掃描
方法：全部從 states/before_save.state 出發；save_until_yes 後在 YES 上按住 A 的那一幀為 offset 0，offset k = 前進 k 幀後的 SRAM（等同 `save_and_cut(k)`，A 按住 2 幀後放開）。每幀 dump SRAM → 用該 SRAM 開機 → classify_sram 分類（相同 SRAM 用快取，600 幀只有 7 種不同 SRAM）。斷電為「幀結束時乾淨停下」的理想化模型（規格 §7）。證據：experiments/e1_cut_sweep.py、results/e1_sweep.json、results/e1_sweep.csv
- 等價性：sweep 的 offset 26、31、38 與 `save_and_cut(26/31/38)` 的 SRAM 逐位元組相同。證據：results/e1_sweep.json `equivalence_save_and_cut`
- 確定性：同一腳本內從 before_save 獨立跑兩次掃描，offset 0–600 的 SRAM 序列 SHA1 相同（f75f32b1…1162，equal = true）。證據：results/e1_sweep.json `determinism`

### 幀 → 類別 runs（offset 0–600）
| 類別 | offset | 幀數 | 秒（59.73 fps） |
|---|---|---|---|
| none（主選單只有 NEW GAME） | 0–25 | 26 | 0.435 |
| 5a（file data is destroyed） | 26–30 | 5 | 0.084 |
| **5c**（wPartyCount = 0xFF） | **31–34** | **4** | **0.067** |
| 5a | 35–37 | 3 | 0.050 |
| 5b（wPartyCount = 0） | 38–600 | 563 | 9.43（至掃描終點） |

證據：results/e1_sweep.json `runs`、results/e1_sweep.csv
- 5c 時間窗：offset 31–34，寬 4 幀 ≈ 0.067 秒。
- 畫面時間點（wTileMap 文字；LCD 會在下一次 BG map 傳送才顯示，可能再晚 1–幾幀）：YES/NO 框消失 = offset 16；「Would you like to SAVE the game?」被清掉 = offset 38（剛好是 5b 開始的幀）；畫面出現 Saving 字樣 = 46；"saved" 出現 = 192。證據：results/e1_sweep.json `screen_events`、results/e1_sweep.csv 的 *_on_screen 欄、results/e1_screens/
- 換句話說，人手的目標區間「YES/NO 消失後、SAVING... 出現前」= offset 16–45（30 幀 ≈ 0.50 秒），裡面依序包含 none(16–25)、5a(26–30)、5c(31–34)、5a(35–37)、5b(38–45)。

### 每一類的 SRAM（相對全 0xFF）與逐幀寫入
- 基準（before_save 檢查點的 SRAM）不是全 0xFF：bank0 sSpriteBuffer0/1/2 各有 392 bytes 非 FF，其餘全 FF。證據：results/e1_sweep.json `runs[*].non_ff_vs_all_ff_*`、results/e1_sram/0000_none.bin。原始碼中 sSpriteBuffer0–2 是圖片解壓縮的工作區（pokeyellow home/uncompress.asm:53-65、home/pics.asm:92-97），不在 sGameData 範圍內。
- 整個掃描（offset 0–600）中，bank0（sSpriteBuffer0–2、sHallOfFame）、bank1 $A000-$A597（unlabeled）、bank2/bank3（sBox1–12 與 box checksum）和檢查點相比都沒有改變：results/e1_sweep.csv 的 `diff_vs_baseline` 欄 601 列中只出現 bank1 的 sPlayerName、sMainData、sSpriteData、sPartyData、sCurBoxData、sTileAnimations、sMainDataCheckSum。證據：results/e1_sweep.csv、results/e1_frame_diffs.json
- 逐幀 SRAM 變化（PyBoy 沒有寫入 hook，以逐幀 diff 代替，解析度 = 1 幀；未列出的幀 SRAM 不變）。證據：results/e1_frame_diffs.json

| offset | 寫入（bytes 變化數） | 開機類別 |
|---|---|---|
| 26 | sPlayerName 11、sMainData 1409 | 5a |
| 27 | sMainData 504、sSpriteData 495、sCurBoxData 186 | 5a |
| 28 | sCurBoxData 935、sTileAnimations 1 | 5a |
| 31 | sMainDataCheckSum 1 | 5c |
| 35 | sPartyData 403 | 5a |
| 38 | sMainDataCheckSum 1 | 5b |

- 各類別 bank1 狀態：none = bank1 全 FF；5a(26–30) = 名字＋主資料（寫到一半或寫完）但 checksum 仍是 FF；5c = sPlayerName、sMainData、sSpriteData、sCurBoxData、sTileAnimations、sMainDataCheckSum 已寫，**sPartyData（404 bytes）全部仍為 0xFF**；5a(35–37) = sPartyData 已寫、checksum 還是舊值；5b = 全部寫完、checksum 更新。證據：results/e1_sram/0031_5c.bin、0034_5c_last.bin、0035_5a.bin、0038_5b.bin、results/e1_sweep.json
- 存檔 routine 進入幀（exec hook，同一流程另跑一次；hit 在 offset k 表示在第 k→k+1 幀執行，寫入在 offset k+1 的 SRAM 才看得到）：SaveGameData/SaveMainData 25、其中的 CalcCheckSum 27、DisableSRAM 30；SaveCurrentBoxData 30、CalcCheckSum 31、DisableSRAM 34；SavePartyAndDexData 34、CalcCheckSum 34、DisableSRAM 37。和上表的寫入幀一致（SaveCurrentBoxData 重寫的是相同內容和相同 checksum，所以 diff 看不到）。證據：results/e1_save_routine_frames.json

### 「5c 為什麼能通過 checksum」
- 讀檔只有一個 checksum：`LoadMainData`/`LoadCurrentBoxData`/`LoadPartyAndDexData` 都是對 `sGameData`～`sGameDataEnd` 整段算 `CalcCheckSum`，再和 `sMainDataCheckSum` 比（pokeyellow engine/menus/save.asm:32-121；不符 → `CheckSumFailed` → `TryLoadSaveFile.badsum` 印 FileDataDestroyedText，save.asm:1-26）。
- `sGameData` 這段依序是 sPlayerName、sMainData、sSpriteData、**sPartyData**、sCurBoxData、sTileAnimations，checksum 緊接在後（ram/sram.asm:16-24）。也就是說 party 區也在同一個 checksum 範圍內。
- 存檔順序 `SaveGameData` = `SaveMainData` → `SaveCurrentBoxData` → `SavePartyAndDexData`（save.asm:274-279）。`SaveMainData` 寫完名字、主資料、sprite、box 之後，就對**當下的** sGameData（其中 sPartyData 還是刪檔留下的 0xFF）算 checksum 並寫入 sMainDataCheckSum（save.asm:200-231，checksum 在 226-229）。所以從這一刻起，「party 全 FF」的 SRAM 本身就是一份 checksum 正確的存檔 → 5c。
- `SavePartyAndDexData` 先寫 sPartyData（save.asm:252-255），最後才重算 checksum（save.asm:267-270）；中間斷電 = party 已變、checksum 是舊的 → 5a（offset 35–37）；checksum 寫完 → 5b。
- 讀 5c 時 `LoadPartyAndDexData` 把全 FF 的 sPartyData 複製到 wPartyDataStart（save.asm:112-115），所以 wPartyCount = 0xFF、wPartySpecies 全 FF（state_5c 實測 wPartySpecies[0..6] = FF，results/e1_sweep.json `state_5c.reload_wPartySpecies_0_6`）。
- offset 0–25 是 none 而不是 5a：`CheckForPlayerNameInSRAM` 在 sPlayerName 的 11 bytes 裡找不到 '@'（全 FF）就當作沒有存檔，不呼叫 TryLoadSaveFile（engine/menus/main_menu.asm:8-11、275-300）。名字在 offset 26 寫入後才會進入 checksum 檢查。
- 證據：results/e1_frame_diffs.json、results/e1_save_routine_frames.json、results/e1_sram/0031_5c.bin

### 5c 的數值與檢查點
- 5c（offset 31 的 SRAM）開機：party_count = 0xFF、num_bag_items = 0、dex_seen = 0、dex_owned = 0。證據：results/e1_sweep.json `runs[2].classify_first`
- 原因（原始碼）：圖鑑旗標與 wNumBagItems 位於 wMainDataStart 開頭（ram/wram.asm:1923-1931），屬於 sMainData，已由 SaveMainData 從 WRAM（新遊戲：0）寫入；只有 sPartyData 是 FF。
- states/state_5c.state：offset 31 的 SRAM 開機 → CONTINUE → 進入遊戲、wait_overworld 確認可移動時存下；地圖 0x25（Red's house 1F）(7,1)；重新載入後仍可移動、wPartyCount = 0xFF。截圖 results/e1_state_5c.png（皮卡丘沒有跟在身後）。證據：results/e1_sweep.json `state_5c`

### 模型檢驗（規格 §7）
- 判定依據：時間順序。使用者表示筆記是即時的體感判斷、沒有計時，可能有誤，因此窗寬無法用使用者經驗檢驗，模型檢驗只依時間順序判定。
- 順序：none → 5a → 5c → 5a → 5b。符合「5a → 5c → 5b」的預期，並有兩個可以由原始碼解釋的變體：(1) 最前面的 none（名字還沒寫入，見上）；(2) 5c 和 5b 之間又出現 3 幀 5a（SavePartyAndDexData 寫 party 後、重算 checksum 前）。結論：**模型檢驗通過**（依時間順序）。證據：results/e1_sweep.json `runs`
- 5c 寬 4 幀 ≈ 0.067 秒，位於「YES/NO 消失（16）→ 畫面出現 Saving 字樣（46）」這 30 幀（≈ 0.50 秒）之中。和人手經驗的比較：**無法以使用者經驗驗證（筆記為體感判斷）**；外部來源記載成功窗 4 幀，與模型一致（見下方「外部參照」，非本專案證據）。
- 模型預測、與筆記不同、尚未驗證：YES/NO 消失後的前 10 幀（offset 16–25）斷電，模型預測開機後主選單只有 NEW GAME（沒有 CONTINUE），而不是筆記 (5a) 所說的 "destroyed"。可以日後在其他模擬器或真機上檢驗（列入未解）。
- 模型中的另一個時間點：5b 從 offset 38 開始，也就是「Would you like to SAVE the game?」的文字被清掉的那一幀，比畫面出現 Saving 字樣早 8 幀。證據：results/e1_sweep.json `screen_events`
### 外部參照（非本專案證據）
以下內容取自使用者提供的外部來源 https://glitchcity.wiki/wiki/SRAM_glitch ，只作為和本模型的比較，**不是 results/ 中的實驗證據**。
- 一致之處：
  - 成功窗：wiki 記載 4 幀、「不到 0.1 秒」；本模型 5c = offset 31–34，4 幀 ≈ 0.067 秒。
  - 太早：wiki 寫的是 "The file data is destroyed!" *may appear*（「可能出現」），並說這個訊息 "usually indicates the reset happened too early and will remove the Continue option"（「通常」修飾的是這個訊息代表什麼，不是太早時出現 destroyed 的頻率）；本模型的 5a = offset 26–30。
  - 太晚：wiki 記載隊伍不變（沒有初始 PM 時就是無法進入 PM 畫面）；本模型的 5b。
  - 成功：wiki 記載隊伍被 SRAM 中原有的隊伍資料取代，因此可得到擴張到 255 隻的隊伍；本模型中刪檔後的 party 區仍是 0xFF，讀檔後 wPartyCount = 0xFF。
- 不同之處：
  - wiki 說兩個畫面提示之間「大約 20 幀（依版本和情況略有不同）」；本模型是 30 幀（YES/NO 消失 offset 16 → Saving 字樣 offset 46）。wiki 同時涵蓋 Red/Blue/Yellow，Red/Blue 顯示 "Now saving..."，Yellow 顯示 "Saving..."。使用者推測 wiki 的數字反映的是 Red/Blue 或混合版本（推測、未驗證，列入未解）。
  - 本模型的 none（offset 16–25）和第二段 5a（offset 35–37）wiki 沒有提到。wiki 只說 destroyed 訊息「可能出現」（may appear），沒有說太早一定出現，所以不構成矛盾；wiki 說這個情況會移除 Continue 選項，也和本模型 none（主選單沒有 CONTINUE）的結果相容。

### 較早的路線紀錄（非本專案證據）
- 2008-04-30，gia 的 TAS（https://tasvideos.org/1958S ）：同樣用存檔中斷得到 255 隻隊伍和道具欄越界，圖鑑 152；把目前地圖改成 $76，再用野生戰鬥觸發傳送。已經用自訂勁敵名讓道具欄出現有效的道具，並拿其中一個字改地圖值。作者說明把存檔中斷的發現歸功於 Chamale，ZZAZZ glitch 與道具欄越界歸功於 hanzou。
- 2010-07-30，p4wn3r（Anonymous3892）的 TAS（https://tasvideos.org/2771S ）：不出家門，用道具交換把 warp 目的地（$D3B1）改成 $76。
- 2012-07-01，Glitch City Laboratories 論壇（https://archives.glitchcity.info/forums/board-107/thread-6472/page-0.html ，只讀了第 1 頁）：和筆記 (6b) 幾乎相同的步驟，包括「？6」的道具、GREAT BALL 下面的 MASTER BALL、丟 68 個、走出家門；PM 交換寫的是 2↔10、11↔9（筆記是 2↔11、10↔8，差異原因不明）。文中建議站在門口附近存檔。有人回報在實體卡帶上成功弄出損壞的存檔。

### E1 補充：pokered 與 pokeyellow 存檔流程原始碼比較（推論／原始碼估算）
目的：檢驗使用者推測「wiki 的約 20 幀來自 Red/Blue，R/B 和 Y 存檔流程的差異可以解釋約 10 幀」。兩個提示沿用上面的定義：提示 1 = YES/NO 框消失（Yellow offset 16），提示 2 = Saving 字樣出現（Yellow offset 46，tilemap 中出現完整的 "Saving"）；frame 0 = 在 YES 上按下 A 的那一幀。
- 來源：Y = pret/pokeyellow @ b452f2ab，R = pret/pokered @ 1982c0c7（**R/B 只有原始碼，本專案沒有 R/B ROM、沒有實測**）。Yellow 的時間由本專案實測：experiments/e1_rb_compare.py → results/e1_rb_compare_yellow.json（同一檢查點與輸入，exec hook 記錄各 routine 進入的 offset；DelayFrames 每圈都 hit，記錄暫存器 C）。
- 文字速度：before_save 檢查點 wOptions = 1（TEXT_DELAY_FAST），wSaveFileStatus = 1。證據：results/e1_rb_compare_yellow.json `checkpoint_values`；設定處 experiments/e0_env.py:61（G.set_text_speed_fast）。

| 步驟 | R（pokered） | Y（pokeyellow） | 幀數 | 差異 |
|---|---|---|---|---|
| 0. 在 YES 按 A → 選第一項後 `DelayFrames 15` → TwoOptionMenu_RestoreScreenTiles（= 提示 1） | engine/menus/text_box.asm:310、320-324、361-378 | engine/menus/text_box.asm:283、293-297、334-351 | Y 實測：DelayFrames(C=15) 在 offset 0 進入、RestoreScreenTiles 在 15 → 畫面 16 | 程式相同；在提示 1 之前，不影響兩個提示的間隔 |
| 1. 回到 SaveMenu 後的延遲 | **沒有**（save.asm:153-158 直接到 wSaveFileStatus 判斷） | **`ld c, 10` / `call DelayFrames`**（engine/menus/save.asm:146-147） | R 0；Y 10（實測 DelayFrames(C=10) 在 15 進入，SaveGameData 在 25） | **Y 多 10 幀** |
| 2. wSaveFileStatus 判斷 | save.asm:156-158（`dec a` / `jr z, .save`） | save.asm:148-150（`cp $1` / `jr z, .save`） | 0（wSaveFileStatus = 1，直接 .save，不呼叫 CheckPreviousSaveFile） | 相同 |
| 3. SaveGameData（SaveMainData → SaveCurrentBoxData → SavePartyAndDexData） | save.asm:290-295、208-288；CopyData home/copy.asm:15-24 | save.asm:274-279、200-272；CopyData home/copy.asm:13-34 | Y 實測 12（SaveGameData 25 → 最後一個 DisableSRAM 37）；R 估算約 13 | R 約多 1 幀（見下） |
| 4. 從存檔結束到提示 2 | ClearScreenArea + PlaceString "Now saving..."（save.asm:167-172，字串 :183-184） | PrintText SavingText（save.asm:159-160）→ home/window.asm:281-292：DisplayTextBoxID + UpdateSprites + Delay3，再由 TextCommandProcessor 逐字印 "Saving..."（data/text/text_4.asm:11-13） | R 估算 0；Y 實測 8（PrintText 37 → Delay3(C=3) 37–40 → 第一個字 40 → "Saving" 完整 46） | **Y 多 8 幀** |
| 合計（提示 1 → 提示 2） | | | R 估算約 13（約 12–14）；Y 實測 30 | **Y 多約 17 幀** |

- offset 的慣例：表中的「實測 X 在 k 進入」是 hit offset，指 routine 在第 k → k+1 幀之間被執行，結果要到 offset k+1 才在畫面／SRAM 上看得到（results/e1_rb_compare_yellow.json `hit_offset_meaning`）。所以 hit offset 15（DelayFrames(C=10)／RestoreScreenTiles）→ 25（SaveGameData）→ 37（最後一個 DisableSRAM、PrintText）→ 45（第 6 個字的 PrintLetterDelay）= 10 + 12 + 8 = 30 幀，對應畫面上的 16（YES/NO 消失）→ 46（完整 "Saving"），每個畫面 offset 都是 hit offset + 1。證據：results/e1_rb_compare_yellow.json `hits`
- 步驟 3 的估算（原始碼估算）：兩版的存檔資料大小相同。sram 配置相同（ram/sram.asm:16-24，兩版一致）；WRAM 的 wPartyDataStart～wBoxDataEnd 之間，唯一和大小有關的差異是 R 的 `ds 128`（R ram/wram.asm:1834）在 Y 換成固定補滿 128 bytes 的 Yellow 專用區（Y ram/wram.asm:2008-2087，`ds 128 - (...)`），其餘只是 `ds 1` 改名成 `db` 變數；sprite 資料兩版都是 15 個 struct（Y 第 15 個是皮卡丘）。Yellow 的大小（sym/pokeyellow.sym）：複製 = 名字 11 + 主資料 1929 + sprite 512 + box 1122（SaveMainData）、box 1122（SaveCurrentBoxData）、party 404 + 圖鑑 38（SavePartyAndDexData；Y 另外多複製 2 bytes 皮卡丘好感，save.asm:260-266），共 5138 bytes；CalcCheckSum 3 次 × sGameData 3979 bytes（兩版程式相同：R save.asm:297-310、Y save.asm:281-294，每 byte 11 M-cycles）。差別在 CopyData：R 每 byte 13 M-cycles（`dec bc` + `ld a, c` / `or b`），Y 內圈每 byte 10 M-cycles（`dec c`）。不計中斷：R 約 11.28 幀、Y 約 10.41 幀（1 幀 = 17556 M-cycles）。Y 實測 12 幀；照同樣比例放大，R 約 13 幀。（推論：假設兩版每幀被 VBlank 等中斷佔用的比例相近；R/B 的 VBlank 處理沒有量過。）Y 的分段實測也和估算一致：SaveMainData 25 → CalcCheckSum 27（複製估算 2.04 幀）→ DisableSRAM 30；SaveCurrentBoxData 30 → CalcCheckSum 31 → 34；SavePartyAndDexData 34 → CalcCheckSum 34 → 37。證據：results/e1_save_routine_frames.json、results/e1_rb_compare_yellow.json `hits`
- 步驟 4 的 R 為 0 幀（原始碼估算）：PlaceString 每放一個字都會呼叫 PrintLetterDelay（R home/text.asm:107-108），但 PrintLetterDelay 在 wLetterPrintingDelayFlags 的 BIT_TEXT_DELAY 沒有設定時立刻 return（R home/print_text.asm:8-10）。這個 bit 只在 TextCommandProcessor 執行期間被設定、結束時還原（R home/text.asm:315-333；Y home/text.asm:322-340），平常的值來自 InitOptions = 只有 BIT_FAST_TEXT_DELAY（R engine/menus/main_menu.asm:127-129；Y :125-127）。Yellow 實測：檢查點、YES 時都是 1（只有 BIT_FAST_TEXT_DELAY），印 "Saving..." 期間變成 3。證據：results/e1_rb_compare_yellow.json `checkpoint_values`、`at_yes`、`per_frame`。所以 R/B 的 "Now saving..." 推論是在存檔結束的同一幀整串寫進 tilemap，沒有逐字延遲，也和文字速度無關。
- 步驟 4 的 Y：PrintLetterDelay 在 FAST 時每字等 wOptions & $f = 1 幀（Y home/print_text.asm:14-19、37-40）。"Saving" 6 個字：第一個字在 40→41，第 6 個字在 45→46，所以 offset 46 才看得到完整的 "Saving"。推論：文字速度 MEDIUM（3）/ SLOW（5）時，這段會變成約 3 + 5×3 / 3 + 5×5 幀，Yellow 的間隔約 40 / 50 幀；印字期間按住 A 或 B 則每字只等 1 幀（print_text.asm:25-36）。R/B 的間隔不受文字速度影響。
- 畫面顯示的延遲：以上都是 wTileMap 的時間點；LCD 要等 BG map 傳送（每幀傳 1/3，Y home/palettes.asm:17-20 的註解）才顯示，可能晚 1–幾幀。兩個提示都受同樣的機制影響，對間隔的影響推論在 ±2 幀以內。

結論（推論／原始碼估算，不是實測）：
- 原始碼**支持**「R/B 兩個提示的間隔比 Yellow 短」，但差距約 **17 幀**，不是約 10 幀：Y 多了 SaveMenu 的 `DelayFrames 10`（save.asm:146-147，+10）和用 PrintText 逐字印 "Saving..."（+8：Delay3 3 幀 + 逐字 5 幀），R 的 CopyData 較慢（約 −1）。
- 依同樣的提示定義，R/B 的間隔估算約 13 幀，Yellow（FAST）實測 30 幀，**兩者都不是約 20 幀**。所以「wiki 的約 20 幀來自 Red/Blue」在原始碼上**沒有得到支持**；只能說 wiki 的數字落在兩版之間。wiki 用的提示定義、文字速度或量法不明（外部來源，非本專案證據），無法進一步判斷。「混合版本」或「不同文字速度」等解釋都沒有證據（推測）。
- 附帶：使用者推測的「約 10 幀」恰好等於 Yellow 獨有的 `DelayFrames 10`，但 R/B 還少了 Yellow 的逐字印字（8 幀），合計不只 10 幀。

## E2 (5c) 記憶體地圖
方法：experiments/e2_memmap.py（資料腳本，從已提交的 states/state_5c.state 重現）。E1 已知 state_5c 的道具欄是空的（wNumBagItems = 0），所以依控制者決定另建檢查點 states/after_swap_6a.state：state_5c → 開 PM 選單 → `swap_party(9, 8)`（筆記 6a 第一步「第 10 隻和第 9 隻換位置」，0-based 9↔8）→ 關選單 → 可移動時存檔；丟棄抽樣改從這個檢查點做。腳本連跑兩次，所有證據檔（e2_timings.json 以外）與 after_swap_6a.state 逐位元組相同。命名：本節的具名位置一律用 results 中的 `var`／`*_var` 欄（同一位址有多個標籤時，取不是 *Start/*End 的那個，例如 $D309 = wPokedexSeen、$D370 = wNorthConnectedMap）；`name`／`*_name` 欄是 Symbols.describe（取檔案順序第一個標籤，例如 wPokedexOwnedEnd、wCurMapHeaderEnd）。

### state_5c 的異常變數（H4）
- wPartyCount = 0xFF，wPartySpecies[0..6]（6 格加結尾符，共 7 bytes）全 0xFF；wNumBagItems = 0x00，wBagItems[0] = 0xFF（空道具欄的結尾符）；圖鑑 seen/owned = 0/0；wPlayerMoney = 00 30 00。證據：results/e2_key_vars.json `state_5c`
- 全 0xFF 的具名 WRAM 變數共 175 個（results/e2_ff_vars.json）。其中 152 個是 party 區 $D162–$D2F5（wPartyDataStart～wPartyMon6Nick，共 404 bytes，和 E1 的 sPartyData 404 bytes 全 FF 對應）。其餘 23 個：wStereoPanning、wSprite02–14/Pikachu StateData1ImageIndex、wSprite01StateData2MovementByte1、wNorth/South/West/EastConnectedMap（`var` 欄；describe 對 $D370 給 wCurMapHeaderEnd）、wPikachuFollowCommandBufferSize、wTilesetTalkingOverTiles（3 bytes）、wUnusedPlayerDataByte；這些是否本來就是正常值，未判斷（未解）。
- PM 選單在 5c 可以打開：畫面除了游標和「Choose a POKéMON.」之外全空白，wMaxMenuItem = 254（= wPartyCount − 1）；選單游標可以移到第 10 隻（index 9）並完成 SWITCH。證據：results/e2_swap_6a_diff.json `party_menu_at_open`、results/e2_party_menu_5c.png

### party 第 7 隻以後的欄位重疊（H8，位址計算）
mem.layouts.party_slot_ranges + 符號表（wPartyMonNicksEnd = wPokedexOwned = $D2F6、wPokedexSeen = $D309、wNumBagItems = $D31C、wBagItems = $D31D）。證據：results/e2_key_vars.json `party_slot_overlaps`

| 第 N 隻（index） | struct（44 bytes） | OT（11） | 暱稱（11） |
|---|---|---|---|
| 7（6） | $D272–$D29D：wPartyMon1–4OT | $D2B4–$D2BE：wPartyMon1Nick | $D2F6–$D300：wPokedexOwned |
| 8（7） | $D29E–$D2C9：wPartyMon5–6OT、wPartyMon1–2Nick | $D2BF–$D2C9：wPartyMon2Nick | $D301–$D30B：wPokedexOwned、wPokedexSeen |
| 9（8） | $D2CA–$D2F5：wPartyMon3–6Nick | $D2CA–$D2D4：wPartyMon3Nick | $D30C–$D316：wPokedexSeen |
| 10（9） | $D2F6–$D321：wPokedexOwned、wPokedexSeen、wNumBagItems、wBagItems[0..4] | $D2D5–$D2DF：wPartyMon4Nick | $D317–$D321：wPokedexSeen、wNumBagItems、wBagItems |
| 11（10） | $D322–$D34D：wBagItems、wPlayerMoney、wRivalName | $D2E0–$D2EA：wPartyMon5Nick | $D322–$D32C：wBagItems |

完整的逐欄位對照留給 E3。

### 6a 第一步：交換第 10 隻和第 9 隻（H3、H5、H8）
- 交換前後（state_5c → after_swap_6a）：wNumBagItems 0x00 → **0xFF**；圖鑑 seen 0 → **152**、owned 0 → **152**（wPokedexSeen、wPokedexOwned 19 bytes 全部變成 0xFF）；wPartyCount、wPartySpecies、wPlayerMoney、wCurMap 不變。證據：results/e2_key_vars.json `state_5c`、`after_swap_6a`
- 具名 diff（results/e2_swap_6a_diff.json `runs_by_var`）中，遊戲資料的變化只有兩段：wPartyMon3Nick～wPartyMon6Nick（$D2CA–$D2F5）0xFF → 0x00（43 bytes），以及 wPokedexOwned、wPokedexSeen、wNumBagItems、wBagItems+1..+4（$D2F6–$D321）0x00 → 0xFF（43 bytes）。其餘變化在音效、選單、畫面暫存（wChannel*、wTopMenuItemX、wSerialOtherGameboyRandomNumberListBlock、wPartyHPBarAttributes、wBGPPalsBuffer 等）和 wPlayTime*。
- 這兩段正好是第 9 隻（index 8）和第 10 隻（index 9）的 struct 範圍；淨效果等於兩段 44 bytes 互換（`struct_exchange_check`：after[$D2F6–$D321] = before[$D2CA–$D2F5]，反之亦然，兩者皆 true）。第 9 隻的 struct 在 5c 是 party 暱稱區的 0xFF，所以 0xFF 被搬進圖鑑旗標和 wNumBagItems。證據：results/e2_swap_6a_diff.json `struct_exchange_check`、`in_swapped_slot_ranges`
- 第 9、10 隻的暱稱範圍（$D30C–$D316、$D317–$D321）也落在同一段裡；交換時 struct、OT、暱稱各自的複製步驟分別寫了哪些 byte，淨 diff 分不出來（未解，E3 可逐步追蹤）。
- 截圖：results/e2_after_swap_6a.png

### 255 格道具欄對照表
- results/e2_bag_slots.csv：列表索引 0–254 各一列。`id_addr`/`qty_addr` 是遊戲實際存取的位址（mem.layouts.bag_slot_addr = wBagItems + (2i mod 256)，`effective_slot` = i mod 128），另有參考用的線性位址 `linear_id_addr` = wBagItems + 2i（及其具名位置）、state_5c 的值、after_swap_6a 的值和道具名（pokeyellow data/items/names.asm；不在表中的 id 記為 glitch）。
- 遊戲實際存取的 128 格依 id 位址所在的具名變數分段（`id_var` 欄，slot 0–127；128–254 和 0–126 重複）：0–20 wBagItems；21 wPlayerMoney；22–27 wRivalName；28 wObtainedBadges；29 wLetterPrintingDelayFlags；30 wPlayerID；31 wMapMusicROMBank；32 wCurMap；33–71 地圖狀態與連接資料（wCurrentTileBlockMapViewPointer、wXCoord、wCurMapHeight、wCurMapScriptPtr、wNorth/South/West/East connection 各欄、wSpriteSet 64–68、wObjectDataPointerTemp 70–71 等，每格一個變數）；72 wNumberOfWarps；73–127 wWarpEntries（最後一格 qty = $D41C = wWarpEntries+0x6E）。列表顯示最多會讀到 $D41C 之後 6 bytes（$D41D–$D422；視窗起點 offset 125–127 時，見 mem.layouts.bag_display_addr；只依原始碼，沒有實測）。道具選單的任何程式都不會碰到 $D423 以後；CSV 中 128–254 的線性位址（`linear_id_addr`，到 $D51A）只是參考。
- **道具格位址在 8 bits 內繞回**：凡是把列表索引換成位址的程式，都先在 8 bits 內乘 2，再以 16-bit 加到 wBagItems 上——選取（wCurItem、wMaxItemQuantity、wWhichPokemon）：DisplayListMenuIDLoop `sla c` + `ld b, 0; add hl, bc`，home/list_menu.asm:100-141；丟棄：TossItem_ → RemoveItemFromInventory_ `add a; add l; jr nc; inc h`，engine/items/item_effects.asm:2860-2861、engine/items/inventory.asm:104-116；交換：HandleItemListSwapping 兩個格子都是 `add a`，engine/menus/swap_items.asm:11-18、59-73。所以索引 i 存取的是 wBagItems + (2i mod 256)，也就是 slot i mod 128；道具選單實際碰得到的範圍是從 wBagItems 起 256 bytes（$D31D–$D41C）。
- 唯一的例外是列表**顯示**：PrintListMenuEntries 只把視窗第一列的位址在 8 bits 內繞回（home/list_menu.asm:345-360），後面各列用 16-bit `inc de` 往下走（:464、:494）。所以視窗從 128 以下開始、跨過 128 時，畫出來的是線性位址 wBagItems + 2·(offset+row)，但選取那一列存取的是繞回後的格子（mem.layouts.bag_display_addr）。這一點只依原始碼，沒有實測。
- 實測：在修正模型之前（wBagItems + 2i），丟棄 slot 136、140、169、217、226 時，改變的是 slot 8、12、41、89、98 的 qty byte，而不是線性位址；用修正後的模型重新評估，這 5 個全部通過（`regression_passed`）。證據：results/e2_toss_samples.json
- 列表的可捲動範圍：after_swap_6a 時第一個 id = 0xFF 的是 slot 0（wBagItems[0]），開道具欄時只畫出 CANCEL；但捲動上限是 wListCount（開選單時 = wNumBagItems = 255），不是 0xFF id（PrintListMenuEntries 遇到 0xFF 只是畫 CANCEL 並停止畫後面的格子，home/list_menu.asm）。實測 scroll_bag_to 從 0 捲到 254 再回到 0 都到達，途中 16 次「捲不動」。證據：results/e2_toss_samples.json `first_ff_id_slot`、`reachability`
- 「捲不動」的原因：列表重畫時，某些 glitch 道具名稱裡有文字 prompt 控制字元，畫到它時程式停在 WaitForTextScrollButtonPress 等 A/B，上下鍵沒有作用；按 A 後繼續畫、列表恢復（筆記 6b「捲不動就按A就能繼續往下」）。第一次出現在 scroll offset 24（畫面含 slot 27，id 0x89）。證據：results/e2_toss_samples.json `reachability.log`；tests/test_actions.py::test_bag_scroll_answers_prompts_in_glitch_names（id 0x89）

### 丟棄抽樣（從 after_swap_6a）
- 候選：遊戲實際位址上 id ≠ 0xFF 且 qty ≥ 2 的列表索引（0–254 全部考慮，包含 ≥ 128 的別名），再加上舊模型不符的 5 格作為回歸樣本，共 40 個，全部都試。每次從 after_swap_6a 重新載入，丟 1 個，比對整個 WRAM 的具名 diff；道具欄範圍取線性 255 格的整段（$D31D–$D51A）。證據：results/e2_toss_samples.json
- **通過 32 個**（slot < 128：23、24、26、29、30、32、37、40、41、52、63、69、71、72 共 14 個；slot ≥ 128：136、140、151、152、154、157、158、160、165、168、169、180、191、197、199、200、217、226 共 18 個）：道具欄範圍內只有 mem.layouts 預測的 qty byte 減 1（mod 256），沒有列表位移，線性位址都沒變。例如 slot 29（MASTER BALL）改的是 wPlayerID（0x4C → 0x4B），slot 30（TM22）改的是 wMapMusicSoundID（0xBA → 0xB9），slot 72（GREAT BALL）改的是 wWarpEntries（0x07 → 0x06），slot 157 改的和 slot 29 是同一個 byte。所有完成丟棄的樣本都通過。≥ 128 的通過樣本是 < 128 格子的別名：32 個通過樣本實際只測到 18 個不同的 byte（slot < 128 的 14 個，加上 136、140、217、226 對應的 slot 8、12、89、98；其餘 ≥ 128 的樣本和 < 128 的樣本是同一個 byte）。只測了丟棄 1 個（N = 1）。其中 4 個樣本在丟棄後的列表重畫遇到文字 prompt（`prompt_log` 中的 after toss）。
- 沒有不符合預測的樣本。
- 排除 8 個（遊戲沒有完成丟棄；≥ 128 的是別名，結果和原格相同）：slot 38、166（ITEMFINDER）「too important to toss」；slot 39、167（BICYCLE）沒有 USE/TOSS 選單，直接使用並顯示「No cycling allowed here.」；slot 22、150（id 0x81）和 slot 25、153（id 0x80）按 A 之後離開道具列表，畫面變成開始選單、第 2 列出現亂碼，120 幀內沒有任何選單輪詢按鍵（原因未解）。
## E3 (6a)/(6b) 追蹤
方法：experiments/e3_routes.py（資料腳本，全部從已提交的 states/state_5c.state 出發）。每一步記錄關鍵變數、SetPal_Overworld 被呼叫的次數、截圖，以及整個 WRAM 的具名 diff 分成兩部分（`var` = E2 的 VarNames 規則）：`game_diff` = 逐 byte 列出、排除清單以外的變化；`excluded_summary` = 排除清單內的變化，只記每類、每個變數的 byte 數。排除清單在程式中定義一次（experiments/e3_routes.py `GAME_DIFF_EXCLUDE`），內容是：音效 $C000–$C0FF（wSoundID..wAudioROMBank）；sprite 狀態 $C100–$C2FF（wSpriteStateData1/2，物件像素位置、方向、動畫計數，每幀由 sprite 引擎改寫；存檔時屬於 sSpriteData，但不是道具／隊伍／圖鑑／地圖／warp 資料）；OAM $C300–$C39F（wShadowOAM）；畫面 $C3A0–$C507（wTileMap）；union 暫存 $C508–$CBFB（wAnimatedObject*、wShadowOAMBackup*、衝浪小遊戲、印表機、wLYOverrides、wOverworldMap 圖塊緩衝）；選單／文字／戰鬥工作區 $CBFC–$D161（wPartyDataStart $D162 之前：wTopMenuItem*、wCurrentMenuItem、wListScrollOffset、wListCount、wPredef*、wCurItem、wItemQuantity、wMaxItemQuantity、wWhichPokemon、wMenuExitMethod、wIgnoreInputCounter、wStepCounter、wPalPacket／wPartyMenuBlkPacket 等，不存檔；**例外：這段的最後 11 bytes 是 wPlayerName $D157–$D161，會存檔**（SaveMainData 把它複製到 sPlayerName，engine/menus/save.asm:205-208、ram/sram.asm:17）。所有 E3 證據檔（results/e3_*.json）的 `game_diff` 和 `excluded_summary` 都沒有出現 wPlayerName，也就是它在 E3 的任何一步都沒有改變，所以排除它不影響任何結果）；**遊玩時間 $DA40–$DA44（wPlayTimeHours..wPlayTimeFrames）——這是會存檔的資料，排除只是因為它每幀都在變**；CGB 調色盤狀態與堆疊 $DEE1–$DFFF（$DEE1–$DF14 是 CGB 調色盤：wCGBBasePalPointers、wCGBPal、wLastOBP1、wBGPPalsBuffer；$DF15–$DFFF 是堆疊，ram/wram.asm:2520-2524 `ds $eb - 1` / `wStack:: db`，堆疊往下長）。也就是說，「只有某 byte 改變」一律是指排除清單以外。道具一律依「畫面上看到的」辨認：解碼道具列表 4 列的名字（tilemap (6, 4+2k)）和數量文字（(14, 5+2k)），再用 mem.layouts 算出這一列畫出來的 byte（`display_*`，bag_display_addr）和選取／丟棄／交換實際動到的 byte（`effective_*`，bag_slot_addr）。腳本（overlap、6a、6b、6b_main、6b_alt）連跑兩次，所有證據檔（e3_timings.json 以外）和 before_door_6a.state、before_door_6b.state 逐位元組相同。

### 第 7–11 隻的欄位重疊（H8）
證據：results/e3_party_overlap.json（每個欄位的範圍、涵蓋的具名變數、state_5c 的值）。

| 第 N 隻 | species | struct（44 bytes） | OT（11） | 暱稱（11） |
|---|---|---|---|---|
| 7 | $D169 wPartySpecies（結尾符位置） | $D272–$D29D wPartyMon1–4OT | $D2B4–$D2BE wPartyMon1Nick | $D2F6–$D300 wPokedexOwned |
| 8 | $D16A wPartyMon1（species） | $D29E–$D2C9 wPartyMon5–6OT、wPartyMon1–2Nick | $D2BF–$D2C9 wPartyMon2Nick | $D301–$D30B wPokedexOwned、wPokedexSeen |
| 9 | $D16B wPartyMon1HP | $D2CA–$D2F5 wPartyMon3–6Nick | $D2CA–$D2D4 wPartyMon3Nick | $D30C–$D316 wPokedexSeen |
| 10 | $D16C wPartyMon1HP+1 | $D2F6–$D321 wPokedexOwned、wPokedexSeen、wNumBagItems、wBagItems | $D2D5–$D2DF wPartyMon4Nick | $D317–$D321 wPokedexSeen、wNumBagItems、wBagItems |
| 11 | $D16D wPartyMon1BoxLevel | $D322–$D34D wBagItems、wPlayerMoney、wRivalName | $D2E0–$D2EA wPartyMon5Nick | $D322–$D32C wBagItems |

### 套路 (6a)
證據：results/e3_6a_steps.json（逐步 `game_diff`）、results/e3_6a_scan.json（捲動時每個視窗的解碼）、截圖 results/e3_6a_01.png～08.png、e3_6a_masterball_029.png、e3_6a_masterball_035.png、e3_6a_after_door.png。

| 步驟 | `game_diff`（排除清單之外的變化） | wNumBagItems | seen/owned | wLastMap |
|---|---|---|---|---|
| 1 open_party | wSavedSpriteImageIndex、wStatusFlags5 | 0x00 | 0/0 | 0x00 |
| 2 swap_party(9,8)（第 10 ↔ 第 9） | wPartyMon3–6Nick $D2CA–$D2F5 0xFF→0x00；wPokedexOwned、wPokedexSeen、wNumBagItems、wBagItems+1..+4 $D2F6–$D321 0x00→0xFF（和 E2 相同）；wStatusFlags5 | 0xFF | 152/152 | 0x00 |
| 3 close_menus | wSavedSpriteImageIndex | 0xFF | 152/152 | 0x00 |
| 4 open_bag | wSavedSpriteImageIndex、wStatusFlags5 | 0xFF | 152/152 | 0x00 |
| 5 往下捲到第二個 MASTER BALL | 無（捲動途中回答了 4 次 glitch 名稱的文字 prompt） | 0xFF | 152/152 | 0x00 |
| 6 丟棄 138 個 | 排除清單之外只有 **wLastMap $D364 0x00 → 0x76** | 0xFF | 152/152 | 0x76 |
| 7 close_menus，存 states/before_door_6a.state | wSavedSpriteImageIndex、wStatusFlags5 | 0xFF | 152/152 | 0x76 |
| 8 walk_to(3,7) | 位置、移動相關變數；另外 $D16C（wPartyMon1HP+1，= wPartySpecies+9，第 10 隻的 species 位置）0xFF → 0xFD（原因未查） | 0xFF | 152/152 | 0x76 |
| 9 出門（按住下） | wCurMap 0x25 → **0x76（HALL_OF_FAME）**，以及載入新地圖時改寫的地圖標頭、warp、sign、sprite 資料 | 0xFF | 152/152 | 0x76 |

- 「第二次 MASTERBALL」：從列表頂端往下，畫面上名字是 MASTER BALL 的列依序是列表索引 29（×76）和 **35（× 0）**。索引 35 < 128，畫出來的 byte 和丟棄動到的 byte 相同（`display_equals_effective` = true）：id = $D363 wXBlockCoord（0x01），**qty = $D364 wLastMap（0x00）**。第一個（索引 29）的 qty 是 wPlayerID（76）。證據：results/e3_6a_steps.json 第 5 步 `extra.masterballs_on_screen`、results/e3_6a_masterball_035.png
- 丟棄 138 個：qty 是 0，比 138 小，照筆記丟 138、沒有調整。數量選擇器在 wMaxItemQuantity = 0 時可以一直往上加（DisplayChooseQuantityMenu 只在「目前值 = max+1 = 1」時繞回 1，home/list_menu.asm:232-244），所以 138 選得到。選擇器在 138 時畫的是 `× <03> 8`（tile 0x03 加 '8'）——就是筆記的 "┐8"。結果 qty byte 0x00 − 138 = 0x76（RemoveItemFromInventory_ 的 `sub e`，engine/items/inventory.asm:115；結果不是 0，不會移除格子）。證據：e3_6a_steps.json 第 6 步 `extra.chooser_at_n`、`qty_before`/`qty_after`
- 數量顯示的觀察：qty ≥ 100 時十位數畫成 0xF6（'0'）+ ⌊qty/10⌋ 再 mod 256 的 tile（138 → 0x03、186 → 0x08、246 → 0x0E、255 → 0x0F，皆為實測），這些 tile 號碼落在地圖圖塊區，所以看起來是怪符號。PrintNumber 為何不處理百位數未對照原始碼（推測：只印 2 位數時沒有檢查 ≥ 100）。

### H6：出門為什麼 warp 到名人堂
- 1F 門口：data/maps/objects/RedsHouse1F.asm:8-9 `warp_event 2, 7, LAST_MAP, 1`、`warp_event 3, 7, LAST_MAP, 1`；目的地是 LAST_MAP（$FF，constants/map_constants.asm:406），不是固定地圖。toss 前後 wWarpEntries、wNumberOfWarps、wDestinationWarpID 都沒有變（e3_6a_steps.json 第 6 步 `game_diff`）。
- 出門時：WarpFound2（home/overworld.asm:455）→ Red's house 不是戶外 tileset（CheckIfInOutsideMap，:686-691）→ `.indoorMaps`（:482）→ hWarpDestinationMap = LAST_MAP（:484-485）→ `.goBackOutside`：`ld a, [wLastMap]` / `ld [wCurMap], a`（:506-509）。也就是說，新地圖直接取自 wLastMap。
- 實測：exec hook 在 WarpFound2 與 WarpFound2.goBackOutside 都觸發；在 goBackOutside 時 hWarpDestinationMap = 0xFF、wLastMap = 0x76、玩家在 (3,7)、wWarpedFromWhichWarp = 1（WarpFound2 剛寫入的 0-based warp 編號，home/overworld.asm:456-458，= RedsHouse1F.asm 第二個 warp_event (3,7)）；按住下 4 幀後 wCurMap 變成 0x76 = HALL_OF_FAME，300 幀後畫面是名人堂（"OAK: Er-hem! Congratulations,"）。證據：e3_6a_steps.json 第 9 步 `extra.hooks`、`extra.final_wCurMap`、results/e3_6a_after_door.png
- 結論：**H6 在 (6a) 成立**，關鍵 byte 是 **wLastMap（$D364）0x00 (PALLET_TOWN) → 0x76 (HALL_OF_FAME)**；它在 (6a) 是畫面上「第二個 MASTER BALL」的數量 byte（道具欄索引 35）。

### 地圖顏色改變
- 丟棄完成後，道具選單回到 ItemMenuLoop，先 `call RunDefaultPaletteCommand`（engine/menus/start_sub_menus.asm:338-340；toss 走 .tossItem → TossItem → `jp ItemMenuLoop`，:464-479）。預設指令是 SET_PAL_OVERWORLD（wDefaultPaletteCommand = 0x09），所以 SetPal_Overworld 重新算地圖調色盤（engine/gfx/palettes.asm:143-181）：wCurMap = 0x25 是室內地圖 → `.normalDungeonOrBuilding` 改用 `ld a, [wLastMap]`（:168-169）→ wLastMap = 0x76 ≥ NUM_CITY_MAPS → 換成 PAL_ROUTE（:170-175）。toss 前 wLastMap = 0（PALLET_TOWN）→ 調色盤 id = 0 + 1 = PAL_PALLET（constants/palette_constants.asm:29-30）。
- 實測：toss 這一步 SetPal_Overworld 被呼叫 1 次，wPalPacket+1（調色盤 id）0x01 (PAL_PALLET) → 0x00 (PAL_ROUTE)；截圖中 Pallet 的紫色 #B888F8 消失、出現綠色 #80F820（第 3 步 close_menus 後 vs 第 7 步）。證據：e3_6a_steps.json 第 3、6、7 步 `SetPal_Overworld_calls`、`key.wPalPacket+1`、`screenshot_top_colours`，results/e3_6a_03.png、e3_6a_07.png（PyBoy 以 CGB 模式執行，wOnSGB = 1）
- 結論：筆記 (7)「地圖顏色會變」= wLastMap 被改成 ≥ NUM_CITY_MAPS 的值，室內地圖的調色盤改用道路色。變色只代表 wLastMap 已不是城鎮，出門會去別的地圖；是不是名人堂要看值是否剛好 0x76。

### 套路 (6b)
證據：results/e3_6b_steps.json、results/e3_6b_scan.json、results/e3_6b_bag_candidates.json、截圖 results/e3_6b_01.png～06.png、e3_6b_list_NNN.png（NNN = 列表索引，游標在該列時的畫面）。

| 步驟 | `game_diff` | wNumBagItems | seen/owned |
|---|---|---|---|
| swap_party(1,10)（第 2 ↔ 第 11） | 第 2 隻 struct $D196–$D1C1（5c 的 0xFF）和第 11 隻 struct $D322–$D34D 互換：wBagItems+5..+0x28 0x00→0xFF，**wPlayerMoney 00 30 00 → FF FF FF**，wRivalName 前 5 bytes → 0xFF；wPartyMon2 的欄位拿到原本的道具欄 0、金錢與勁敵名字 | 0x00 | 0/0 |
| swap_party(9,7)（第 10 ↔ 第 8） | 第 8 隻 struct $D29E–$D2C9（0xFF）和第 10 隻 struct $D2F6–$D321 互換：wPokedexOwned、wPokedexSeen、wNumBagItems、wBagItems+1..+4 → 0xFF；wPartyMon5–6OT、wPartyMon1Nick、wPartyMon4Nick 的一部分 → 0x00 | 0xFF | 152/152 |

- 結果：道具欄索引 0–24 的 id 全是 0xFF（視窗在開頭只畫 CANCEL）。索引 25–35 直接比對過，id/qty 和 (6a) 第一步之後相同（MASTER BALL×76 在 29、TM22×186 在 30、MASTER BALL×0 在 35 = wLastMap）；35 以後是推論：兩次交換的 `game_diff` 都沒有碰到 $D364 以後的 byte。證據：e3_6b_scan.json `cursor_rows`、e3_6a_scan.json、e3_6b_steps.json 第 2、3 步 `game_diff`
- 附帶（給 E4／H7）：(6b) 的第一次交換讓 wPlayerMoney = FF FF FF（不合法 BCD）；(6a) 不改金錢。
- 筆記中「?6' 個的某個東西」：腳本先列出候選＝數量文字的兩個數字格有怪符號的列，共 5 個不同的 byte（列表索引 ≥ 128 的是別名，畫面與 byte 都相同）；**使用者依截圖選定**索引 30 的 TM22（results/e3_6b_list_030.png，畫面數量 `×<08>6`，qty 186，qty byte $D35A wMapMusicSoundID；experiments/e3_routes.py `SLOT_6B_THING = 30`）。

| 列表索引（別名） | 畫面名字 | 畫面數量 | id / qty | qty byte（effective） | 截圖 |
|---|---|---|---|---|---|
| 27（155） | glitch（0x89，名字含 prompt） | `×<10>1` | 0x89 / 1 | wOptions | e3_6b_list_027.png |
| 30（158） | TM22 | `×<08>6` | 0xDE / 186 | wMapMusicSoundID | e3_6b_list_030.png |
| 32（160） | IRON | `×<0E>6` | 0x25 / 246 | wCurrentTileBlockMapViewPointer | e3_6b_list_032.png |
| 41（169） | glitch（0x00） | `×<0F>5` | 0x00 / 255 | wNorthConnectedMap | e3_6b_list_041.png |
| 52（180） | glitch（0x00） | `×<0F>5` | 0x00 / 255 | wWestConnectedMap | e3_6b_list_052.png |

  （索引 27 的 qty 是 1；它數量格的怪符號是 glitch 名字畫出界造成的，不是 qty ≥ 100。）
- 「GREATBALL 下方的 MASTERBALL×0」：畫面上**沒有** MASTER BALL×0 緊接在 GREAT BALL 下面。GREAT BALL 只在索引 72（別名 200，×7），下一列是 ULTRA BALL×0（索引 73）；MASTER BALL×0 只在索引 35（別名 163），上一列是「?????」（id 0x07）。這一局在樓梯口 (7,1) 存檔，所以和筆記不一致；**在 (3,6) 存檔時，第 35、36 列就是 GREAT BALL ×0、MASTER BALL ×0，和筆記一致**（results/e7_pos36.json `bag_rows_1_36`；第 35 列的種類是主角的 X 座標）。證據：e3_6b_bag_candidates.json `great_ball_display_slots`、`masterball_x0_display_slots`、`great_ball_directly_above_masterball_x0`（空）
- 要檢驗的預測（算術）：TM22 換到索引 35（qty byte = wLastMap）後丟 68 → wLastMap = 186 − 68 = 118 = 0x76 = HALL_OF_FAME。下面兩個變體實測。
兩個變體（使用者決定）：畫面上沒有「GREAT BALL 正下方的 MASTER BALL×0」，所以從同一個交換後狀態（party 兩次交換 → close → open_bag）分別跑。步驟 1–5 只記錄在 results/e3_6b_steps.json；main/alt 重播同樣的步驟但不重複記錄，並記下重播後的 WRAM sha1（`wram_sha1_after_prefix`），兩者都等於 e3_6b_steps.json 第 5 步的 `wram_sha1`（28e4221e19…）：
- **6b-main**：swap_items(30, 35)（35 = 唯一的 MASTER BALL×0，qty byte = wLastMap）。
- **6b-alt**：swap_items(30, 73)（73 = 索引 72 GREAT BALL 正下方的 ULTRA BALL×0，照字面讀法）。
交換後都在畫面上確認 TM22 在哪一列，再從那一列丟 68 個（兩者都在目標列）。證據：results/e3_6b_main_steps.json、results/e3_6b_alt_steps.json，截圖 results/e3_6b_main_06.png～10.png、e3_6b_alt_06.png～10.png、e3_6b_main_after_door.png、e3_6b_alt_after_door.png。

| | 6b-main（30 ↔ 35） | 6b-alt（30 ↔ 73） |
|---|---|---|
| 交換（`game_diff`） | $D359 wPlayerID+1 0xDE→0x01、$D35A wMapMusicSoundID 0xBA→0x00、$D363 wXBlockCoord 0x01→0xDE、**$D364 wLastMap 0x00→0xBA** | $D359 wPlayerID+1 0xDE→0x02、$D35A wMapMusicSoundID 0xBA→0x00、$D3AF wWarpEntries+1（warp 0 的 X）0x02→0xDE、$D3B0 wWarpEntries+2（warp 0 的目的 warp ID）0x00→0xBA |
| 交換後畫面 | 索引 30 = MASTER BALL × 0，索引 35 = TM22 ×<08>6 | 索引 30 = ULTRA BALL × 0，索引 73 = TM22 ×<08>6 |
| 丟棄 68（選擇器 `×68`，wMaxItemQuantity = 186） | 索引 35：排除清單之外只有 **wLastMap 0xBA → 0x76** | 索引 73：排除清單之外只有 wWarpEntries+2 0xBA → 0x76 |
| 調色盤（toss 那一步） | SetPal_Overworld 1 次，PAL_PALLET → PAL_ROUTE（綠色 #80F820 出現） | SetPal_Overworld 1 次，仍是 PAL_PALLET（wLastMap = 0），顏色不變 |
| 存檔 | states/before_door_6b.state（toss 後、選單關閉、可移動） | 不存 |
| 出門 | WarpFound2 → .goBackOutside，wLastMap = 0x76 → **wCurMap = 0x76 HALL_OF_FAME**（"OAK: Er-hem! Congratulations,"） | WarpFound2 → .goBackOutside，wLastMap = 0x00 → **wCurMap = 0x00 PALLET_TOWN**（不是名人堂） |

- 6b-alt 為什麼沒用：被改的是 warp 0（門口 (2,7)）的 X 和目的 warp ID；出門時踩的是 (3,7) 的 warp 1（goBackOutside 時 wWarpedFromWhichWarp = 1，e3_6b_alt_steps.json 第 11 步 `extra.hooks`；warp 1 不受影響），而且 LAST_MAP 門的目的地圖由 wLastMap 決定，與 warp ID 無關。
- 結論：預測成立。**(6b) 的關鍵 byte 也是 wLastMap**（6b-main），和 (6a) 相同：TM22（qty 186）換到 qty byte = wLastMap 的格子，丟 68 → 0x76。
- 附帶：6b-main 中 TM22 的 id 0xDE 被放進 wXBlockCoord（$D363），走路時這個變數會被遊戲改寫（0xDE → 0xDA），沒有觀察到其他影響。
## E4 名人堂錯誤訊息
方法：experiments/e4_hof.py（資料腳本，從已提交的 states/before_door_6a.state、before_door_6b.state 出發）。每次：載入 → （消去變體）直接寫 WRAM → walk_to(3,7) → 按住下直到 wCurMap 改變（e3_routes.exit_door 的做法）→ 只在進入 AnimateHallOfFame 之前按 A（名人堂房間裡 Oak 的對話需要，scripts/HallOfFame.asm:77-104）→ 之後不按任何鍵，只有在玩家資料畫面出現文字 prompt（WaitForTextScrollButtonPress 的輪詢）時才按 A 並記錄（`text_prompts_answered`）。exec hook：DisplayDexRating（入口、.foundRating、.hallOfFame、.doneCopying）、PrintText、PlaceString（DE、HL、hLoadedROMBank）、TextCommandProcessor、PrintBCDNumber、HoFFadeOutScreenAndMusic（第 2 次 = 玩家資料畫面結束，在這裡截 final 圖）。ROM 位址依 bank 對到 label（$0000–$3FFF = bank 0，$4000–$7FFF = hLoadedROMBank），WRAM 用 E2 的 `var` 規則。腳本連跑兩次，e4_timings.json 以外的證據檔逐位元組相同。

### 畫面與訊息全文
- 兩條路線都到得了名人堂（warped_to 0x76），隊伍頁 0 頁（hof_mon_pages = 0），直接進玩家資料畫面。畫面順序（frame = 從 DisplayDexRating 起算）：PrintText DexSeenOwnedText（1）→「POKéDEX Seen:152 / Owned:152」→ 120 幀後 PrintText DexRatingText（154）→「POKéDEX Rating:」→ 120 幀後 PrintText wDexRatingText（292）→ 垃圾文字 → 120 幀後淡出。整段沒有任何文字 prompt（0 次按鍵）。證據：results/e4_baseline.json `runs.*.trace.print_text`、`box_snapshots`
- 錯誤訊息（6a、6b 相同；wTileMap 第 14–16 列，`·` = 字表外的 tile）：
  ```
  ···TM8···TM8··nROCKE
  T8····8··V·8··i··z·¥
  t···1·d·····1 error.
  ```
  （第 2 列結尾的 `¥` 是 byte $F0：mem/text.py 的 CHARMAP 把 $F0 解碼成 ¥（沿用 pret 的字元名稱，constants/charmap.asm:180 `charmap "¥", $f0`），但遊戲裡這個 tile 畫出來是 ₽（results/e4_6b_baseline_final.png）；下方截圖比對和 MONEY 段落寫的 ₽ 指的是同一個 byte。）
  截圖：results/e4_6a_baseline_owned.png、e4_6a_baseline_rating.png、e4_6a_baseline_final.png；results/e4_6b_baseline_owned.png、e4_6b_baseline_rating.png、e4_6b_baseline_final.png。證據：results/e4_baseline.json `runs.*.screens.final.screen`
- 和使用者截圖比對：
  - ref/a1.png ↔ e4_6b_baseline_owned.png：版面、「POKéDEX Seen:152 / Owned:152」、MONEY 只有 ₽（在第 4 欄）都一致。不同處：名字 AAAAAAA vs YELLOW；PLAY TIME 0:01 vs 0:00。6a 的 MONEY 是「₽3000」，和 a1 不同（見下方 MONEY）。
  - ref/a2.png ↔ e4_6b_baseline_final.png：三列垃圾文字逐格一致（TM8、TM8、nROCKE；T8 … 8 V 8 i z ₽；t … 1 d … 1 error.，包括非字元 tile 的位置、左右框線被蓋掉的位置），MONEY 也一致。e4_6a_baseline_final.png 的垃圾文字相同，只有 MONEY（₽3000）不同。名字、遊玩時間的差別同上。

### 程式位置與越界方式
- 名人堂玩家資料：HoFDisplayPlayerStats（engine/movie/hall_of_fame.asm:226-266）先 `SetEvent EVENT_HALL_OF_FAME_DEX_RATING` 再 `predef DisplayDexRating`（:227-228），之後依序 HoFPrintTextAndDelay DexSeenOwnedText、DexRatingText，最後是 `ld hl, wDexRatingText` 落入 HoFPrintTextAndDelay（:257-266；每段 PrintText 後 DelayFrames 120）。
- DisplayDexRating（engine/events/pokedex_rating.asm:1-52）：用 CountSetBits 算 wPokedexSeen、wPokedexOwned 的 bit 數，各 19 bytes = 152 bits（:2-11）。查表（:12-21）：每筆 3 bytes（門檻、文字指標），`cp b` / `jr c, .foundRating` = **owned < 門檻**才停；沒有結束檢查。DexRatingsTable 最後一筆是 `dbw NUM_POKEMON + 1, DexRatingText_Own150To151` = 152（:74；NUM_POKEMON = 151）。所以 **owned = 152 時整張表都不符合**，繼續把表後面的 bytes 當成 3-byte 項目讀。
- 表後面接的是 DexRatingText_Own0To9、Own10To19…（每個是 `text_far` = `17 lo hi bank` + `text_end` 50，:76-138）。實際 ROM（bank 0x11）：$4201 `17 60 53`（門檻 23）→ $4204 `2A 50 17`（門檻 42）→ **$4207 `9B 53 2A`（門檻 0x9B = 155 > 152，停）**。這一筆是 DexRatingText_Own10To19+1：門檻 = _DexRatingText_Own10To19 位址（2A:539B）的低 byte，指標 = 位址高 byte 0x53 和 bank 0x2A → **$2A53**，在 bank 0 的 RedisplayStartMenu_DoNotDrawStartMenu+0x6A（程式碼，不是文字）。實測（hook .foundRating）：entry $4207、threshold 155、hDexRatingNumMonsOwned = 152、text_ptr $2A53，和靜態重播一致（owned = 151 時停在 $41FE 門檻 152 → DexRatingText_Own150To151）。證據：results/e4_baseline.json `static_table_walk`、`runs.*.rating.found`
- 名人堂模式（.hallOfFame，:35-52）不是直接印，而是把指標處的 bytes 複製到 wDexRatingText 直到遇到 '@'（$50）。$2A53 起第一個 $50 在 620 bytes 之後，所以複製了 **621 bytes（$CC5D–$CEC9）**（.doneCopying 的 DE = $CEC9），正常情況只有 5 bytes。wDexRatingText 開頭 = `3C FE 00 CA 22 5C FE 01 CA 36 5C FE 02 CA AD 5E …`。證據：e4_baseline.json `runs.*.rating.copy_src`、`copy_end`
- 印出（TextCommandProcessor，home/text.asm:322-359）：$3C、$FE 都 ≥ TX_SOUND_POKEDEX_RATING（$0E），被當成音效指令（TextCommand_SOUND，:513-550；它在 TextCommandSounds 表裡找不到就一直往後找，實際播了什麼沒有查）；$00 = text_start → PlaceString 從 $CC60（= 複製來源 $2A56）開始逐字放 tile：$5C = <TM>、$FE = '8'、$AD = 'n'、$5E = <ROCKET>、$F0 = ¥、$B3 = 't' 等，其餘 byte 直接當 tile 號碼；PlaceString 不換行，所以字串從 (1,14) 一路寫進第 15、16 列並蓋掉框線。直到字串裡第一個 $00（來源 $2A82）：**<NULL> 字元 → NullChar 印 TextIDErrorText = `text_decimal hTextID` + " error."**（home/text.asm:114-128、data/text/text_3.asm:625-628）。hTextID = 1（實測值，於第二次淡出時讀取）→「1 error.」；**推論**：這是 Oak 對話 TEXT_HALLOFFAME_OAK 留下的值（scripts/HallOfFame.asm:94、107-108，未逐步追蹤寫入點）。PlaceString trace：$CC60（copied_from $2A56）→ 00:TMCharText ×2 → 00:RocketCharText → 28:_TextIDErrorText+0x05（bank 0x28）。證據：e4_baseline.json `runs.*.trace.place_string`、`screens.final.hTextID`
- 也就是說，訊息裡的「error」是遊戲內建的除錯字串（<NULL> 字元的處理），垃圾文字本身是 bank 0 的程式碼 bytes。

### 消去實驗
從檢查點載入後寫入（`writes` 欄有每個寫入的位址、`var`、前後值）：owned_151 = wPokedexOwned[0] &= 0xFE（FF → FE）；seen_151_only = wPokedexSeen[0] &= 0xFE；party_valid = wPartyCount 0xFF → 0x00、wPartySpecies[0] = 0xFF（原本就是 FF）；party_one_mon（追加）= wPartyCount 1、wPartySpecies = 54 FF（PIKACHU）、wPartyMon1Species 54、wPartyMon1Level 5、wPartyMonNicks "PIKACHU@"；dex_normal = wPokedexOwned、wPokedexSeen 19 bytes 全 0；money_valid = wPlayerMoney 00 30 00；all_fixed = party_valid + dex_normal + money_valid。證據：results/e4_ablation.json（`summary`、`runs`），各變體截圖 results/e4_{6a,6b}_{variant}_final.png

| 變體 | seen/owned | wPartyCount | wPlayerMoney | 查表結果（text_ptr） | 垃圾＋error（6a / 6b） | MONEY（6a / 6b） | 評語 |
|---|---|---|---|---|---|---|---|
| baseline | 152/152 | 0xFF | 6a 003000、6b FFFFFF | $2A53（bank 0 程式碼），複製 621 bytes | 有 / 有 | ₽3000 / ₽ | — |
| owned_151 | 152/151 | 0xFF | 不變 | DexRatingText_Own150To151 | **無 / 無** | ₽3000 / ₽ | "Your POKéDEX is fully complete! Congratulations!"（1 次 prompt） |
| seen_151_only | 151/152 | 0xFF | 不變 | $2A53 | 有 / 有 | ₽3000 / ₽ | — |
| party_valid | 152/152 | 0 | 不變 | $2A53 | 有 / 有 | ₽3000 / ₽ | — |
| party_one_mon | 152/152 | 1（名人堂顯示 1 頁） | 不變 | $2A53 | 有 / 有（"40 error"） | ₽3000 / ₽ | — |
| dex_normal | 0/0 | 0xFF | 不變 | DexRatingText_Own0To9 | **無 / 無** | ₽3000 / ₽ | "You still have lots to do. …"（2 次 prompt） |
| money_valid | 152/152 | 0xFF | 003000 | $2A53 | 有 / 有 | ₽3000 / **₽3000** | — |
| all_fixed | 0/0 | 0 | 003000 | DexRatingText_Own0To9 | **無 / 無** | ₽3000 / ₽3000 | 同 dex_normal |

- 垃圾文字只跟 owned 有關：owned = 152 的 5 個變體全部出錯，owned ≤ 151 的 3 個全部正常；seen（151 或 152）、隊伍（0xFF、0、1 隻）、金錢都不影響。正常評語含 <CONT>，要按 A（prompt 1–2 次）；出錯時 0 次。
- party_one_mon 的錯誤訊息是「40 error」而不是「1 error」：hTextID 在名人堂顯示隊伍頁時被改成 40（哪個程式寫的未查）。使用者的 a2 是「1 error.」，和隊伍頁 0 頁的情況一致。
- 名人堂不讀 wPartyCount：AnimateHallOfFame 依 wPartySpecies 逐隻顯示到 $FF 為止（hall_of_fame.asm:39-44），5c 的 wPartySpecies[0] = $FF，所以隊伍頁 0 頁。

### 結論（§1.2：隊伍是空的，還是 Seen = 152？）
- **都不是；原因是 Owned = 152。** DisplayDexRating 的表最後一筆門檻是 152（NUM_POKEMON + 1），owned 要 < 152 才找得到評語；19 bytes 的 owned 旗標全 0xFF 時 CountSetBits = 152（包含不存在的第 152 號 bit），查表越過表尾，讀到 DexRatingText_Own10To19 內部的 bytes，取得指標 $2A53（bank 0 程式碼），把 621 bytes 程式碼複製到 wDexRatingText 當文字印出；印到第一個 $00 時，<NULL> 字元的除錯處理印出「1 error.」。消去實驗：只清掉 1 個 owned bit 就消失；seen 改成 151、隊伍修成合法（0 隻或 1 隻）都還是出錯。**H7 的主要假說成立**；「隊伍異常」不是原因。
- Seen = 152 只是被印出來，不參與查表。

### MONEY 只顯示 ₽
- HoFDisplayPlayerStats 用 `PrintBCDNumber`，c = 3 | LEADING_ZEROES | MONEY_SIGN（= 0xA3，hall_of_fame.asm:253-256，trace `print_bcd` 實測 C = 0xA3）。PrintBCDNumber／PrintBCDDigit（home/print_bcd.asm:14-77）：第一個非 0 的數字先放 '¥'（$F0，畫面上是 ₽），之後每個數字放 `'0' + nibble` = $F6 + n。wPlayerMoney = FF FF FF 時每個 nibble 都是 $F，$F6 + $F = $105 → **tile $05**（8-bit 溢位）。實測 6b 第 10 列第 1–10 欄 = `7F 7F 7F F0 05 05 05 05 05 05`：₽ 在第 4 欄，後面 6 個 tile $05，在這個畫面上是空白。6a（003000）是 `… F0 F9 F6 F6 F6` = ₽3000。證據：e4_baseline.json `runs.*.money_row10_tiles_c1_10`、`print_bcd`
- 消去：6b 只把 wPlayerMoney 改成 00 30 00（money_valid）→ ₽3000；其他變體 MONEY 不變。**H7 的 MONEY 附帶觀察成立**（在 6b）。
- 所以 a1/a2 的 MONEY（只有 ₽）和 6b-main 一致、和 6a 不一致：6a 不改金錢（E3），6b 的交換第 2 ↔ 第 11 隻把 wPlayerMoney 改成 FF FF FF（E3）。推測：使用者截圖那一局的金錢是不合法的 BCD（例如走過 6b 的那一步）；本專案沒有使用者那一局的存檔，無法確認。
## E5：讓 Owned ≠ 152（隊伍交換、勁敵名）
方法：experiments/e5_owned.py（資料腳本）。`predict` 只讀已提交的檢查點、不按鍵，用 SWITCH 模型（mem.layouts.simulate_switch，單元測試 tests/test_e5_model.py）預測每一組交換；`runs` 從 states/before_door_6b.state 實際用 actions.game.swap_party 交換 → close_menus → walk_to(3,7) → e3_routes.exit_door →（到名人堂時）從同一個關選單後的狀態用 e4_hof._run 擷取玩家資料畫面；`rival_sim` 是寫記憶體的**模擬**；`rival_real` 是真的開新遊戲。記號：(a, b) = `swap_party(a, b)`，0-based，**a 先選**（wMenuItemToSwap − 1），b 是第二次按 A 時游標所在的格子（wCurrentMenuItem）。Owned = wPokedexOwned..wPokedexOwnedEnd 的 bit 數（和 E4 相同）。腳本連跑兩次，e5_timings.json 以外的 59 個輸出檔（results/e5_* 與 3 個新檢查點 states/e5_gary_*.state）逐位元組相同。已提交的 states/ 檢查點只讀不寫。

### SWITCH 的複製順序（原始碼）
- SwitchPartyMon_InitVarOrSwapData（engine/menus/start_sub_menus.asm:735-856）：先把 species 1 byte 經由 hSwapTemp 互換（:770-791），再依序處理 **struct（:792-810）→ OT（:811-827）→ 暱稱（:828-844）**；每個欄位都是三次 CopyData：temp ← [b]；[b] ← [a]；[a] ← temp（temp = wSwitchPartyMonTempBuffer $CC97，ram/wram.asm:544）。所以 SWITCH 也會交換暱稱。CopyData 逐 byte 往前複製（home/copy.asm:13-34）；格子位址用 AddNTimes／SkipFixedLengthTextEntries 的 16-bit 加法（home/array.asm:3-21），**不會**像道具欄那樣在 8 bits 內繞回。
- 兩個格子的不同欄位互相重疊時，結果取決於這個順序，不等於「4 個欄位同時互換」：tests/test_e5_model.py::test_switch_overlapping_fields_follow_source_order（a = 9、b = 6：第 10 隻的 struct 範圍同時包含第 7、第 10 隻的暱稱）。
- E2 的未解「交換時 struct／OT／暱稱各自寫了哪些 byte」：寫入順序由上面的原始碼決定，模型照順序重播；下面 8 次實測中，交換後的 Owned 值（bit 數）8/8 和模型相同，整個 WRAM 在排除清單以外 7/8 逐 byte 一致（wStatusFlags5 除外；(9,185) 差 2 bytes）（比對範圍：E3 排除清單以外的 byte，加上 temp buffer；排除清單含 $C000–$D161 等，experiments/e3_routes.py `GAME_DIFF_EXCLUDE`）（見「實測」）。逐步寫入本身沒有用 hook 逐步量。

### 幾何（位址計算）
mem.layouts.party_slot_ranges + 符號表：wPartyCount $D162、wPartySpecies $D163、wPartyMons $D16A（每隻 44 bytes）、wPartyMonOT $D272、wPartyMonNicks $D2B4（各 11 bytes）。證據：results/e5_predictions.json `geometry`
- 蓋到 wPokedexOwned（$D2F6–$D308）的欄位：index 6（第 7 隻）暱稱 $D2F6–$D300、index 7 暱稱 $D301–$D30B、index 9 struct $D2F6–$D321、index 12 OT $D2F6–$D300、index 13 OT $D301–$D30B。
- 蓋到 wRivalName（$D349–$D353）的欄位：index 10 struct、11 struct、13 暱稱（$D343–$D34D）、14 暱稱（$D34E–$D358）、19 OT（$D343–$D34D）、20 OT（$D34E–$D358）。
- wPlayerName（$D157–$D161）：**以線性位址計算，沒有任何欄位碰得到**——最低的可達位址是 index 0 的 species = wPartySpecies + 0 = $D163（> $D161），struct／OT／暱稱的起點更高，index ≥ 0 且是 16-bit 加法。**但是透過 echo RAM 碰得到**：index 185 的 struct = $D16A + 44 × 185 = $F136–$F161，echo RAM $E000–$FDFF 映射到 $C000–$DDFF，所以就是 $D136–$D161，包含 wPlayerName。實測 (9, 185)：wPlayerName `98 84 8B 8B 8E 96 50 80 92 87 50`（YELLOW@ASH@）→ 11 個 $FF，和模型預測相同；遊戲沒有當掉。名人堂玩家資料畫面的名字變成一串 "9"（$FF = '9'，constants/charmap.asm:196），沒有結尾符，一路印到下面幾列。證據：results/e5_runs.json `runs[tag=6b_9_185]`（`before.wPlayerName`、`after_swap.wPlayerName`）、results/e5_6b_9_185_owned.png。（echo RAM 的映射是 Game Boy 硬體行為，這裡是 PyBoy 上的實測；真機未測。）
- 最高的格子 index 254：struct $FD12–$FD3D、OT $DD5C–$DD66、暱稱 $DD9E–$DDA8，全部在 WRAM 或 echo RAM 內，不會碰到 OAM／I/O（results/e5_predictions.json `geometry.highest_slot_fields`）。index ≥ 84 的 struct 落在 echo RAM，寫入的其實是 $C000 以後的音效、sprite、OAM 緩衝、tilemap 等。

### PM 選單的游標
- swap_party 以 poll-aware 的方式一格一格按下（actions/game.py `_menu_to`）；5c 之後 wMaxMenuItem = 254，實測選得到 index 20 和 index 185。
- PlaceMenuCursor（home/window.asm:121-190）把 ▶ 放在 wTileMap + 20 × wTopMenuItemY + wTopMenuItemX + 40 × 項目；實測 PM 選單 wTopMenuItemY = 1、wTopMenuItemX = 0（results/e5_runs.json `party_menu`），所以是 $C3B4 + 40 × index，index ≥ 9 就在 wTileMap（360 bytes）之外。它會先存下被蓋住的 tile；游標移開時，**只有在舊位置仍是 ▶ 時**才寫回 wTileBehindCursor（`cp '▶'`，home/window.asm:153-158），新位置已是 ▶ 時也不重新存 tile（:177-180）。推論：一般情況下經過的位置會被還原，但不保證——(9,185) 實測 Seen+3 = $ED（▶），經 echo 複製自 $D14C = index 87 的游標位置，表示游標經過的位置可能留下 ▶（機制未逐幀確認）。
- 寫實驗前先試了 3 組（(12,19)、(13,20)、(6,13)）：交換後 b 的游標位置留下 $ED（▶），a 的位置變成 $7F。這條**經驗規則**（`CURSOR_RULE`）加進了預測，只套用在 wTileMap 以外的位址。之後 8 次實測中 7 次成立，但其中 3 組就是推導規則用的組合，(3,6)、(3,7) 的兩個游標位置都在 wTileMap 內、規則沒有被檢驗；獨立的支持只有 (1,9)、(7,14) 的 b 規則（$ED）和 (9,185) 的 a 規則（$7F）。(9, 185) 的 b 位置 $E09C（echo → $C09C，音效 RAM）實測是 $7F 而不是 $ED（推論：被音效程式改寫，未查）。證據：results/e5_runs.json `cursor_rule_check`
- 計算：index 21–52 的游標位置落在 wOverworldMap（$C6E8–$CBFB，目前地圖的 block 緩衝），index 226–254 經由 echo RAM 也落在其中；index 98 落在 wPokedexOwned+0x0E（$D304）。這兩種情況沒有實測，預測時當作不安全（見下）。

### 預測（離線，results/e5_predictions.json）
- 範圍：a ∈ {6, 7, 9, 12, 13}（有欄位在 Owned 裡的格子）× b ∈ 0..254，兩種先後順序都算，每個檢查點 2520 組。每組記錄預測的 Owned／Seen、Owned 19 bytes 的值、每個 Owned byte 來自哪個位址（`owned_sources`、`owned_from_rival_name`；把模型套在高／低位址 byte 兩張標記圖上得到）、改到哪些路線關鍵 byte、其他存檔資料改了幾 byte。
- 路線關鍵 byte（`CRITICAL`，依 E3/E4 與程式碼）：wCurMap..wCurMapConnections $D35D–$D36F（地圖、座標、**wLastMap**（home/overworld.asm:506-509）、tileset（CheckIfInOutsideMap :686-691）、地圖標頭）；wNumberOfWarps + wWarpEntries 前 3 筆 $D3AD–$D3B9（Red's house 1F 有 3 個 warp，data/maps/objects/RedsHouse1F.asm:7-10；warp 檢查只走 wNumberOfWarps 筆，home/overworld.asm:360-445）；wStatusFlags1–7、wMovementFlags $D727–$D735（強制 warp 位元，:395-397）；wWalkBikeSurfState；wCurMapScript；wPartySpecies[0] $D163（名人堂逐隻顯示到 $FF，engine/movie/hall_of_fame.asm:39-44）。不算關鍵（理由在 JSON `not_critical`）：wDestinationWarpID（用之前會由 warp 寫入，:449-451）、wWarpEntries 第 4 筆以後、道具欄／金錢／勁敵名（之後不開道具欄；E4：金錢只影響 MONEY 數字）、wPokedexSeen（只印出來，E4 seen_151_only）、wSpriteSet..wSpriteSetID（關選單時重寫，實測 `close_diff_vars`）。
- 「安全」= Owned < 152、沒有改到關鍵 byte、沒有用到 echo RAM、游標不在 wOverworldMap 裡。排序：其他存檔資料（$D2F6–$DEE0，Owned/Seen 除外）改得越少越前面，再依 a、b 小的優先。

| 檢查點 | Owned < 152 | 其中用到 echo | 其中改到關鍵 byte | 其中游標在 wOverworldMap | 安全 |
|---|---|---|---|---|---|
| before_door_6b | 2403 / 2520 | 1693 | 636 | 610 | **298** |
| before_door_6a | 2434 / 2520 | 1692 | 658 | 610 | 312 |

（三種不安全條件會重疊，所以不是相減。）**限制**：「游標在 wOverworldMap」只檢查最後停下的兩個游標位置，不檢查途中經過的位置（見上方游標段落：經過的位置不保證還原）。6b 的 298 組安全組合中有 248 組（6a：312 組中 248 組）有 index ≥ 21 的格子，游標途中會經過 wOverworldMap（index 21–52）；實測的 4 組安全組合 index 都 ≤ 14。另外 index 155 的 struct（$EC0E–$EC39）經 echo 蓋到 wCurrentMenuItem、wTileBehindCursor、wLastMenuItem、wMenuItemToSwap（$CC26–$CC35），原始碼在 struct 複製之後重新讀這些變數來算 OT／暱稱的位址，模型卻只在開頭固定 a、b，所以含 index 155 的預測不可靠（每個檢查點 10 組，都算在 Owned < 152 的 2403／2434 裡）。
- 指定的 3 組（6b）：**(12,19) → Owned 152**（不變：index 12 的 OT = Owned 前 11 bytes，換進來的是 index 19 的 OT $D343–$D34D = 道具欄尾、wPlayerMoney、wRivalName+0..+4，在 6b 全是 $FF——E3 的第 2 ↔ 11 隻交換已經把金錢和勁敵名前 5 bytes 變成 $FF）；**(13,20) → 104**（Owned+11..+16 ← wRivalName+5..+10，+17、+18 ← wOptions、wObtainedBadges），但 index 13 的 struct（$D3A6–$D3D1）改到 wNumberOfWarps 和 warp 0–2；**(6,13) → 88**，同樣改到 warp。6a 的對照（只有預測）：(12,19) → 79（6a 的勁敵名 "BLUE@" 還在，Owned+6..+10 ← wRivalName+0..+4）。
- 6b 安全排序的前幾名：(1,9) → Owned 0、(3,6) → 72、(3,7) → 96（(6,3)、(7,3) 和它們結果相同），其他存檔資料都改 0 byte。用到勁敵名的安全組合中最前面的是 **(7,14) → 104**（index 7 的暱稱 ↔ index 14 的暱稱：Owned+11..+16 ← wRivalName+5..+10）。

### 實測（從 before_door_6b，results/e5_runs.json）
挑選：指定的 3 組、安全排序前 3 個不同的組合、勁敵名組合 (7,14)，再加 echo 檢查 (9,185)。每次交換後把實際 WRAM 和「選單打開時的 WRAM 套用模型」比對（`model_mismatch`：E3 排除清單以外的 byte，加上 wSwitchPartyMonTempBuffer；游標位址若在排除清單內則不在比對範圍，另由 `cursor_rule_check` 檢查）。

| (a, b) | 類別 | 預測 Owned | 實測 Owned | 模型差異（wStatusFlags5 以外） | 出門後 | 名人堂評語（text_ptr） | 「error」 | 截圖 |
|---|---|---|---|---|---|---|---|---|
| (12,19) | 指定 | 152 | 152 | 0 | 0x76 名人堂 | $2A53（bank 0 程式碼，同 E4） | **有**（"1 error."） | e5_6b_12_19_final.png |
| (13,20) | 指定 | 104 | 104 | 0 | 0x76 名人堂 | DexRatingText_Own100To109 | 無 | e5_6b_13_20_final.png |
| (6,13) | 指定 | 88 | 88 | 0 | **沒有 warp**（仍在 0x25，(3,7)） | — | — | e5_6b_6_13_after_door.png |
| (1,9) | 安全 1 | 0 | 0 | 0 | 0x76 名人堂 | DexRatingText_Own0To9 | 無 | e5_6b_1_9_final.png |
| (3,6) | 安全 2 | 72 | 72 | 0 | 0x76 名人堂 | DexRatingText_Own70To79 | 無 | e5_6b_3_6_final.png |
| (3,7) | 安全 3 | 96 | 96 | 0 | 0x76 名人堂 | DexRatingText_Own90To99 | 無 | e5_6b_3_7_final.png |
| (7,14) | 勁敵名 | 104 | 104 | 0 | 0x76 名人堂 | DexRatingText_Own100To109 | 無 | e5_6b_7_14_final.png |
| (9,185) | echo 檢查 | 4 | 4 | 2 | 0x76 名人堂 | DexRatingText_Own0To9 | 無 | e5_6b_9_185_final.png |

- 評語全文（玩家資料畫面第 14、16 列）：Own0To9「Look for POKéMON / in grassy areas!」、Own70To79「Go fish for some / marine POKéMON!」、Own90To99「It must have been / difficult to do!」、Own100To109「I can't believe / how good you are!」（' 在 mem/text 的解碼中顯示為 ·）。正常評語含 <CONT>，要按 A 1–2 次（`text_prompts`），和 E4 的正常評語相同。名人堂隊伍頁都是 0 頁（wPartySpecies[0] 仍是 $FF）。證據：results/e5_runs.json `summary`、`runs[*].hof`；截圖 results/e5_6b_*_{owned,rating,final}.png
- **模型**：交換後的 Owned 值（bit 數）8/8 和模型相同；整個 WRAM 在排除清單以外 8 次中 7 次與模型逐 byte 相同，唯一的差別是 wStatusFlags5（選單本身的旗標，0x40 → 0x00，不是交換寫的）；游標規則也成立。(9,185) 另外差 2 bytes：Owned+3（模型 $0F、實測 $C3）和 Seen+3（模型 $00、實測 $ED），經由 echo 它們的來源是 $D139 wIgnoreInputCounter 和 $D14C（= index 87 的游標位置）——推論：這兩個選單工作區的值在模型取樣（選單剛打開）之後、游標往下走 185 格的途中變了，未逐幀確認。
- 交換後的 Owned 在關選單、走路、出門到名人堂的整個過程都沒有再變（`after_close.owned`、`hof.owned` 等於交換後的值）。
- **(13,20) 改到 warp 卻還是到名人堂**：交換後 wNumberOfWarps = $FD（253，來自 index 20 的 struct），而原本的 warp 表跟著 index 13 的 struct 搬到 index 20 的位置。兩者相差 7 × 44 = 308 bytes，是 4 的倍數，原本的 warp 1（`07 03 00 FF`，(3,7) → LAST_MAP）落在 wWarpEntries + 4 + 308 = 第 78 筆；warp 迴圈走到第 78 筆時對上 (3,7)。實測 goBackOutside 時 wWarpedFromWhichWarp = 78、hWarpDestinationMap = $FF、wLastMap = $76 → 名人堂。也就是說，關鍵 byte 被改不一定會壞，這一組是對齊上的巧合。證據：results/e5_runs.json `runs[tag=6b_13_20].door.hooks`、`after_close.key`
- **(6,13) 沒有 warp**：index 6 的 struct（5c 的 party 區 $FF）換進 index 13 的 struct 範圍，wNumberOfWarps = 255，index 13 的 struct 範圍內的 wWarpEntries 前 9 筆（$D3AE–$D3D1）變成 $FF（`after_close.key` 的 wWarpEntries[0:12] 全 FF；`game_diff_vars` 中 wWarpEntries 改了 34 bytes），之後的筆數不在交換範圍內。按住下 240 幀 wCurMap 沒有變（`map_changed_after_frames` = null），玩家停在 (3,7)、地圖 0x25；300 幀後的畫面是一片怪的圖塊（results/e5_6b_6_13_after_door.png），原因未查。
- **(12,19) 仍然出錯**：Owned 152，名人堂顯示和 E4 baseline 相同的垃圾文字與「1 error.」。
- 副作用（`game_diff_vars`，選單打開前 → 關選單後，E3 的排除清單之外）：(1,9) 只有 wPartyMon2 各欄、wPartyMon4Nick、wPokedexOwned（19 bytes → 全 0）、wPokedexSeen（Seen 40）；(3,6)、(3,7) 只有 party 區（$D162–$D2F5）的欄位和圖鑑旗標；(7,14) 另外把 wRivalName+5..+10、**wOptions（$01 → $FF）、wObtainedBadges（$00 → $FF，8 個徽章旗標全部設起）**、wUnusedObtainedBadges、wLetterPrintingDelayFlags、wPlayerID 的第 1 byte 改成 $FF，以及 wWarpEntries+0x45 起 11 bytes（第 17 筆以後，用不到）；(13,20) 也改了 wOptions、wObtainedBadges，並把 wPlayerMoney 改成 00 00 00（MONEY 顯示 ₽0）。其餘組合的 MONEY 仍是只有 ₽（6b 的 wPlayerMoney = FF FF FF，E4）。關選單時遊戲會重寫 wSpriteSet／wSpriteSetID（`close_diff_vars`）。
- 結論：**在 6b 的狀況下，有不改到路線的交換可以讓名人堂正常顯示**，例如 (1,9)（Owned 0）、(3,6)（72）、(3,7)（96）、(7,14)（104）。指定的三組中 (12,19) 不行（6b 的勁敵名前 5 bytes 已是 $FF）；(13,20) 這次可以但依賴巧合；(6,13) 會讓門失效。

### 勁敵名（(7,14)）
(7,14) 讓 Owned+11..+16 = wRivalName+5..+10，Owned+17 = wOptions（$01）、Owned+18 = wObtainedBadges（$00），Owned+0..+10 不變（$FF）。所以 Owned = 88 + popcount(wRivalName+5..+10) + 1（計算；下表實測都符合）。在 6b 的流程裡 wRivalName+0..+4 已被 E3 第 2 ↔ 11 隻的交換改成 $FF（真實流程中也實測到：`steps.before_door.wRivalName` = `FF FF FF FF FF 89 8E 87 8D 50 50`），能用的只有 +5..+10。
- 名字表的尾巴（原始碼）：選預設名字時，GetDefaultName 從名字開頭複製 NAME_BUFFER_LENGTH = 20 bytes 到 wNameBuffer（engine/movie/oak_speech/oak_speech2.asm:192-214、constants/text_constants.asm:8），OakSpeechSlidePicLeft 再複製 NAME_LENGTH = 11 bytes 到 wRivalName（oak_speech2.asm:67-77）。名字表是 "NEW NAME@" 後接 BLUE、GARY、JOHN（data/player/names_list.asm、constants/player_constants.asm:7-9），所以 wRivalName 的第 5–10 byte 是**名字表裡下一個名字或表後 ROM 的 bytes**：BLUE → "BLUE@GARY@J"，GARY → "GARY@JOHN@@"，JOHN → "JOHN@" + 表後 6 bytes。e5_owned.py `preset_rival_buffer` 直接從 ROM 讀出這 11 bytes。

| 勁敵名 | 方式 | wRivalName（11 bytes） | Owned+11..+16 | 預測 Owned | 實測 Owned | 名人堂評語 | 「error」 |
|---|---|---|---|---|---|---|---|
| BLUE（原本） | 實測（before_door_6b） | FF×5 86 80 91 98 50 89 | 86 80 91 98 50 89 | 104 | 104 | Own100To109 | 無 |
| GARY | **模擬**（寫記憶體） | 86 80 91 98 50 89 8E 87 8D 50 50 | 89 8E 87 8D 50 50 | 108 | 108 | Own100To109 | 無 |
| JOHN | **模擬**（寫記憶體） | 89 8E 87 8D 50 50 11 46 D3 21 9F | 50 11 46 D3 21 9F | 109 | 109 | Own100To109 | 無 |
| GARY | **真實新遊戲** | 開新遊戲時 86 80 91 98 50 89 8E 87 8D 50 50；出門前 FF×5 89 8E 87 8D 50 50 | 89 8E 87 8D 50 50 | 108 | 108 | Own100To109 | 無 |

- (a) 模擬（results/e5_rival_sim.json，`simulation: true`）：載入 states/before_door_6b.state 後**直接把名字表的 11 bytes 寫進 wRivalName**（`writes` 欄記錄位址與前後值），沒有經過命名畫面，接著跑和上面相同的 (7,14) 流程。這只模擬「選了這個名字」。截圖 results/e5_sim_{gary,john}_7_14_*.png
- (b) 真實（results/e5_rival_real.json，`simulation: false`）：從全 0x00 的 SRAM 照 E0 的步驟刪檔 → text speed FAST → `new_game(rival="GARY")`（現有參數，選單第 3 項）→ 走到 1F（states/e5_gary_before_save.state）→ E1 的 `save_and_cut(31)`，classify_sram 判定 **5c**（第一次就是 5c）→ CONTINUE（states/e5_gary_state_5c.state）→ E3 6b-main 的同一串輸入（swap_party(1,10)、swap_party(9,7)、開道具欄、swap_items(30,35)、在索引 35 丟 68）→ 關選單（states/e5_gary_before_door_6b.state）→ (7,14) → 出門 → 名人堂。實測：開新遊戲後 wRivalName 和 ROM 名字表算出的 11 bytes 相同；wPlayerID = 4C DE（和 BLUE 那一局相同，所以道具欄索引 30 仍是 TM22 ×186，丟 68 後 wLastMap 0xBA → 0x76）；出門前 Owned 152、wLastMap 0x76。交換後 Owned 的 19 bytes 和模擬（GARY）**逐 byte 相同**（`vs_simulation`），名人堂評語、MONEY 也相同。截圖 results/e5_real_gary_7_14_*.png
- 結論：勁敵名的第 5–10 byte 由玩家在開頭選的名字決定，經 (7,14) 直接成為 Owned 的 6 個 byte；選 BLUE／GARY／JOHN 分別得到 Owned 104／108／109（BLUE、GARY 在真實流程實測，JOHN 只有模擬）。三者都落在 100–109 的評語，畫面文字相同；要得到其他評語需要其他交換組合（例如上面的 (1,9)、(3,6)、(3,7)）。
- 自訂名字（推論，未實測）：命名畫面的鍵盤只有 A–Z（$80–$99）、a–z（$A0–$B9）、× ( ) : ; [ ] <PK> <MN> - ? ! ♂ ♀ / . , 和空白（data/text/alphabets.asm），勁敵／玩家名字最多 7 個字（PLAYER_NAME_LENGTH − 1，engine/menus/naming_screen.asm:240-242、constants/text_constants.asm:1），送出時把 wStringBuffer 的 11 bytes 複製到 wRivalName（naming_screen.asm:156-159）。鍵盤上沒有 $FF（$FF 是 '9'，constants/charmap.asm:196；鍵盤沒有數字），單一字元最多 7 個 bit（♂ = $EF，charmap.asm:179）。所以自訂 7 個字的名字時，wRivalName+5、+6 是第 6、7 個字，+7 是 '@'（$50），+8..+10 是 wStringBuffer 先前留下的 bytes（內容未查）。推論：用 (7,14) 時 Owned ≤ 88 + 7 + 7 + 2 + 24 + 1 = 129 < 152；名字 ≤ 5 個字時 +5..+10 全是 wStringBuffer 的殘留，Owned 取決於殘留內容，未查。
## E6 前置分析：用勁敵名做傳送（推論）
本節是實驗前的分析（原始碼與位址計算），實測結果見「E6：勁敵名傳送路線（模擬與實作）」。原始碼一律是 pret/pokeyellow b452f2ab。
- 位址（符號表）：道具欄索引 i 的 id／qty 在 wBagItems + 2i／+ 2i + 1（$D31D 起，i < 128，見 E2）；wRivalName = $D349–$D353（ram/wram.asm:1937 `wRivalName:: ds NAME_LENGTH`）。所以**索引 22 = (名字第 0 字 id, 第 1 字 qty)**、23 = (第 2, 第 3)、24 = (第 4, 第 5)、25 = (第 6, 第 7)。(6a) 丟棄的索引 35 = (wXBlockCoord $D363, wLastMap $D364)（E3）。
- 路線（計算）：swap_items(22, 35) 把名字第 0、1 字換到 id = $D363、qty = $D364 = wLastMap；再丟 N = qty − 0x76 個 → wLastMap = 0x76（HALL_OF_FAME），出門就和 (6a) 一樣進名人堂（E3 H6）。數量選擇器的上限是 wMaxItemQuantity = qty，往上加到 max + 1 才繞回 1（DisplayChooseQuantityMenu，home/list_menu.asm:232-244），所以 N ≤ qty 一定選得到；需要 qty ≥ 0x77。
- 名字第 0 字 = id：命名鍵盤（data/text/alphabets.asm:9-15，大寫頁；小寫頁 :1-7 只差字母）的符號對到 TM（TM01 = $C9，constants/item_constants.asm:160-161）：<PK> $E1 = TM25、<MN> $E2 = TM26、- $E3 = TM27、? $E6 = TM30、! $E7 = TM31、♂ $EF = TM39、× $F1 = TM41、<DOT> $F2 = TM42、/ $F3 = TM43、, $F4 = TM44、♀ $F5 = TM45（字元值：constants/charmap.asm:161-185）。
- TM 一定丟得掉（原始碼）：開始選單的 .tossItem 對非重要道具、非 HM 先問數量（engine/menus/start_sub_menus.asm:464-479）；TossItem_ 只在 IsItemHM 或 IsKeyItem_ 成立時印 TooImportantToTossText（engine/items/item_effects.asm:2829-2840、2872-2878）；IsKeyItem_ 對 id ≥ HM01 不查 KeyItemFlags 表，只呼叫 IsItemHM（:2899-2927）；IsItemHM 只對 HM01 ≤ id < TM01 回傳 carry（home/names.asm:110-117）。所以 TM 的可丟性不依賴 RAM 或旗標表。字母（$80–$99、$A0–$B9）和 ( ) : ; [ ]（$9A–$9F）是 glitch id，可丟性取決於 KeyItemFlags 表之後的 bytes（未查）。**推論**：E2 未解中按 A 會離開列表的 id 0x81（slot 22）和 0x80（slot 25）就是勁敵名 BLUE@GARY@J 的 'B'（wRivalName+0）和 'A'（wRivalName+6）。
- 名字第 1 字 = qty：鍵盤上 qty ≥ 0x77 的字元中最小的是空白 $7F（charmap.asm:63）→ qty 127，丟 **9** 個（鍵盤上沒有 $77–$7E 的字元，所以 9 是最少的）；'A' $80（charmap.asm:92）→ 丟 10 個。
- 命名畫面（原始碼）：游標列 wCurrentMenuItem 1–5 是字母列、6 是大小寫切換，欄 wTopMenuItemX = 1、3、…、17（engine/menus/naming_screen.asm:272-322）；按 A 時讀游標右邊那一格畫面上的 tile 當作字元（:223-229），名字長度 < PLAYER_NAME_LENGTH − 1 = 7 才加字（:238-249，constants/text_constants.asm:1）；START 或 ED 送出（:203-214），送出時把 wStringBuffer 的 NAME_LENGTH = 11 bytes 複製到 wRivalName（:156-160）。ChooseRivalName 只拒絕空名字（wStringBuffer[0] = '@' 就重來，engine/movie/oak_speech/oak_speech2.asm:46-53），**原始碼上**開頭是符號或空白都接受。
- （使用者回覆）使用者確定遊戲中名字可以用空白開頭，所以開頭用符號應該也可以。
- **推論**：只用勁敵名的 bytes 不可能讓 Owned = 151，也拿不到最高評語（Owned 150–151，DexRatingsTable 最後兩筆門檻 150、152，engine/events/pokedex_rating.asm:72-74）。理由：鍵盤上沒有 $FF（$FF = '9'，charmap.asm:196；鍵盤沒有數字）；單一字元最多 7 個 bit（♂ $EF 和空白 $7F）；結尾符 $50 只有 2 個 bit；名字最多 7 個字，結尾符在第 ≤ 7 byte。要 Owned ≥ 150，Owned 的 19 bytes 最多只能少 2 個 bit，也就是從勁敵名搬進 Owned 的 bytes 只能是 ≤ 2 個 7-bit 字元、不能含結尾符。要檢驗的是「每一種把勁敵名搬進 Owned 的交換，搬進來的 bytes 都夠多（含結尾符的位置）」；E6 用 SWITCH 模型對所有 (a, b) 計算（見下一節）。**E6 檢驗結果：這個一般論證不成立**（有的交換只搬 2 bytes；名字短時搬進來的是殘留），但在 6a 的實際狀況下單一交換最多 Owned 137（見下一節「前置分析的檢驗」）。名人堂正常顯示只需要 Owned < 152（E4、E5）。
## E6：勁敵名傳送路線（模擬與實作）
方法：experiments/e6_rival_toss.py（資料腳本）。`sim`（Phase A）是寫記憶體的**模擬**：載入已提交的 states/after_swap_6a.state（E2：state_5c + swap_party(9, 8)，選單已關），把候選名字寫進 wRivalName+0..+6（7 bytes，+7..+10 保留原值 `91 98 50 89`；`writes` 欄有前後值），之後全部用正常輸入：open_bag → swap_items(22, 35) → 在索引 35 丟 N = qty − 0x76 → close_menus → 隊伍交換 → walk_to(3,7) → e3_routes.exit_door → 名人堂（e4_hof._run，經由 e5_owned.run_pair）。`real`（Phase B）是真的開新遊戲，沒有寫記憶體。腳本（`all` = sim → real → user view）連跑兩次，e6_timings.json 以外的 122 個輸出檔（results/e6_* 與 states/e6_real_*.state）逐位元組相同。記號同 E5：(a, b) = `swap_party(a, b)`，0-based，a 先選；道具欄索引 0-based、從列表頂端數起。

### Phase A：8 個候選名字（results/e6_sim.json `summary`）
名字 = 第 0 字 ∈ {?, ♂, <PK>, ×} × 第 1 字 ∈ {空白, A}，後接 "BLUE@"（$81 $8B $94 $84 $50；選這個是因為索引 23、24 的 id 會是 $81、$94、$50，這三個 id 在 E3 (6a) 捲動時已經畫過、沒有出事）。

| 名字（bytes 0–6） | 交換後索引 35 | 丟 N | 可丟 | 選擇器（tilemap） | 丟棄的 `game_diff` | 丟棄後 wLastMap | 「Threw away」 |
|---|---|---|---|---|---|---|---|
| ? BLUE（E6 7F …） | TM30 ×127 | 9 | 是 | `×09` | 只有 wLastMap 0x7F → 0x76 | 0x76 | TM30. |
| ?ABLUE（E6 80 …） | TM30 ×128 | 10 | 是 | `×10` | 只有 wLastMap 0x80 → 0x76 | 0x76 | TM30. |
| ♂ BLUE（EF 7F …） | TM39 ×127 | 9 | 是 | `×09` | 只有 wLastMap | 0x76 | TM39. |
| ♂ABLUE（EF 80 …） | TM39 ×128 | 10 | 是 | `×10` | 只有 wLastMap | 0x76 | TM39. |
| <PK> BLUE（E1 7F …） | TM25 ×127 | 9 | 是 | `×09` | 只有 wLastMap | 0x76 | TM25. |
| <PK>ABLUE（E1 80 …） | TM25 ×128 | 10 | 是 | `×10` | 只有 wLastMap | 0x76 | TM25. |
| × BLUE（F1 7F …） | TM41 ×127 | 9 | 是 | `×09` | 只有 wLastMap | 0x76 | TM41. |
| ×ABLUE（F1 80 …） | TM41 ×128 | 10 | 是 | `×10` | 只有 wLastMap | 0x76 | TM41. |

- 交換（8 個都一樣，`names.*.route.swap.game_diff`）：只有 4 bytes——wRivalName+0、+1 ← (0x01, 0x00)（原本索引 35 的 wXBlockCoord、wLastMap），wXBlockCoord ← 名字第 0 字，wLastMap ← 名字第 1 字。8 個都沒有出現 TooImportantToToss（`tossable` = true），和前置分析的原始碼推論一致。整段道具操作（打開道具欄前 → 關選單後）在 E3 排除清單之外只改了 wRivalName（+0、+1 變成 `01 00`）、wXBlockCoord、wLastMap（`route.route_diff`）。截圖 results/e6_sim_<名字>_after_swap.png、_after_toss.png
- 數量顯示：TM30 ×127 畫成 `×<02>7`（十位數 tile = $F6 + 12 = $102 → $02，和 E3 qty ≥ 100 的觀察相同；results/e6_sim_q_sp_after_row035.png）。

### 隊伍交換的選擇（6a 的狀況）
預測（results/e6_sim.json `prediction_primary`，用 "? BLUE" 丟棄後、選單關閉的 WRAM，E5 的 assess／安全規則）：2520 組中 Owned < 152 的 2434 組、安全 312 組。**E5 的結果不能直接搬過來**：
- (1,9) → **Owned 152**（6b 是 0）：6a 沒有做 6b 的第 2 ↔ 11 隻交換，index 1 的 struct 仍是 5c 的 $FF，換進 index 9 的 struct（範圍含 Owned 全部 19 bytes）後還是全 $FF。不安全，沒有實測。
- (3,6) → 64、(3,7) → 88（6b 是 72、96），(7,14) → 104，三者都安全；(3,6)、(3,7) 在圖鑑旗標與 party 區以外的存檔資料改 0 byte，(7,14) 改 55 bytes（wRivalName+5..+10、wOptions、wObtainedBadges 等，同 E5）。新的安全前幾名 (2,6) → 64、(2,7) → 88、(4,6) → 64；用到勁敵名的安全組合最前面是 (12,19) → 76（Owned+6..+10 ← wRivalName+0..+4 = `01 00 81 8B 94`）。
- 先後順序：「隊伍交換在道具操作之前」和「之後」兩種都算（`e5_pairs`、`top_safe_new`、`rival_sourced_safe` 的 `final_images_equal`、`final_image_diff`、`before_order_touches_bag_list`）。模型（同一個起始 WRAM，SWITCH 模型 + 道具交換／丟棄模型）上，實測的 7 組中 **6 組兩種順序的最終 WRAM 相同**（(3,6)、(3,7)、(7,14)、(2,6)、(2,7)、(4,6)），**(12,19) 不同**（差在 $D2FC、$D2FD、$D349、$D34A、$D363、$D364）：先交換隊伍會改到索引 19–24 的 bytes（wBagItems 尾、wPlayerMoney、wRivalName+0..+4），其中包括索引 22，所以之後 swap_items(22, 35) 換進 wLastMap 的不再是名字第 1 字。(3,6)、(3,7)、(2,6)、(2,7)、(4,6) 在「之前」的順序不碰道具列表 0–35 的 bytes（wNumBagItems..wLastMap）；(7,14) 會改到索引 24–29 的 bytes（wRivalName+5..+10、wOptions、wObtainedBadges、wUnusedObtainedBadges、wLetterPrintingDelayFlags、wPlayerID+0 = $D34E–$D358），但不碰索引 22、35，最終 WRAM 仍相同。實測 (3,6) 兩種順序（`order_measured`，「之前」的順序同樣先寫入勁敵名，記在 `writes_before_order`）：最終 WRAM 在 E3 排除清單以外**完全相同**，Owned 都是 64。**選「之後」**：道具操作的輸入和畫面與已驗證的流程（E3 (6a)）相同，交換是出門前最後一個改動（同 E5），也是簡報的實作順序；(12,19) 的結果顯示「之前」的順序不是對所有組合都等價。
- **選定 (3,6)**：實測順序中第一個成功的組合（E5 已在 6b 實測過、6a 預測安全、只改 wPartyMon4Nick 與 wPokedexOwned）。

實測（從 "? BLUE" 丟棄後的狀態，results/e6_sim.json `party_summary`、`names.q_sp.party_runs`）：

| (a, b) | 類別 | 預測 Owned | 實測 Owned | 模型差異（wStatusFlags5 以外） | 出門後 | 名人堂評語 | 「error」 | MONEY |
|---|---|---|---|---|---|---|---|---|
| (3,6) | E5 組合 | 64 | 64 | 0 | 0x76 名人堂 | DexRatingText_Own60To69 | 無 | ₽3000 |
| (3,7) | E5 組合 | 88 | 88 | 0 | 0x76 名人堂 | DexRatingText_Own80To89 | 無 | ₽3000 |
| (7,14) | E5 組合 | 104 | 104 | 0 | 0x76 名人堂 | DexRatingText_Own100To109 | 無 | ₽3000 |
| (2,6) | 新安全 | 64 | 64 | 0 | 0x76 名人堂 | DexRatingText_Own60To69 | 無 | ₽3000 |
| (2,7) | 新安全 | 88 | 88 | 0 | 0x76 名人堂 | DexRatingText_Own80To89 | 無 | ₽3000 |
| (4,6) | 新安全 | 64 | 64 | 0 | 0x76 名人堂 | DexRatingText_Own60To69 | 無 | ₽3000 |
| (12,19) | 勁敵名 | 76 | 76 | 0 | 0x76 名人堂 | DexRatingText_Own70To79 | 無 | ₽ 後接 6 個 tile $05 |
| 對照：不交換 | — | — | 152 | — | 0x76 名人堂 | $2A53（同 E4，複製 621 bytes） | **有**（"1 error."） | ₽3000 |

- 評語全文：Own60To69「Oh! This is get- / ting even better!」（results/e6_sim_q_sp_3_6_final.png）。對照組截圖 results/e6_sim_q_sp_control_final.png（垃圾文字與 E4 相同）。
- (12,19) 的 MONEY：index 19 的 OT 範圍含 wPlayerMoney，換進 $FF → 和 E4 的 6b 一樣只顯示 ₽；它另外改到 wSouth/West/EastConnectedMap、wNumSigns、wSignCoords 等地圖標頭附近的 bytes（`game_diff_vars`，不在 E5 的 CRITICAL 範圍內），這次仍到得了名人堂，影響未查。
- 其他 7 個名字都用 (3,6) 跑完整流程：全部 Owned 64、名人堂 Own60To69、無「error」（`names.<名字>.party_run`）。

### Phase B：真實新遊戲（results/e6_real.json）
名字選 "? BLUE"（TM30 ×127、丟 9 = 最少）。全 0x00 的 SRAM → 刪檔 → text speed FAST → NEW GAME，玩家名 YELLOW（選單），勁敵名選 NEW NAME，在命名畫面輸入 `?`、空白、`B`、`L`、`U`、`E` 後按 START 送出（actions.game.type_name；每個鍵記在 `steps.naming_log`：都在大寫頁，? = 第 5 列第 2 欄（log：`row` 5、`column` 1），空白 = 第 3 列第 9 欄（`row` 3、`column` 8））→ 走到 1F（states/e6_real_before_save.state）→ `save_and_cut(31)` → classify_sram 判定 **5c**（第一次就是）→ CONTINUE（states/e6_real_state_5c.state）→ swap_party(9,8) → 關選單 → 開道具欄 → swap_items(22,35) → 在 35 丟 9 → 關選單（states/e6_real_after_toss.state）→ (3,6) → 出門 → 名人堂。
- **遊戲接受了開頭是 ? 和空白的名字**：開新遊戲後 wRivalName = `E6 7F 81 8B 94 84 50 00 00 00 00`（"? BLUE"；第 7–10 byte 是 wStringBuffer 的殘留 $00），CONTINUE 後相同（`steps.after_new_game`、`steps.state_5c`）。和（使用者回覆）一致。
- 結果：交換第 10 ↔ 9 隻後 Owned 152；交換道具後索引 35 = TM30 ×127；丟 9 個後排除清單之外只有 wLastMap 0x7F → 0x76；(3,6) 後 Owned 64（預測 64，模型差異 0）；出門 goBackOutside 時 wLastMap = 0x76、wWarpedFromWhichWarp = 1 → wCurMap 0x76 名人堂；評語 Own60To69，無「error」，MONEY ₽3000。截圖 results/e6_real_3_6_{owned,rating,final}.png
- **和 Phase A 比較**（`vs_simulation`）：索引 22／35 交換前後的 bytes、交換與丟棄的 `game_diff`、選擇器、wLastMap、丟棄後的 Owned 全部相同；(3,6) 後 Owned 的 19 bytes **逐 byte 相同**（`00`×11、`FF`×8）；名人堂評語、MONEY 相同。唯一不同的是 wRivalName+7..+10：模擬保留了 after_swap_6a 的 `91 98 50 89`（GARY 的殘留），真實是 `00 00 00 00`。
- 這個差別在畫面上看得到：從索引 24 捲到 33 時，模擬回答了 4 次文字 prompt（在 slot 26–29，`names.q_sp.route.rows_before_swap`），真實流程 0 次。推論：prompt 來自索引 27 的 id = wRivalName+10（模擬是 $89，E3 已知它的名字含 prompt；真實是 $00）。

### 使用者操作用的畫面證據
results/e6_user_view.json（Phase A "? BLUE" 與 Phase B）：**編號慣例**（JSON 的 `note` 也有）：道具欄 `index_from_top` 從 0 起算（`row_1based` = 玩家數的第幾列）；隊伍 `pair` 從 0 起算（`mons_1based` = 第幾隻）；命名畫面 `row` 是 1–5（1 = 最上面的字母列），`column` 從 0 起算（本文寫的「第 n 欄」= `column` + 1）。內容：命名畫面每個鍵（頁、列、欄、按鍵）；道具列表索引 20–24、33–37 每列畫面上的名字與數量文字（含解碼不了的 tile）與途中的 prompt；交換後的索引 22、35；數量選擇器在 N 時的畫面；PM 選單選第 a+1、b+1 隻時的畫面（5c 的 PM 選單除了游標以外是空白，index ≥ 9 時游標在畫面外，`cursor_on_screen`）；截圖 results/e6_real_*.png、e6_sim_q_sp_*.png。選擇器截圖（results/e6_real_chooser.png、e6_sim_q_sp_chooser.png）是「只看畫面」的重播：從丟棄前的狀態用相同的輸入打開選擇器、選到 N 後停 30 幀再截圖（actions.game.toss 選到 N 後立刻確認，LCD 還沒更新），這個重播不影響路線。本專案不另寫操作步驟。

### 前置分析的檢驗：勁敵名能讓 Owned 到多少（計算，results/e6_sim.json `owned_bound`）
- 對 0–254 的所有 (a, b)，用 SWITCH 模型（e5_owned.provenance）找出把 wRivalName 的 bytes 搬進 Owned 的組合：22 組，搬進來的勁敵名位置只有 4 種：{+0, +1}（4 組，例如 (7,13)）、{+0..+4}（4 組）、{+5..+10}（12 組，例如 (7,14)）、{+0..+10}（2 組，經由 echo，例如 (9,197)）。
- **前置分析中「每一種都至少搬 5 bytes、含結尾符」不成立**：{+0, +1} 只有 2 bytes；{+5..+10} 在名字 ≤ 4 個字時全是 wStringBuffer 的殘留，名字本身不限制它們。所以只靠「鍵盤字元 ≤ 7 bits、結尾符 2 bits」的一般論證，排除不了 Owned 150–151（{+0, +1} 放兩個 7-bit 字元、其他 Owned bytes 若全是 $FF，就是 150；{+5..+10} 的殘留若是 $FF，甚至可能 152）。
- 在 6a 的實際狀況（after_swap_6a 的 WRAM：Owned 中不是來自勁敵名的 bytes 用模型算出的值，勁敵名的 bytes 取最大可能：字元 7 bits、結尾符 2、殘留 8）：22 組中最多 **Owned 137**（(7,14)、(13,20)；安全組合中最多也是 137）；{+0, +1} 的 4 組都是 104，而且改到 warp 表（不安全）。所以**在 6a、單一交換的範圍內，勁敵名拿不到 Owned 150–151（最高評語）**；這是模型計算，不是實測，也不涵蓋多次交換的組合。
## E7：最少操作路線
（「最少操作」只是和本專案測過的 6a、6b、E6 相比。）

方法：experiments/e7_minimal.py（資料腳本）。`predict` 只用模型（E5.predict_image = mem.layouts.simulate_switch + E5 的游標規則，加上 E6.bag_model），不按鍵；`sim`（Phase A）是寫記憶體的**模擬**：載入已提交的 states/state_5c.state（**不是** after_swap_6a：隊伍交換的順序不同），把 wRivalName 寫成「名字 + $50 + $00 填滿」11 bytes（`writes` 欄有前後值），之後全部用正常輸入；`real`（Phase B）是真的開新遊戲，沒有寫記憶體。路線：open_party → swap_party(3, 6) → swap_party(8, 9)（**同一次打開選單**，中間不關）→ 關選單 → open_bag → swap_items(22, 35) → 在索引 35 丟 9 → 關選單 → walk_to(3,7) → e3_routes.exit_door → 名人堂（e4_hof._run）。出門前不再交換隊伍。記號同 E5/E6：(a, b) = `swap_party(a, b)`，0-based，a 先選；第 n 隻 = index + 1；道具欄索引 0-based、從列表頂端數起。腳本（`all` = predict → sim → real → view）連跑兩次，e7_timings.json 以外的 113 個輸出檔（results/e7_* 與 states/e7_real_*.state）逐位元組相同。為了列出索引 20–25、33–38，e6_rival_toss.bag_route 多了可省略的 `rows` 參數（預設值不變；重跑 E6 `sim` 的輸出逐位元組相同）。

### 一次打開選單交換兩組（原始碼與實測）
- 原始碼：第二次按 A 時 HandlePartyMenuInput 走 `.handleSwap` → `farcall SwitchPartyMon` → `jp HandlePartyMenuInput`（home/pokemon.asm:316-320）；SwitchPartyMon 交換資料後重畫隊伍選單（engine/menus/start_sub_menus.asm:701-707），SwitchPartyMon_InitVarOrSwapData 結尾把 wMenuItemToSwap 清成 0（:844-846）。中間沒有寫 wCurrentMenuItem，所以游標應該停在第二次選的格子，選單仍在「Choose a POKéMON」。
- 實測（Phase A 4 個名字與 Phase B 都相同，results/e7_sim.json `summary[*].party_steps`、results/e7_real.json `summary.party_steps`）：

| 選取 | 游標起點（wCurrentMenuItem） | 按 | 選取後 |
|---|---|---|---|
| 第 4 隻（index 3） | 0 | 下 ×3 | — |
| 第 7 隻（index 6） | 3 | 下 ×3 | 交換完成；wCurrentMenuItem = 6、wMenuItemToSwap = 0、選單仍開著 |
| 第 9 隻（index 8） | 6 | 下 ×2 | — |
| 第 10 隻（index 9） | 8 | 下 ×1 | 交換完成；wCurrentMenuItem = 9、wMenuItemToSwap = 0、選單仍開著 |

  合計 9 次方向鍵。**不必重新打開選單**：actions.game.swap_party 原本就以「選單在輪詢」結束，連續呼叫兩次即可，沒有修改。index 9 的游標在畫面外（E5：index ≥ 9 的 ▶ 在 wTileMap 之外），選第 10 隻時畫面上看不到游標（results/e7_real_8_9_party_second.png、`cursor_on_screen` = false）。E6 順序的總按鍵數這裡沒有量（簡報估 18 次；第二次打開選單時游標從哪裡開始沒有記錄）。

### 預測（模型，results/e7_predict.json）
從 state_5c + 名字（"? " 時 wRivalName = `E6 7F 50 00 00 00 00 00 00 00 00`）：
- 一次選單的順序 (3,6) → (8,9)：交換後 **Owned 88、Seen 128**、wNumBagItems $FF、索引 22 = `E6 7F`、索引 35 = `01 00`、wLastMap $00；道具交換、丟 9 之後 wLastMap $76，Owned／Seen 不變。E6 的順序 (9,8) → 道具 → (3,6)：**Owned 64、Seen 152**。和簡報的數字相同。
- 每一步的值（模型；實測相同，results/e7_user_view.json `party_visit[*].after`）：(3,6) 後 **Owned 88、Seen 0**；(8,9) 後 **Owned 88、Seen 128**。(8,9) 會把 Owned 19 bytes 整個重寫，但 Owned+0..+10 換進來的又是 $FF，所以 Owned 數字不變，只有 Seen 從 0 變 128。
- 原因（模型計算）：先做 (3,6)，index 6 的暱稱（= Owned+0..+10，5c 是 $00）和 index 3 的暱稱（$D2D5–$D2DF，$FF）互換 → Owned+0..+10 = $FF（88）；再做 (8,9)，index 8 的 struct（$D2CA–$D2F5，其中 $D2D5–$D2DF 現在是 $00）換進 index 9 的 struct（$D2F6–$D321），其中 $D2CA–$D2D4（$FF）落在 Owned+0..+10、$D2D5–$D2DF（$00）落在 Owned+11..+18 與 Seen+0..+2、$D2E0–$D2F5（$FF）落在 Seen+3..+18 → 11 × 8 = 88、16 × 8 = 128。
- 兩種順序的最終 WRAM 只差在 $D2F6–$D30B（Owned 19 bytes + Seen 前 3 bytes）、$CCA2–$CCBD 與 $CCBF–$CCC2（wSwitchPartyMonTempBuffer 的一部分），以及 **$C51C**（簡報沒列；wTileMapBackup+$14，E3 排除清單的「union scratch」$C508–$CBFB）：index 9 的游標位置在 wTileMap 之外，E5 的游標規則（e5_owned.py `CURSOR_RULE`、`cursor_writes`）在 b 的位置寫 $ED、在 a 的位置寫 $7F。一次選單的 (8,9) 是 b = 9 → 預測 $ED；E6 順序的 (9,8) 是 a = 9 → 預測 $7F（(3,6) 兩個位置都在 wTileMap 內，不寫）。所以模型預測 $C51C 是 $ED 對 $7F。實測見 Phase A「E6 順序的對照」：交換當下確實是 $ED／$7F，但出門前兩種順序都是 $10，這個差別沒有出現。兩種順序的差別和 E5.critical_addrs() **沒有重疊**（`orders_differ_critical` = []）；一次選單路線整體改到的關鍵 byte 只有路線本來要改的 wXBlockCoord、wLastMap。4 個名字結果相同（名字只影響索引 22 的 id 和 wRivalName+2..+6）。

### Phase A：4 個名字（results/e7_sim.json `summary`）

| 名字 | wRivalName（寫入） | 交換後 Owned／Seen（預測 → 實測） | 模型差異（wStatusFlags5 以外） | 交換後索引 35 | 索引 23–25 的畫面 | 捲動時 prompt | 可丟（N = 9） | 丟棄後 wLastMap | 名人堂評語 | 「error」 |
|---|---|---|---|---|---|---|---|---|---|---|
| "? " | E6 7F 50 00×8 | 88／128 → 88／128 | 0 | TM30 ×127 | ETHER ×0、`<17>×<43><2A>` ×0 兩列 | 0 | 是，`×09` | 0x76 | Own80To89 | 無 |
| "?"+6 空白 | E6 7F×6 50 00×3 | 88／128 → 88／128 | 0 | TM30 ×127 | id $7F 的亂碼名字三列（數量 `×<02>7`、`×<02>7`、`×80`） | 0 | 是，`×09` | 0x76 | Own80To89 | 無 |
| "<PK>"+6 空白 | E1 7F×6 50 00×3 | 88／128 → 88／128 | 0 | TM25 ×127 | 同上 | 0 | 是，`×09` | 0x76 | Own80To89 | 無 |
| "<PK> " | E1 7F 50 00×8 | 88／128 → 88／128 | 0 | TM25 ×127 | 同 "? " | 0 | 是，`×09` | 0x76 | Own80To89 | 無 |

- 「模型差異」是 E5 的比對（E3 排除清單以外的 byte，加上 temp buffer）：每次交換後、關選單後、丟棄後都和模型逐 byte 相同；唯一的差別是第一次交換時的 wStatusFlags5（0x40 → 0x00，同 E5，選單本身的旗標）。游標規則：(8,9) 後 $C51C 實測 $ED，和規則相同（`cursor_rule_check`）。
- 隊伍交換的 `game_diff`（打開選單前 → 關選單後，排除清單以外）：wPartyMon3Nick、wPartyMon5Nick、wPartyMon6Nick（$FF → $00）、wPokedexOwned+0..+10、wPokedexSeen+3..+18、wNumBagItems、wBagItems+1..+4（$00 → $FF）。道具交換只改 4 bytes（wRivalName+0、+1 ← `01 00`；wXBlockCoord ← 名字第 0 字；wLastMap ← $7F），丟 9 只改 wLastMap $7F → $76，整段道具操作只改 wRivalName、wXBlockCoord、wLastMap（同 E6）。出門 goBackOutside 時 wLastMap = 0x76 → wCurMap 0x76 名人堂（`route.door_hof.door.hooks`）。
- 名人堂：評語 Own80To89「Do you like to / collect things?」，無「error」，MONEY ₽3000，按 A 1 次（`text_prompts`），隊伍頁 0 頁。截圖 results/e7_sim_<名字>_{owned,rating,final}.png。
- 列表畫面（索引 20–25、33–38，`rows_before_swap`）：索引 21 是 CARD KEY、33 HM03、34 ?????、35 交換前 MASTER BALL ×0（wXBlockCoord $01、wLastMap $00）、37 POKé BALL ×4、38 ITEMFINDER；交換後索引 22 = MASTER BALL ×0、索引 35 = TM30（或 TM25）`×<02>7`。名字短時索引 23–25 的 id 是 $50（ETHER）、$00；名字 7 個字時是 $7F（亂碼名字）。4 個名字從索引 20 捲到 38 都沒有文字 prompt（`prompts_while_scrolling` = 0）。和 E6 Phase A 的差別（推論）：E6 從 after_swap_6a 只寫 7 bytes、保留了 +7..+10 的 `91 98 50 89`，索引 27 的 id $89 帶 prompt；這裡 +7..+10 是 $00。
- **E6 順序的對照**（"? "，`e6_order_cross_check`、`e6_order_summary`）：(9,8) 後 Owned 152；道具交換、丟 9 → wLastMap 0x76；(3,6) 後 Owned 64（預測 64，模型差異 0）；名人堂 Own60To69，無「error」，和 E6 的結果相同。兩種順序的實測最終 WRAM（出門前，`orders_measured`）：排除清單以外只差 wPokedexOwned、wPokedexSeen+0..+2；temp buffer 差 $CCA2–$CCBD、$CCBF–$CCC2；存檔資料範圍內另外只有 $DA43–$DA44（遊戲時間）；關鍵 byte 沒有差別。這些都和預測相同，**唯一不同的是 $C51C**：交換當下實測和游標規則相同（一次選單 (8,9) 後 $ED、E6 順序 (9,8) 後 $7F，`names.q_sp.route.party_visit.steps[1].cursor_rule_check`、`e6_order_cross_check.party_first.steps[0].cursor_rule_check`），但出門前兩種順序都是 $10（`orders_measured.cursor_rule_addrs_final`；`orders_measured.excluded_summary` 也沒有「union scratch」類別的差異），所以模型預測的 $C51C 差別沒有出現。推論：之後的選單／文字框呼叫 SaveScreenTilesToBuffer1，把整個畫面（360 bytes）複製到 wTileMapBackup（home/tilemap.asm:30-34；例如 start_sub_menus.asm:34），蓋掉了 $C51C；模型不模擬這些寫入。$C51C 在排除清單內，不影響路線。其他 3 個名字只跑一次選單的順序，它們的 E6 順序只有模型（4 個都是 Owned 64）。
- 先前沒有記錄的試跑（從 after_swap_6a、E6 順序：4 個名字都丟得掉、0 次 prompt、Owned 64）：這裡從 state_5c 正式重做，4 個名字的丟棄與 prompt 結果相同；E6 順序的 Owned 64 只用 "? " 實測。

### Phase B：真實新遊戲（results/e7_real.json）
全 0x00 的 SRAM → 刪檔 → text speed FAST → NEW GAME，玩家名 YELLOW（選單），勁敵名選 NEW NAME，在命名畫面輸入 `?`、空白後按 START（actions.game.type_name；大寫頁，? = 第 5 列第 2 欄（`row` 5、`column` 1），空白 = 第 3 列第 9 欄（`row` 3、`column` 8））→ 走到 1F（states/e7_real_before_save.state）→ `save_and_cut(31)` → classify_sram 判定 **5c**（第一次就是）→ CONTINUE（states/e7_real_state_5c.state）→ 一次選單交換 (3,6)、(8,9) → 關選單 → 道具交換、丟 9 → 關選單（states/e7_real_after_toss.state）→ 出門 → 名人堂。
- **wRivalName = `E6 7F 50 00 00 00 00 00 00 00 00`**（開新遊戲後，`steps.after_new_game`，`equals_brief_buffer` = true）：名字 2 個字時，結尾符之後的 8 bytes 都是 $00（實測只知道是 $00；送出時複製的是 wStringBuffer 的 11 bytes（naming_screen.asm:156-160），所以推論這 8 bytes 是 wStringBuffer 裡原本的值，同 E6 "? BLUE" 的 +7..+10）。wPlayerID = 4C DE（同 E5/E6）。
- 結果：交換的游標移動、每次交換後的 Owned／Seen（88／128）、索引 22／35 交換前後、交換與丟棄的 `game_diff`、列表 20–25／33–38 的畫面與 prompt（0 次）、選擇器 `×09`、丟棄後 wLastMap 0x76、名人堂（Own80To89、無「error」、₽3000）**全部和 Phase A "? " 相同**（`vs_simulation.equal` 全為 true）。和 E6 的 Phase B 不同，這次 Phase A 寫入的值（$00 填滿）和真實命名的結果一致，連 wRivalName 也相同。模型差異 0（交換後、丟棄後，`route.after_party_model`、`route.after_toss_model`）。截圖 results/e7_real_{owned,rating,final}.png。

### 使用者操作用的畫面證據
results/e7_user_view.json（Phase A "? " 與 Phase B）：**編號慣例**（JSON 的 `note` 也有）：道具欄 `index_from_top` 從 0 起算（`row_1based` = 第幾列）；隊伍 `pair` 從 0 起算（`mons_1based` = 第幾隻），`moves` 是從 `cursor_started_at`（0-based 的 wCurrentMenuItem）起按上／下的次數；命名畫面 `row` 是 1–5、`column` 從 0 起算。內容：命名畫面每個鍵（頁、列、欄、按鍵）與送出；PM 選單 4 次選取各自的游標起點、按鍵數、畫面與截圖（results/e7_real_{3_6,8_9}_party_{first,submenu,second,after}.png）；道具列表索引 20–25、33–38 的名字與數量文字（含解碼不了的 tile）與 prompt；交換後索引 22、35；數量選擇器 N = 9（results/e7_real_chooser.png，「只看畫面」的重播，同 E6）；名人堂最後畫面第 12–17 列、評語要按 A 的次數（`hof_text_prompts` = 1）與 MONEY（`hof_money_row10`，₽3000）。

### 限制
- 只在 PyBoy（CGB 模式）上實測；真機未驗證。
- 名字只試了 4 個（第 1 字都是空白 → 丟 9）；真實新遊戲只做 "? "。殘留 $00 只測了這一種輸入順序（`?`、空白、START）。
- E6 順序的對照只用 "? " 實測；其他名字的 E6 順序只有模型。
- 勁敵名 +0、+1 在路線中變成 `01 00`（同 E6），名人堂之後（勁敵登場、存檔）的影響未觀察。
## 假說狀態（H1–H8）
| 假說 | 狀態 | 證據 |
|---|---|---|
| H1 刪檔把 SRAM 全填 0xFF | 成立（all_ff = true，從全 0x00 起始） | results/e0_sram_after_delete.bin、results/e0_env.json |
| H2 (5c) 是部分寫入，未寫區段保留 0xFF | 成立：5c 的 SRAM 中 sPartyData 404 bytes 全為 0xFF，其餘 sGameData 已寫且 checksum 正確 | results/e1_sram/0031_5c.bin、results/e1_frame_diffs.json、results/e1_sweep.json |
| H3 Seen = 152 是 seen 旗標全 0xFF | 5c 載入當下不成立（dex_seen = 0，E1）；**交換第 10、9 隻之後成立**：wPokedexSeen、wPokedexOwned 19 bytes 全變 0xFF，seen = owned = 152（E2）。0xFF 來自 5c 的 party 暱稱區，經由第 9、10 隻 struct 範圍互換搬進圖鑑旗標。E4：Seen = 152 只被印出，不影響錯誤訊息（seen_151_only 仍出錯） | results/e1_sweep.json `runs[2].classify_first`、results/e2_key_vars.json、results/e2_swap_6a_diff.json `struct_exchange_check`、results/e4_ablation.json |
| H4 (5c) wPartyCount = 0xFF 且 wPartySpecies[0] = 0xFF | 成立：wPartyCount = 0xFF、wPartySpecies[0..6]（7 bytes）= 0xFF；PM 選單畫面空白、wMaxMenuItem = 254，可選到第 10 隻並完成 SWITCH（E2）。第 11 隻也選得到：E3 (6b) 的 swap_party(1,10)（第 2 ↔ 第 11）完成交換，`game_diff` 等於第 2 隻 struct $D196–$D1C1 和第 11 隻 struct $D322–$D34D 互換（wPlayerMoney → FF FF FF 等，見 E3「套路 (6b)」）。這只表示在 5c 的 PM 選單（wMaxMenuItem = 254）中第 11 隻可以被選取並參與交換。E5：從 before_door_6b 實測 8 組交換（index 最高 20 與 185），全部完成、沒有當機；交換後的 Owned 值（bit 數）8/8 和 SWITCH 模型相同，整個 WRAM 在 E3 排除清單以外 7/8 逐 byte 一致（wStatusFlags5 除外；(9,185) 差 2 bytes）（results/e5_runs.json）。E4：名人堂依 wPartySpecies 逐隻顯示到 $FF（不讀 wPartyCount），所以 5c 的隊伍頁是 0 頁；隊伍狀態和錯誤訊息無關 | results/e1_sweep.json `state_5c`、results/e2_key_vars.json `state_5c`、results/e2_swap_6a_diff.json `party_menu_at_open`、results/e2_party_menu_5c.png、results/e3_6b_steps.json 第 2 步 `game_diff`、results/e4_ablation.json、results/e5_runs.json |
| H5 wNumBagItems = 0xFF | 5c 載入當下不成立（= 0，E1/E2）；**交換第 10、9 隻之後成立**：wNumBagItems 0x00 → 0xFF（第 10 隻的 struct/暱稱範圍覆蓋 wNumBagItems）。「丟棄 N 個 = 某 byte 減 N」：E2 抽樣 N = 1，32/32 符合 mem.layouts 的位址（18 個不同的 byte）；E3 另外實測 N = 138（索引 35，wLastMap 0x00 → 0x76）和 N = 68（6b-main 索引 35，wLastMap 0xBA → 0x76；6b-alt 索引 73，wWarpEntries+2 0xBA → 0x76），都是預測的 qty byte 剛好減 N（mod 256），排除清單之外沒有其他變化。交換：E3 的 swap_items(30, 35)、(30, 73) 的 `game_diff` 只有預測的兩格 id/qty 共 4 bytes 互換（$D359/$D35A ↔ $D363/$D364、$D359/$D35A ↔ $D3AF/$D3B0）。這些實測的索引都 < 128，沒有實測 ≥ 128 的別名格子的交換。位址在 8 bits 內繞回（索引 i → slot i mod 128），所以道具欄實際只延伸到 wBagItems 之後 256 bytes（$D41C），不是 $D51A | results/e2_key_vars.json、results/e2_swap_6a_diff.json、results/e2_toss_samples.json、results/e3_6a_steps.json 第 6 步、results/e3_6b_main_steps.json 第 7、8 步、results/e3_6b_alt_steps.json 第 7、8 步 |
| H6 (6a)/(6b) 最後改到地圖 ID 或 warp 目的地相關的 byte，所以出門會 warp 進名人堂 | (6a) 成立：丟棄 138 個把 wLastMap（$D364，畫面上第二個 MASTER BALL 的 qty byte）0x00 → 0x76；1F 門口 warp 的目的地是 LAST_MAP，WarpFound2 .goBackOutside 直接把 wLastMap 當成新地圖（home/overworld.asm:482-509），實測 wCurMap → 0x76 HALL_OF_FAME。wWarpEntries／wDestinationWarpID 沒有被改。(6b) 成立（在使用者選定的交換目標 35 下：TM22×186 換到 qty byte = wLastMap 的格子再丟 68 → wLastMap 0x76 → 名人堂）；字面讀法的目標 73 不會 warp（改到的是 wWarpEntries+1/+2，出門到 PALLET_TOWN）。**E6（勁敵名路線）也成立**：swap_items(22, 35) 把勁敵名第 0、1 字換到 (wXBlockCoord, wLastMap)，丟 N = qty − 0x76（"? BLUE" 丟 9）→ wLastMap 0x76 → 名人堂；模擬 8 個名字與真實新遊戲（"? BLUE"）皆實測 | results/e3_6a_steps.json、results/e3_6a_after_door.png、results/e3_6b_main_steps.json、results/e3_6b_alt_steps.json、results/e3_6b_main_after_door.png、results/e3_6b_alt_after_door.png、results/e6_sim.json、results/e6_real.json |
| H7 名人堂錯誤訊息：評價程式用 Owned 查表，Owned = 152 時越過表尾、讀到表後的資料當文字指標；「隊伍異常」為次要候選；MONEY 只有 ₽ 是 wPlayerMoney = FF FF FF | **主要假說成立**：DexRatingsTable 最後門檻 152（`jr c` = owned < 門檻，engine/events/pokedex_rating.asm:12-21、74），owned = 152 → 停在表後 $4207（DexRatingText_Own10To19+1，門檻 155）→ 指標 $2A53（bank 0 程式碼）→ 複製 621 bytes 到 wDexRatingText 印出 → 第一個 $00 觸發 <NULL> 的除錯字串「1 error.」（hTextID = 1）。消去：只清 1 個 owned bit 就消失；seen 151、隊伍 0 隻／1 隻、金錢合法都仍出錯（6a、6b 皆同）。**「隊伍異常」不成立**（名人堂只依 wPartySpecies 顯示隊伍頁，不影響評價）。**MONEY 成立（6b）**：PrintBCDNumber 對 nibble $F 放 $F6+$F = tile $05（空白），money_valid 後變 ₽3000；6a 金錢合法、顯示 ₽3000，與 a1 不同。垃圾文字與 a2 逐格一致 | results/e4_baseline.json、results/e4_ablation.json、results/e4_6b_baseline_owned.png、results/e4_6b_baseline_final.png、results/e4_6a_baseline_final.png、ref/a1.png、ref/a2.png |
| H8 party 暱稱陣列之後緊接圖鑑 owned、seen、wNumBagItems、道具欄；第 7 隻以後的暱稱和它們重疊 | 位址關係成立（wPartyMonNicksEnd = wPokedexOwned = $D2F6，第 7–11 隻暱稱 = $D2F6–$D32C）；第 10 隻的 struct（$D2F6–$D321）覆蓋 owned/seen/wNumBagItems/wBagItems[0..4]，第 11 隻的 struct（$D322–$D34D）覆蓋 wBagItems、wPlayerMoney、wRivalName（E3 逐欄表）。實測：(6a) 交換第 10、9 隻與 (6b) 交換第 10、8 隻都把 owned/seen/wNumBagItems 變成 0xFF（seen = owned = 152）；(6b) 交換第 2、11 隻不動圖鑑，但把 wBagItems+5 以後 36 bytes、wPlayerMoney（→ FF FF FF）、wRivalName 前 5 bytes 換成 0xFF。**E5：透過交換讓 Owned ≠ 152 成立**——從 before_door_6b，(1,9)、(3,6)、(3,7)、(7,14) 分別得到 Owned 0、72、96、104，名人堂顯示正常評語、沒有「error」，路線關鍵 byte 沒變；(7,14) 的 Owned+11..+16 來自勁敵名第 5–10 byte（真實新遊戲 GARY 實測 108）。另外 index 185 的 struct 經由 echo RAM 碰得到 wPlayerName（實測）。E6：6a 的狀況下 (1,9) 仍是 Owned 152（index 1 的 struct 是 5c 的 $FF），(3,6)、(3,7)、(7,14)、(2,6)、(2,7)、(4,6)、(12,19) 實測 64／88／104／64／88／64／76，名人堂正常；真實新遊戲（勁敵名 "? BLUE"）用 (3,6) 實測 64 | results/e2_key_vars.json `party_slot_overlaps`、results/e3_party_overlap.json、results/e2_swap_6a_diff.json、results/e3_6a_steps.json、results/e3_6b_steps.json、results/e5_predictions.json、results/e5_runs.json、results/e5_rival_sim.json、results/e5_rival_real.json、results/e6_sim.json、results/e6_real.json |
## 未解
- E1：模型預測 offset 16–25（YES/NO 已消失）斷電 → 主選單只有 NEW GAME（無 CONTINUE），與筆記 (5a)「太早 → destroyed」不同；尚未在其他模擬器或真機上驗證。
- E1：5c 窗寬（4 幀 ≈ 0.067 秒）無法以使用者經驗驗證（筆記為體感判斷）；外部來源記載成功窗 4 幀，與模型一致（非本專案證據，見 E1「外部參照」）。
- E1：Glitch City wiki 說兩個畫面提示之間約 20 幀，本模型是 30 幀（offset 16 → 46）。**部分解釋**（見 E1「pokered 與 pokeyellow 存檔流程原始碼比較」，原始碼估算）：R/B 比 Yellow 短約 17 幀（Y 的 DelayFrames 10 + 逐字印 "Saving..." 8 幀），R/B 估算約 13 幀；兩版都不是約 20 幀，所以「wiki 數字來自 Red/Blue」沒有得到支持，wiki 的 20 幀本身仍未解釋（wiki 的提示定義／文字速度不明）。R/B 數字未實測（沒有 R/B ROM）。
- E1：真機斷電（電壓下降）的寫入行為不在模型內（規格 §7）。
- E2：slot 22／150（id 0x81）、25／153（id 0x80）在道具列表按 A 之後離開列表、畫面出現亂碼（開始選單上方第 2 列）、之後 120 幀沒有輪詢按鍵，原因未查。（**推論**（E6 前置分析）：這兩個 id 是勁敵名 BLUE@GARY@J 的 'B'（wRivalName+0）和 'A'（wRivalName+6）；E6 把 +0 換成 TM 的 id 後沒有在索引 22 按 A，未再測。）
- E2：交換第 10、9 隻時，struct／OT／暱稱各自的複製步驟分別寫了哪些 byte。**部分解決（E5）**：步驟順序已由原始碼確定（SwitchPartyMon_InitVarOrSwapData，engine/menus/start_sub_menus.asm:735-856），依此重播的模型在 E5 的 8 次實測中，交換後的 Owned 值（bit 數）8/8 相同，WRAM 在 E3 排除清單以外 7/8 逐 byte 一致（wStatusFlags5 除外）；每一步的寫入沒有用 hook 逐步量。
- E2：state_5c 中 party 區以外的 23 個全 0xFF 變數（wStereoPanning、sprite ImageIndex、wNorth/South/West/EastConnectedMap 等）是否為正常值。
- E3：筆記 (6b)「GREATBALL 下方的 MASTERBALL×0」：**已解決**。這一列隨存檔位置改變：在樓梯口 (7,1) 存檔時上一列是 ?????，在門口上方 (3,6) 存檔時是 GREAT BALL ×0（results/e7_pos36.json）。完整的 (6b) 路線只從 (7,1) 跑過，沒有從 (3,6) 跑過。
- E3：數量 ≥ 100 時十位數畫成 0xF6 + ⌊qty/10⌋ (mod 256) 的 tile（實測），PrintNumber 這樣畫的原因未對照原始碼。
- E3：模擬器是 CGB 模式；DMG／SGB 真機上的變色未驗證（依原始碼推論：SGB 走同一個 SetPal_Overworld；DMG 上 RunPaletteCommand 因 wOnSGB = 0 直接 return，home/palettes.asm:47-50，不會變色）。
- E3：從 (7,1) 走到 (3,7) 的途中 $D16C（wPartyMon1HP+1 = wPartySpecies+9）0xFF → 0xFD，(6a)、6b-main、6b-alt 都一樣；哪個走路程式寫的未查（results/e3_6a_steps.json 第 8 步、e3_6b_main_steps.json／e3_6b_alt_steps.json 第 10 步 `game_diff`）。
- E4：垃圾文字開頭的 $3C、$FE 被 TextCommandProcessor 當成音效指令（TextCommand_SOUND 在 TextCommandSounds 表找不到時會一直往後找），實際播了什麼音效、找了多遠未查。
- E4：wDexRatingText 被複製 621 bytes（$CC5D–$CEC9，正常 5 bytes），蓋掉這段 WRAM union 的其他用途；淡出之後（工作人員名單、存檔）有沒有影響未觀察。
- E4：名人堂顯示 1 頁隊伍時 hTextID 從 1 變成 40（party_one_mon 的「40 error」），是哪個程式寫的未查。
- E4：使用者截圖的 MONEY（只有 ₽）和 6b-main 一致、和 6a 不一致；使用者那一局實際走的是哪條路線、金錢是怎麼變成不合法 BCD 的，無法從本專案的資料確認。
- E4：名人堂的錯誤畫面只在 PyBoy（CGB 模式）上看過；DMG／SGB 真機未驗證（文字和 tile 號碼由程式決定，推測相同；顏色可能不同）。
- E5：(6,13) 之後按住下，地圖沒換、玩家停在 (3,7)，畫面卻是一片怪的圖塊（results/e5_6b_6_13_after_door.png；wNumberOfWarps = 255、warp 表全 $FF），原因未查。
- E5：(9,185) 的 2 bytes 和模型不同（來源 $D139 wIgnoreInputCounter、$D14C），以及 b 的游標位置 $E09C（echo → 音效 RAM）是 $7F 不是 $ED；推論是選單打開後這些位址被改寫，未逐幀確認。
- E5：游標停在 index 21–52、226–254（wOverworldMap 內）或 index 98（wPokedexOwned+0x0E）時的影響只有計算，沒有實測；用到 echo RAM 的交換只實測了 (9,185) 一組。
- E5：echo RAM 的映射只在 PyBoy 上實測；CGB 真機上 $F000–$FDFF 對應的是目前選擇的 WRAM bank；Yellow 是否切換 WRAM bank 未查，真機未驗證。
- E5：(7,14)、(13,20) 會把 wOptions、wObtainedBadges 改成 $FF；名人堂之後（工作人員名單、存檔、下次讀檔）有沒有影響未觀察。
- E5：自訂勁敵名（命名畫面）時 wRivalName+8..+10 是 wStringBuffer 的殘留，內容和可達的 Owned 範圍未實測；JOHN 只有模擬，沒有跑真實流程。**部分解決（E6）**：真實命名 "? BLUE"（6 個字）後 wRivalName+7..+10 = `00 00 00 00`（results/e6_real.json `steps.after_new_game`）；殘留在其他輸入順序下的值未查。6a 單一交換的可達上限（模型）是 Owned 137（E6「前置分析的檢驗」）。

- E5：安全規則沒有檢查游標途中經過的位置；248 組（6b）含 index ≥ 21 的安全組合中，經過 wOverworldMap 的影響未實測。
- E5：含 index 155 的交換（struct 經 echo 蓋到選單變數 $CC26–$CC35）模型不可靠，未實測。
- E6：勁敵名路線只在 PyBoy 上實測（模擬 8 個名字、真實 1 個名字 "? BLUE"）；真機未驗證。名字 ≤ 4 個字或其他輸入順序時 wStringBuffer 殘留（wRivalName+5..+10）的內容未查。**部分解決（E7）**：真實命名 "? "（2 個字，輸入 `?`、空白、START）後 wRivalName = `E6 7F 50` + 8 個 $00（results/e7_real.json `steps.after_new_game`）；其他名字長度與輸入順序仍未查。
- E7：一次選單的順序（(3,6) → (8,9)）讓 Owned = 88（E6 順序是 64），只在 PyBoy 上實測（模擬 4 個名字、真實 "? "）；真機未驗證。
- E6：(12,19) 改到 wSouth/West/EastConnectedMap、wNumSigns、wSignCoords 等（不在 E5 的 CRITICAL 範圍），這次仍到名人堂；對出門以外（例如在 1F 調查告示）的影響未查。
- E6：wRivalName+0、+1 在路線中變成 `01 00`（道具交換的副作用；遊戲中顯示勁敵名時會怎樣未觀察），名人堂之後（勁敵登場的劇情、存檔）有沒有影響未觀察。
- E6：Owned 150–151 的「不可達」只是 6a、單一交換、模型計算的結果；多次交換的組合沒有計算。
## 延後目標的備註：讓 Owned ≠ 152（已由 E5、E6 實驗）
E6 補充：6a 的勁敵名路線用 (3,6) 讓 Owned = 64，模擬與真實新遊戲都正常顯示評語（見「E6：勁敵名傳送路線（模擬與實作）」）。
E7 補充：從 state_5c 在同一次 PM 選單中做 (3,6) → (8,9)（不做 E6 的 (9,8)），交換後 Owned = 88、Seen = 128，之後只做道具交換和丟 9，名人堂正常（Own80To89）；模擬與真實新遊戲（勁敵名 "? "）相同（見「E7：最少操作路線」）。
E5 之前寫的備註，保留原文；實驗結果見上方「E5：讓 Owned ≠ 152（隊伍交換、勁敵名）」。
只寫 E2–E4 資料支持的部分。
- 錯誤訊息只取決於 owned 的 bit 數：owned ≤ 151 就有正常評語（owned_151 → "fully complete!"，dex_normal → Own0To9），seen、隊伍、金錢都不影響。證據：results/e4_ablation.json
- owned 旗標 $D2F6–$D308 在這些路線上只被 party 交換改過：(6a) 交換第 10 ↔ 9 隻、(6b) 交換第 10 ↔ 8 隻，都是把一段全 0xFF 的 struct（5c 的 party 暱稱區）換進第 10 隻的 struct 範圍（$D2F6–$D321），owned 0 → 152。證據：results/e2_swap_6a_diff.json `struct_exchange_check`、results/e3_6a_steps.json、results/e3_6b_steps.json
- 道具操作碰不到 owned 旗標（**推論**）：依原始碼，道具欄的選取／丟棄／交換都只存取 wBagItems + (2i mod 256) = $D31D–$D41C（見 E2 的位址繞回段落與所引程式行），owned 旗標在 wBagItems 之前。實測：丟棄 N = 1 抽樣 32/32 符合模型（E2）；E3 的丟棄 N = 138（wLastMap 0x00 → 0x76）、N = 68（wLastMap 0xBA → 0x76；6b-alt 是 wWarpEntries+2 0xBA → 0x76）都只改了預測的 qty byte，剛好減 N（mod 256）；E3 的交換 swap_items(30, 35)、(30, 73) 都只有預測的 id/qty 4 bytes 互換。這些實測都沒有碰到 owned 旗標，但實測的格子全部 < 128，沒有實測 ≥ 128 的別名格子的交換，也沒有實測 qty 減到 0 而移除列表項目的情況。若模型成立，只靠丟棄或交換道具不能讓 Owned 變成 ≠ 152。證據：results/e2_toss_samples.json、results/e2_bag_slots.csv、results/e3_6a_steps.json 第 6 步、results/e3_6b_main_steps.json／results/e3_6b_alt_steps.json 第 7、8 步 `game_diff`、home/list_menu.asm:100-141、engine/items/inventory.asm:104-116、engine/menus/swap_items.asm:11-18、59-73
- 能蓋到 owned 旗標的 party 欄位（位址計算）：第 7 隻暱稱 $D2F6–$D300、第 8 隻暱稱 $D301–$D30B（前 8 bytes 是 owned）、第 10 隻 struct $D2F6–$D321。若交換時換進來的資料不是全 0xFF，owned 就不會是 152；**哪一種交換組合做得到，沒有實驗**（E2 也還分不出交換時 struct／OT／暱稱各自寫了哪些 byte）。→ E5 已實驗：(1,9)、(3,6)、(3,7)、(7,14) 等組合在 6b 讓 Owned < 152 且名人堂正常。證據：results/e3_party_overlap.json
