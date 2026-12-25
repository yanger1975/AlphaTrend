# 意圖聲明：AlphaTrend 獨立每日訊號與 GitHub Pages 系統

- **建立日期**：2026-12-26
- **專案路徑**：`D:\MyProj\AlphaTrend`（獨立新 GitHub Repo）
- **來源專案**：自 `D:\MyProj\ETF_DCA` 複製核心模組（保留原檔不動）

## 已確認意圖
- **目標產出（Outcome）**：在 `D:\MyProj\AlphaTrend` 建立完全獨立的 Python + GitHub Actions + GitHub Pages 專案，透過外置設定檔 `config/portfolio.json` 管理標的清單、訊號參考標的（`signal_symbol`）、權重比例、空手停泊標的（`BOXX`）與再平衡週期（`Q`），每日自動產出訊號至 Telegram 並更新 GitHub Pages 儀表板。
- **使用對象（User）**：使用者本人每日台灣時間 07:00 於 Telegram 接收美股收盤後日報，並於 GitHub Pages 查看完整儀表板。
- **動機（Why now）**：`QLD(ByQQQ) 60% + GLD 20% + IEF 20%`（空手停泊 `BOXX`，每季再平衡）已完成 10～20 年完整驗證，需落地為零手動維護、高可靠度的每日自動化訊號系統。
- **成功標準（Success）**：
  1. 透過 `cron-job.org` 呼叫 GitHub REST API `workflow_dispatch` 每日準時觸發（停用 GitHub 內建 `schedule`）。
  2. 以 `yfinance auto_adjust=True` 抓取還原權息 Adjusted Price 計算各標的 `AlphaTrend (14, 1.0, RSI, Original Cross, Long Only)` 狀態。
  3. **持倉中**提供策略開倉日、開倉價、未實現損益 %、以及出場參考點（當前 `AlphaTrend` 線價位與 `RSI(14)` 距 50 距離）；**空手時**顯示停泊 `BOXX`（附最新報價）、上次平倉日與進場參考點；若當日發生 `BUY/SELL` 翻轉或每季首個交易日再平衡，於推播頂部醒目標註。
  4. 自動產生並部署 `site/index.html` 至 GitHub Pages，且本機可一鍵 `--dry-run` 與通過全套 `pytest`。
- **核心限制（Constraint）**：
  - 從 `ETF_DCA` 複製檔案，絕不刪除 `ETF_DCA` 原檔。
  - 新專案完全獨立（無 SQLite / EzMoney 依賴）。
  - 嚴格維持 `AP=14, coeff=1.0, RSI, Original Cross, Long Only` 零參數耦合。
  - Windows CRLF、UTF-8 無 BOM、無行尾空白、全正體中文文檔。
  - 嚴禁未經明確允許執行 `git commit`。
- **不在範圍內（Out of scope）**：不串接券商下單 API、不做手動維護的 `positions.json`、不納入台股盤中掃描或 `SuperTrend AI`、不代為建立遠端 Repo 或設定 `cron-job.org` 帳號。
