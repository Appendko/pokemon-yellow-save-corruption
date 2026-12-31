# Pokémon Yellow：存檔斷電直達名人堂

用 PyBoy 模擬器重現並追蹤 Pokémon Yellow（美版）的存檔中斷（SRAM glitch）：存檔時切斷電源、交換幾隻「不存在的」寶可夢和道具，走出家門就進入名人堂。這裡說明每一步改了哪些記憶體、為什麼有效，以及名人堂亂碼的成因和避開的方法。

**English summary.** This project reproduces the save corruption (SRAM) glitch of Pokémon Yellow (U) in the PyBoy emulator and traces it byte by byte: cut the power while saving, swap a few party slots and items that do not exist, and walk out of the front door into the Hall of Fame. It explains
- why the power cut works, and its 4-frame window (frames 31–34 after pressing YES, in PyBoy);
- why the Hall of Fame can end in garbage text and "1 error." (152 owned Pokémon runs past the end of the Pokédex rating table);
- a route with few inputs that avoids the garbage text: it uses the rival's name, tosses only 9 items and ends with a normal rating.

Tested only in PyBoy, **not on real hardware**. The notes are in Traditional Chinese.

![名人堂評語正常 / Hall of Fame with a normal rating](results/e7_pos36_rating.png)

## 從哪裡開始看

| 檔案 | 內容 |
|---|---|
| [notes/STEPS.md](notes/STEPS.md) | 可以照著操作的步驟（勁敵名路線，只丟 9 個） |
| [notes/EXPLAINER.md](notes/EXPLAINER.md) | 每一步在記憶體裡做了什麼，不需要會寫程式 |
| [notes/FINDINGS.md](notes/FINDINGS.md) | 完整的實驗結論、證據和未解問題 |
| [notes/ORIGINAL_NOTES.md](notes/ORIGINAL_NOTES.md) | 研究開始前的原始路線筆記 |

## 限制
- 只在 PyBoy 模擬器上實測，沒有在實機上驗證。
- 步驟會刪除並破壞遊戲存檔。不要用你想保留的存檔嘗試。
- 名人堂之後的影響沒有觀察。

## 重現實驗
這個 repo 不含 ROM、模擬器狀態檔（`states/*.state`）、存檔記憶體傾印（`results/` 裡的 `.bin`）和符號表。FINDINGS.md 提到「已提交的」檢查點和 `.bin` 證據時，指的是我自己保留的檔案；它們可以用下面的實驗腳本重新產生。`ref/` 的截圖也沒有收錄。

1. **ROM**：自行準備，放在 `rom/PMY.gbc`。SHA1 必須是 `cc7d03262ebfaf2f06772c1a480c7d9d5f4a38e1`。
2. **符號表**：依 [pret/pokeyellow](https://github.com/pret/pokeyellow) 的說明建置，把產生的 `pokeyellow.sym` 放進 `sym/`。使用的 commit 和 rgbds 版本在 `sym/SOURCE.txt`。
3. **Python 環境**（Windows）：
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.lock
   .venv\Scripts\python -m pytest -q
   ```
   沒有 ROM 或符號表時，需要它們的測試會自動略過。
4. **實驗**：第一次要依序執行，因為後面的實驗會讀取前面寫出的 `states/` 檢查點。每個腳本開頭有說明。
   ```
   .venv\Scripts\python experiments\e0_env.py
   .venv\Scripts\python experiments\e1_cut_sweep.py
   .venv\Scripts\python experiments\e1_rb_compare.py
   .venv\Scripts\python experiments\e2_memmap.py
   .venv\Scripts\python experiments\e3_routes.py overlap
   .venv\Scripts\python experiments\e3_routes.py 6a
   .venv\Scripts\python experiments\e3_routes.py 6b
   .venv\Scripts\python experiments\e3_routes.py 6b_main
   .venv\Scripts\python experiments\e3_routes.py 6b_alt
   .venv\Scripts\python experiments\e4_hof.py
   .venv\Scripts\python experiments\e5_owned.py all
   .venv\Scripts\python experiments\e6_rival_toss.py all
   .venv\Scripts\python experiments\e7_minimal.py all
   ```
   **注意：每個實驗都會覆寫 `results/` 中對應的證據檔。** `results/e7_pos36*` 來自沒有收錄的暫存腳本，不能用上面的指令重現。

## 來源與致謝
- 路線來源：最初是看某部影片學到的，現在已找不到出處。知道原影片的話，請開 issue 告訴我。
- 目前找到的較早紀錄：
  - 2008：[gia 的 TAS](https://tasvideos.org/1958S)，用存檔中斷進入名人堂，也已經用自訂勁敵名控制道具欄。作者把存檔中斷的發現歸功於 Chamale。
  - 2010：[p4wn3r 的 TAS](https://tasvideos.org/2771S)，不出家門就進入名人堂。
  - 2012：[Glitch City Laboratories 論壇討論串](https://archives.glitchcity.info/forums/board-107/thread-6472/page-0.html)，和原始筆記 (6b) 幾乎相同的文字步驟。
- [pret/pokeyellow](https://github.com/pret/pokeyellow)、[pret/pokered](https://github.com/pret/pokered)：反組譯原始碼。筆記中的程式行號都指向這兩個專案。
- [Glitch City Wiki：SRAM glitch](https://glitchcity.wiki/wiki/SRAM_glitch)：斷電時機的外部參照。
- [PyBoy](https://github.com/Baekalfen/PyBoy)：實驗使用的 Game Boy 模擬器。

## 聯絡
有問題、發現錯誤，或想知道更多細節，歡迎開 issue。 / Questions and corrections are welcome as issues.

## 授權
- 程式碼：[MIT-0](LICENSE)，可自由使用，不需註明出處。
- 筆記文字與實驗資料（`notes/`、`results/` 的 JSON 和 CSV、本 README）：[CC0 1.0](LICENSE-CC0.txt)，可自由使用、轉載、翻譯，不需註明出處。
- 遊戲截圖、遊戲內文字，以及引用自 pret 專案的內容，權利屬於原權利人，不在上述授權範圍內。

**License:** code is MIT-0; notes and experiment data are CC0 1.0. No credit needed. Game screenshots, in-game text and material quoted from the pret projects belong to their owners and are not covered.

Pokémon 是 Nintendo／Creatures Inc.／GAME FREAK inc. 的商標。本專案與它們無關，也不提供任何遊戲檔案。
