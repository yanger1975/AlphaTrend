# AlphaTrend 獨立每日訊號與 GitHub Pages 系統

完全獨立、零手動維護的每日 **AlphaTrend** 多資產趨勢動能訊號系統。每日由外部 `cron-job.org` 透過 `workflow_dispatch` 觸發 GitHub Actions，抓取還原權息歷史價格、自動推算各標的持倉／空手狀態與進出參考點，同步推播 Telegram 日報並部署靜態儀表板至 GitHub Pages。

## 核心特色

- **零參數耦合基準**：嚴格鎖定 `AP=14, coeff=1.0, src="close", no_volume_data=True (RSI), signal_mode="Original Cross", trade_dir="Long Only"`。
- **完全外置配置**：所有標的、訊號參考源（例如 `QLD` 參考 `QQQ` 訊號）、權重比例（預設 `60/20/20`）、空手停泊標的（`BOXX`，避免美債 ETF 配息 30% 預扣稅）與再平衡週期（`Q`）皆於 `config/portfolio.json` 設定。
- **零手動維護持倉**：不需維護 `positions.json`，由策略自動推算開倉日、開倉價、未實現損益 %、出場／進場參考點與每季首個交易日再平衡提醒。
- **外部精準排程**：停用 GitHub 內建 `schedule`，改由 `cron-job.org` 呼叫 REST API 觸發（詳見 [docs/external_cron_trigger_guide.md](docs/external_cron_trigger_guide.md)）。

## 安裝步驟

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## 設定檔說明（`config/portfolio.json`）

| 欄位 | 說明 | 預設值 |
| :--- | :--- | :--- |
| `portfolio_name` | 組合顯示名稱 | `"AlphaTrend 多資產動能配置"` |
| `cash_symbol` | 空手停泊標的代碼（抓取失敗時降級顯示 `N/A`） | `"BOXX"` |
| `rebalance_freq` | 再平衡週期：`"Q"`（每季）、`"Y"`（每年）或 `null` | `"Q"` |
| `at_config` | AlphaTrend 參數物件（省略時自動套用鎖定預設基準） | `AP=14, coeff=1.0, RSI, Original Cross, Long Only` |
| `assets[].symbol` | 實際交易標的代碼 | `QLD`, `GLD`, `DIVB` |
| `assets[].signal_symbol` | 訊號參考標的（選填；`null` 或省略代表自算訊號） | `QQQ`（僅 `QLD`） |
| `assets[].weight` | 目標權重（必須 `> 0`；總和不為 `1` 時自動正規化） | `0.6`, `0.2`, `0.2` |
| `assets[].label` | 顯示名稱（省略時自動組裝為 `symbol` 或 `symbol(BySignal)`） | `QLD(ByQQQ)` 等 |

## CLI 參數與環境變數

主程式：`scripts/run_daily_signals.py`

| 參數 / 環境變數 | 說明 | 預設值 |
| :--- | :--- | :--- |
| `--config PATH` | 投資組合 JSON 設定檔路徑 | `config/portfolio.json` |
| `--output-dir DIR` | GitHub Pages 靜態檔案輸出目錄 | `site` |
| `--dry-run` | 僅於終端機預覽 Telegram 日報並產出站台，不發送 HTTP 推播 | `false` |
| `--pages-url URL` | 附於 Telegram 日報底部的儀表板網址（優先於 `PAGES_URL`） | 無 |
| `--lookback-days N` | `yfinance` 回溯日曆天數 | `1825` |
| `--cache-dir DIR` | 本機股價 CSV 增量快取目錄（僅下載缺少的新交易日；偵測到除權息調整會自動重抓） | `data` |
| `--no-cache` | 停用本機快取，每次皆完整重新下載 | `false` |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token（非 `--dry-run` 時必填） | 無 |
| `TELEGRAM_CHAT_ID` | Telegram 接收者 Chat ID（非 `--dry-run` 時必填） | 無 |
| `PAGES_URL` | GitHub Pages 儀表板網址環境變數 | 無 |

## 使用範例

### 1. 本機 Dry-Run 預覽與產生儀表板
```powershell
python scripts/run_daily_signals.py --dry-run
```

### 2. 執行全套單元測試與規範檢查
```powershell
python -m pytest tests/ -v
```

## 預期輸出與退出碼

- **靜態儀表板**：產出 `site/index.html`（無外部 CDN 依賴）與 `site/latest_signals.json`。
- **Telegram 日報**：HTML 格式，當日有 `BUY`/`SELL` 或跨季首個交易日會於頂部醒目標註；持倉中顯示開倉日／開倉價／損益／出場參考，空手時顯示停泊 `BOXX` 與進場參考。
- **退出碼**：
  - `0`：全部成功（或 `--dry-run` 成功）。
  - `1`：任一核心交易標的或訊號標的抓取失敗（不產出站台、不推播）。
  - `2`：站台已產出，但 Telegram 推播失敗（於 GitHub Actions 中仍會部署 Pages，同時以紅燈警示）。

## 限制與假設

- **資料來源**：依賴 Yahoo Finance（`yfinance(..., auto_adjust=True)`），若遇官方限流或盤中手動觸發可能出現暫時失敗或資料延遲。
- **暖機長度**：預設回溯 `1825` 個日曆日（約 5 年），若單一多頭持倉持續超過 5 年，開倉價將顯示為 `N/A`。
- **`BOXX` 歷史長度**：`BOXX` 上市於 2022 年底，作為空手即時報價參考不影響核心訊號計算；若暫時抓不到 `BOXX` 報價，日報會降級顯示 `BOXX N/A` 而不中斷推播。
