# 原始筆記

這是本專案的起點：研究開始之前就有的路線筆記，照原文保留。

**路線來源**：最初是看某部影片學到的，現在已找不到出處；筆記文字是我自己整理的。如果你知道原影片，請開 issue 告訴我，我會補上連結。

**Route origin**: I first learned this route from a video that I can no longer find. The notes are my own write-up. If you know the original video, please open an issue and I'll add the credit.

```
[筆記] Pokemon Yellow (U) Save Corruption %
(0) ↑+B+Select 刪存檔
(1) 開場切Option, FAST, 剩下不重要
(2) 名字隨便選預設的
(3) 可以移動之後下樓，不要出門，準備存檔
(4) 「存檔」按下去，YES/NO 消掉之後，下一格(SAVING...)出來之前，"切斷電源"
(5) 開機，這時候有三種可能：
(5a) 前一步太早按：The save file is destroyed!
(5b) 前一步太晚按：可以進入遊戲，但是無法進入PM選單
(5c) 可以進入遊戲，也可以進入PM選單，但是裡面一片空白 (我們要這個)
(6) 接著有兩種套路，二選一 (這邊開始失敗也沒關係，反正如果(5c)有成功，之後操作失敗就再讀一次)
(6a) 把第10隻PM跟第9隻PM換位置，離開PM選單。進入道具選單，往下找到「第二次MASTERBALL」，丟棄"┐8"個 (應該會是138個)
(6b) 把第2隻PM跟第11隻PM換位置，第10隻PM跟第8隻PM換位置，離開PM選單。進入道具選單，往下捲，如果捲不動就按A就能繼續往下。找到"某個東西"?6'個"(是個奇怪的符號)，往下跟"GREATBALL下方的MASTERBALL*0"交換位置，然後丟棄68個"某個東西"
(7) 上面兩者任一，如果有成功的話，地圖顏色會變，然後往門外走。破關。
```

和 (6b) 幾乎相同的步驟，較早見於 2012 年的 [Glitch City Laboratories 論壇討論串](https://archives.glitchcity.info/forums/board-107/thread-6472/page-0.html)。更早的紀錄列在 [README](../README.md) 的「來源與致謝」。

後來的實測和這份筆記有幾處不同，見 [FINDINGS.md](FINDINGS.md)。可以避開名人堂亂碼的步驟在 [STEPS.md](STEPS.md)。
