# AlphaTrend 獨立每日訊號與 GitHub Pages 系統實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `D:\MyProj\AlphaTrend` 建立完全獨立、零手動維護的每日 `AlphaTrend` 多資產訊號系統，由 `cron-job.org` 透過 `workflow_dispatch` 觸發 GitHub Actions，每日推播 Telegram 日報並自動部署互動式儀表板至 GitHub Pages。

**Architecture:** 將 `D:\MyProj\ETF_DCA\src\alphatrend\` 核心指標與組合引擎複製至獨立新專案，搭配輕量 `yfinance(auto_adjust=True)` 資料載入器與外置設定檔 `config/portfolio.json`（支援自訂標的、`signal_symbol` 參考訊號源、權重比例、停泊標的 `BOXX` 與再平衡週期），由每日掃描器計算持倉／空手狀態與進出參考點，分別輸出至 Telegram Bot API 與靜態單頁 HTML 儀表板 `site/index.html`。

**Tech Stack:** Python 3.12, `pandas`, `numpy`, `yfinance`, `requests`, `pytest`, GitHub Actions (`workflow_dispatch`, `actions/deploy-pages`), `cron-job.org`, Telegram Bot API.

**Spec:** `D:\MyProj\AlphaTrend\docs\intent\alphatrend-daily-signal-system.md`

## Global Constraints

- 所有新增與修改檔案必須為 **正體中文（繁體中文）**、**Windows CRLF (`\r\n`)**、**UTF-8 無 BOM**、**無行尾空白**。
- 從 `D:\MyProj\ETF_DCA` **複製**相關檔案至 `D:\MyProj\AlphaTrend`，**絕不刪除或修改 `ETF_DCA` 既有原檔**。
- 新專案必須完全獨立，不可依賴 `ETF_DCA` 的 `SQLiteStorage` 或 `EzMoneyScraper`。
- 所有歷史價格必須透過 `yfinance.download(..., auto_adjust=True)` 取得還原權息 Adjusted Price。
- 預設 `AlphaTrend` 參數嚴格鎖定 `AP=14, coeff=1.0, src="close", no_volume_data=True (RSI), signal_mode="Original Cross", trade_dir="Long Only"`；標的、比例、訊號源與停泊標的（`BOXX`）一律由 `config/portfolio.json` 控制。
- GitHub Actions 工作流**不得包含內建 `schedule` Cron**，僅透過 `workflow_dispatch` 由外部 `cron-job.org` 精準觸發。
- **嚴禁自動執行 `git commit`**；所有實作與測試完成後向使用者報告結果並等待明確指示。

## Review Focus

以下 5 類邊界情境與失效模式未在基本 happy-path 涵蓋，各對應 Task 必須以測試釘死：

1. **無效或總和不為 1 的 `portfolio.json` 權重與缺失欄位**：若使用者手改 `config/portfolio.json` 時權重總和為 `0.8` 或漏寫 `signal_symbol`，系統應自動正規化（或對 `<= 0` 拋出明確 `ValueError`），`signal_symbol` 缺失時預設為 `None`（自算訊號）。（釘死於 Task 1）
2. **外部訊號源（`QQQ`）與交易標的（`QLD`）資料長短不一或最新交易日落差 1 天**：`scanner.py` 必須以嚴格向後對齊（無 lookahead）處理，且在 `QLD` 與 `QQQ` 最後日期不同時不崩潰，正確標示訊號基準日。（釘死於 Task 2）
3. **`BOXX` 報價抓不到或單一標的剛經歷冷啟動（尚無歷史 BUY 紀錄）**：若 `BOXX` 暫時缺資料，空手狀態仍須安全產出日報（顯示 `BOXX N/A`）不中斷整體推播；無歷史 BUY 時開倉價回傳 `None`。（釘死於 Task 2）
4. **Telegram 推播缺少環境變數或 API 回傳 HTTP 錯誤 / 逾時**：`--dry-run` 時絕不發送 HTTP 請求；非 `--dry-run` 若缺少 `TELEGRAM_BOT_TOKEN` 或 API 失敗，必須明確記錄錯誤且不影響 GitHub Pages HTML 產出（或依設定回傳非零退出碼讓 Actions 警示）。（釘死於 Task 3）
5. **跨季第一個交易日（非每月 1 號，例如遇元旦／週末延至 1/2 或 4/3）的再平衡偵測**：不得硬寫 `day == 1`，必須比對最新兩根交易日的 `(year, quarter)` 是否切換，確保遇假日順延仍能精準觸發「每季再平衡提醒」。（釘死於 Task 2）

---

## File Structure Map

```text
D:\MyProj\AlphaTrend\
├── .github\workflows\
│   └── daily_alphatrend_signals.yml     # workflow_dispatch + Telegram + GitHub Pages 部署
├── config\
│   └── portfolio.json                   # 外置投資組合設定（QLD(ByQQQ) 60% / GLD 20% / IEF 20% / BOXX / Q）
├── docs\
│   ├── intent\alphatrend-daily-signal-system.md
│   ├── superpowers\plans\2026-12-26-alphatrend-daily-signal-system.md
│   ├── AlphaTrend_Backtest_Analysis.html # 自 ETF_DCA 複製之研究報告
│   └── external_cron_trigger_guide.md   # 專屬 cron-job.org 外部觸發設定指南
├── pine\
│   ├── AlphaTrend.pine                  # 自 ETF_DCA 複製之純指標
│   └── AlphaTrend_Strategy.pine         # 自 ETF_DCA 複製之策略腳本
├── scripts\
│   └── run_daily_signals.py             # 主執行入口（掃描 -> 產出 site/index.html -> Telegram 推播）
├── src\alphatrend\
│   ├── __init__.py
│   ├── config.py                        # 自 ETF_DCA 複製
│   ├── indicators.py                    # 自 ETF_DCA 複製
│   ├── engine.py                        # 自 ETF_DCA 複製
│   ├── metrics.py                       # 自 ETF_DCA 複製
│   ├── portfolio.py                     # 自 ETF_DCA 複製
│   ├── portfolio_loader.py              # 讀取與驗證 config/portfolio.json
│   ├── data_fetcher.py                  # 獨立輕量 yfinance(auto_adjust=True) 載入器
│   ├── scanner.py                       # 每日訊號狀態、開倉/出場/進場點與再平衡偵測
│   ├── notifier.py                      # Telegram 日報格式化與發送器
│   └── dashboard.py                     # GitHub Pages 靜態互動儀表板產生器 (site/index.html)
├── tests\
│   ├── test_engine.py                   # 自 ETF_DCA 複製
│   ├── test_indicators.py               # 自 ETF_DCA 複製
│   ├── test_portfolio.py                # 自 ETF_DCA 複製
│   ├── test_portfolio_loader.py         # Task 1 新增
│   ├── test_scanner.py                  # Task 2 新增
│   ├── test_notifier.py                 # Task 3 新增
│   └── test_dashboard.py                # Task 4 新增
├── .gitignore
├── pytest.ini
├── requirements.txt
├── README.md                            # 正體中文使用說明
└── TechStack.html                       # 正體中文技術架構文件
```

---

### Task 1: 獨立專案骨架、核心模組複製、`portfolio.json` 設定載入器與 `data_fetcher.py`

**Files:**
- Create: `D:\MyProj\AlphaTrend\.gitignore`
- Create: `D:\MyProj\AlphaTrend\pytest.ini`
- Create: `D:\MyProj\AlphaTrend\requirements.txt`
- Create: `D:\MyProj\AlphaTrend\config\portfolio.json`
- Copy from `ETF_DCA`: `src\alphatrend\{__init__,config,indicators,engine,metrics,portfolio}.py`, `pine\{AlphaTrend,AlphaTrend_Strategy}.pine`, `docs\AlphaTrend_Backtest_Analysis.html`, `tests\{test_engine,test_indicators,test_portfolio}.py`
- Create: `D:\MyProj\AlphaTrend\src\alphatrend\data_fetcher.py`
- Create: `D:\MyProj\AlphaTrend\src\alphatrend\portfolio_loader.py`
- Test: `D:\MyProj\AlphaTrend\tests\test_portfolio_loader.py`

**Interfaces:**
- Consumes: `src.alphatrend.config.AlphaTrendConfig`, `src.alphatrend.portfolio.AssetSpec`, `src.alphatrend.portfolio.PortfolioConfig`
- Produces:
  - `load_portfolio_settings(path: str | Path) -> PortfolioSettings`（含 `portfolio_name: str`, `cash_symbol: str`, `rebalance_freq: Optional[str]`, `at_config: AlphaTrendConfig`, `assets: List[AssetItem]`，其中 `AssetItem` 含 `symbol`, `signal_symbol`, `weight`, `label`）
  - `fetch_adjusted_ohlcv(symbol: str, lookback_days: int = 450, end_date: Optional[str] = None) -> pd.DataFrame`

- [ ] **Step 1: 建立專案基礎設定檔並從 `ETF_DCA` 複製核心程式碼與測試**
  - 建立 `.gitignore`（排除 `__pycache__/`, `.pytest_cache/`, `site/`, `temp/`, `.env`）、`pytest.ini`、`requirements.txt`（`pandas`, `numpy`, `yfinance`, `requests`, `pytest`）。
  - 複製 `src\alphatrend\*.py`、`pine\*.pine`、`docs\AlphaTrend_Backtest_Analysis.html`、`tests\test_{engine,indicators,portfolio}.py`。
  - 建立 `config\portfolio.json`（預設 `QLD(ByQQQ) 0.60`, `GLD 0.20`, `IEF 0.20`, `cash_symbol: "BOXX"`, `rebalance_freq: "Q"`）。

- [ ] **Step 2: 撰寫 `tests/test_portfolio_loader.py` 失敗測試（涵蓋 Review Focus #1）**

```python
def test_load_default_portfolio_json():
    settings = load_portfolio_settings("config/portfolio.json")
    assert settings.cash_symbol == "BOXX"
    assert settings.rebalance_freq == "Q"
    assert [a.symbol for a in settings.assets] == ["QLD", "GLD", "IEF"]
    assert settings.assets[0].signal_symbol == "QQQ"
    assert settings.assets[1].signal_symbol is None
    assert sum(a.weight for a in settings.assets) == pytest.approx(1.0)

def test_load_normalizes_unnormalized_weights_and_optional_signal_symbol(tmp_path):
    # 權重總和為 0.8 且省略 signal_symbol 時應自動正規化為 1.0 且 signal_symbol=None
    ...

def test_load_rejects_empty_assets_or_non_positive_weights(tmp_path):
    with pytest.raises(ValueError):
        ...
```

- [ ] **Step 3: 執行測試確認失敗**
  - Run: `python -m pytest tests/test_portfolio_loader.py -v`（於 `D:\MyProj\AlphaTrend`）
  - Expected: FAIL (`ModuleNotFoundError: No module named 'src.alphatrend.portfolio_loader'`)

- [ ] **Step 4: 實作 `src/alphatrend/portfolio_loader.py` 與 `src/alphatrend/data_fetcher.py`**
  - `portfolio_loader.py`：定義 `AssetItem` 與 `PortfolioSettings` dataclass，實作 `load_portfolio_settings(path)` 進行 JSON 解析、欄位驗證、權重正規化（總和 `<= 0` 拋 `ValueError`）。
  - `data_fetcher.py`：實作 `fetch_adjusted_ohlcv(symbol, lookback_days=450, end_date=None)`，呼叫 `yf.download(..., auto_adjust=True, progress=False)`，扁平化 MultiIndex 欄位，清洗 NaN 與重複日期並以升冪 DatetimeIndex 回傳。

- [ ] **Step 5: 執行全套既有與新增測試**
  - Run: `python -m pytest tests/ -v`（於 `D:\MyProj\AlphaTrend`）
  - Expected: ALL PASSED（既有 engine/indicators/portfolio 測試 + `test_portfolio_loader.py` 全數綠燈）。

---

### Task 2: 每日訊號掃描器（`src/alphatrend/scanner.py`）

**Files:**
- Create: `D:\MyProj\AlphaTrend\src\alphatrend\scanner.py`
- Test: `D:\MyProj\AlphaTrend\tests\test_scanner.py`

**Interfaces:**
- Consumes: `load_portfolio_settings` (`PortfolioSettings`), `compute_alphatrend` (`src.alphatrend.indicators`)
- Produces:
  - `AssetSignalStatus` dataclass（`symbol`, `signal_symbol`, `label`, `weight`, `is_holding`, `parked_symbol`, `action_today`: `"BUY" | "SELL" | "HOLD" | "WAIT"`, `as_of_date`, `signal_date`, `latest_close`, `parked_close`, `entry_date`, `entry_price`, `unrealized_pnl_pct`, `last_exit_date`, `signal_close`, `alpha_trend`, `alpha_trend_2`, `rsi_14`, `rsi_distance_to_50`, `reference_note`）
  - `DailyScanReport` dataclass（`generated_at`, `portfolio_name`, `as_of_date`, `cash_symbol`, `cash_close`, `rebalance_freq`, `is_rebalance_day`, `has_action_today`, `statuses: List[AssetSignalStatus]`, `recent_events: List[Dict]`）
  - `scan_portfolio_signals(settings: PortfolioSettings, price_map: Dict[str, pd.DataFrame]) -> DailyScanReport`

- [ ] **Step 1: 撰寫 `tests/test_scanner.py` 失敗測試（涵蓋 Review Focus #2, #3, #5）**

```python
def test_scanner_holding_status_reports_entry_price_pnl_and_exit_reference():
    # 當最新 AlphaTrend 處於多頭（state_dir == 1），驗證 is_holding=True、
    # entry_date / entry_price（次日開盤價）、unrealized_pnl_pct、alpha_trend 與 rsi_distance_to_50
    ...

def test_scanner_cash_status_reports_boxx_parking_and_reentry_reference():
    # 當最新 AlphaTrend 處於空頭（state_dir == -1），驗證 is_holding=False、
    # parked_symbol == "BOXX"、parked_close > 0、last_exit_date 與進場參考位
    ...

def test_scanner_handles_external_signal_date_mismatch_and_missing_cash_data():
    # Review Focus #2 & #3: signal_df 與 trade_df 最後交易日差 1 天、且 BOXX 資料缺失時不崩潰
    ...

def test_scanner_detects_quarterly_rebalance_on_holiday_shifted_first_trading_day():
    # Review Focus #5: 最後兩根交易日為 2026-03-31 與 2026-04-02（跳過假日）仍精準回傳 is_rebalance_day=True
    ...
```

- [ ] **Step 2: 執行測試確認失敗**
  - Run: `python -m pytest tests/test_scanner.py -v`
  - Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: 實作 `scan_portfolio_signals(settings: PortfolioSettings, price_map: Dict[str, pd.DataFrame]) -> DailyScanReport` 於 `src/alphatrend/scanner.py`**
  - 對每個 `AssetItem`：
    - 使用 `signal_symbol`（若未設定則用 `symbol`）計算 `compute_alphatrend(sig_df, settings.at_config)`。
    - 嚴格以最後已收盤 K 線的 `state_dir == 1` 判定 `is_holding`；以最後一根的 `orig_buy_trigger` / `orig_sell_trigger` 判定 `action_today`（`"BUY"` / `"SELL"` / `"HOLD"` / `"WAIT"`）。
    - **開倉價計算**：找到最後一次有效 `orig_buy_trigger` 對應日期在交易標的 `trade_df` 中的**下一根開盤價**（若當天剛觸發 `BUY`，則標註 `entry_date = as_of_date`、`entry_price = latest_close` 並註記「次日開盤進場」）。
    - **出場點／進場點參考資訊**：提供訊號標的當前 `alpha_trend`（支撐／壓力線價位）、`alpha_trend_2`、`rsi_14` 以及 `rsi_distance_to_50 = rsi_14 - 50.0`（正值代表多頭動能緩衝、負值代表翻多尚需補齊之動能）。
    - 蒐集最近 12 筆跨資產歷史 `BUY` / `SELL` 事件供儀表板顯示。
    - 比對主日曆最後兩根交易日是否跨季（`Q`）或跨年（`Y`）設定 `is_rebalance_day`。

- [ ] **Step 4: 執行測試確認通過**
  - Run: `python -m pytest tests/test_scanner.py -v`
  - Expected: PASS

---

### Task 3: Telegram 日報格式化與推播模組（`src/alphatrend/notifier.py`）

**Files:**
- Create: `D:\MyProj\AlphaTrend\src\alphatrend\notifier.py`
- Test: `D:\MyProj\AlphaTrend\tests\test_notifier.py`

**Interfaces:**
- Consumes: `DailyScanReport`, `AssetSignalStatus` (`src.alphatrend.scanner`)
- Produces:
  - `format_telegram_message(report: DailyScanReport, pages_url: Optional[str] = None) -> str`
  - `send_telegram_message(text: str, bot_token: Optional[str], chat_id: Optional[str], dry_run: bool = False, timeout: int = 15) -> bool`

- [ ] **Step 1: 撰寫 `tests/test_notifier.py` 失敗測試（涵蓋 Review Focus #4）**

```python
def test_format_telegram_message_shows_holding_and_boxx_sections_with_alert_header():
    # 驗證持倉標的顯示「開倉日 / 開倉價 / 損益 / 出場參考」，
    # 空手標的顯示「停泊 BOXX / 進場參考」，有 BUY/SELL 或再平衡時頂部顯示醒目警訊與 Pages 連結
    ...

def test_send_telegram_message_dry_run_skips_http(monkeypatch):
    # Review Focus #4: dry_run=True 時絕不呼叫 requests.post，回傳 True
    ...

def test_send_telegram_message_handles_missing_credentials_and_http_error(monkeypatch):
    # Review Focus #4: 缺 token 或 API 回傳 401/timeout 時不拋未攔截例外，回傳 False
    ...
```

- [ ] **Step 2: 執行測試確認失敗**
  - Run: `python -m pytest tests/test_notifier.py -v`
  - Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: 實作 `src/alphatrend/notifier.py`**
  - 使用 Telegram HTML parse mode（避免 Markdown 特殊字元跳脫錯誤）。
  - 標題列：
    - 有 `BUY`/`SELL` 翻轉：`🚨 <b>AlphaTrend 今日訊號切換</b>`
    - 有每季再平衡：`⚖️ <b>每季再平衡提醒（本季首交易日）</b>`
    - 平日無異動：`📊 <b>AlphaTrend 每日訊號日報</b>`
  - 逐檔列出權重、`symbol (By signal_symbol)`、狀態（🟢 持倉中 vs 🅿️ 停泊 `BOXX`）、開倉價與未實現損益 %、出場／進場參考點（`AT` 價位 + `RSI(14)`）。
  - 底部附上 `pages_url`（若有設定）。

- [ ] **Step 4: 執行測試確認通過**
  - Run: `python -m pytest tests/test_notifier.py -v`
  - Expected: PASS

---

### Task 4: GitHub Pages 儀表板產生器（`src/alphatrend/dashboard.py`）與主入口（`scripts/run_daily_signals.py`）

**Files:**
- Create: `D:\MyProj\AlphaTrend\src\alphatrend\dashboard.py`
- Create: `D:\MyProj\AlphaTrend\scripts\run_daily_signals.py`
- Test: `D:\MyProj\AlphaTrend\tests\test_dashboard.py`

**Interfaces:**
- Consumes: `DailyScanReport`, `load_portfolio_settings`, `fetch_adjusted_ohlcv`, `format_telegram_message`, `send_telegram_message`
- Produces:
  - `render_dashboard_html(report: DailyScanReport) -> str`
  - `write_dashboard_site(report: DailyScanReport, output_dir: str | Path) -> Path`（輸出 `site/index.html` 與 `site/latest_signals.json`）
  - CLI `scripts/run_daily_signals.py --config config/portfolio.json --output-dir site [--dry-run] [--pages-url URL]`

- [ ] **Step 1: 撰寫 `tests/test_dashboard.py` 失敗測試**

```python
def test_render_dashboard_html_contains_all_assets_boxx_and_valid_structure(tmp_path):
    out_path = write_dashboard_site(sample_report, tmp_path)
    html = out_path.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html
    assert "QLD" in html and "QQQ" in html and "BOXX" in html
    assert (tmp_path / "latest_signals.json").exists()
```

- [ ] **Step 2: 執行測試確認失敗**
  - Run: `python -m pytest tests/test_dashboard.py -v`
  - Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: 實作 `src/alphatrend/dashboard.py` 與 `scripts/run_daily_signals.py`**
  - `dashboard.py`：產出響應式、語意配色之單頁 HTML（無外部 CDN 依賴，離線／GitHub Pages 皆秒開），含頂部狀態 KPI 卡、今日動作／再平衡橫幅、各標的持倉與進出參考卡片、近期訊號切換紀錄表，並輸出 `latest_signals.json` 方便除錯或第三方串接。
  - `scripts/run_daily_signals.py`：串接 `load_portfolio_settings` → `fetch_adjusted_ohlcv`（自動抓取全部 `symbol`、`signal_symbol`、`cash_symbol`）→ `scan_portfolio_signals` → `write_dashboard_site` → `format_telegram_message` → `send_telegram_message`（支援 `--dry-run` 於終端機預覽訊息不發送）。

- [ ] **Step 4: 執行測試與本機真實資料 `--dry-run` 端對端驗證**
  - Run: `python -m pytest tests/ -v`
  - Run: `python scripts/run_daily_signals.py --dry-run`
  - Expected: 全部測試通過，終端機印出完整 Telegram 日報預覽，且 `D:\MyProj\AlphaTrend\site\index.html` 成功產生。

---

### Task 5: GitHub Actions 工作流、外部排程指南與專案文檔

**Files:**
- Create: `D:\MyProj\AlphaTrend\.github\workflows\daily_alphatrend_signals.yml`
- Create: `D:\MyProj\AlphaTrend\docs\external_cron_trigger_guide.md`
- Create: `D:\MyProj\AlphaTrend\README.md`
- Create: `D:\MyProj\AlphaTrend\TechStack.html`

**Interfaces:**
- Consumes: `scripts/run_daily_signals.py`, `config/portfolio.json`, `site/index.html`
- Produces: 可直接推送至新 GitHub Repo 並由 `cron-job.org` 觸發的完整 CI/CD 工作流與操作文件。

- [ ] **Step 1: 建立 `.github/workflows/daily_alphatrend_signals.yml`**
  - 僅使用 `on: workflow_dispatch:`（含可選 `dry_run` boolean input），**絕不加入 `schedule:`**。
  - Permissions：`contents: read`, `pages: write`, `id-token: write`。
  - Steps：checkout → setup Python 3.12 → `pip install -r requirements.txt` → 執行 `python scripts/run_daily_signals.py`（讀取 Secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, optional `PAGES_URL`）→ `actions/configure-pages@v5` → `actions/upload-pages-artifact@v3`（`path: site`）→ `actions/deploy-pages@v4`。

- [ ] **Step 2: 撰寫 `docs/external_cron_trigger_guide.md`**
  - 參照 `D:\MyProj\SuperTrend\docs\external_cron_trigger_guide.md` 結構，針對新 Repo（`yanger1975/AlphaTrend`）與 `daily_alphatrend_signals.yml` 撰寫逐步設定說明：
    1. GitHub Secrets（`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `PAGES_URL`）與 GitHub Pages（Source = GitHub Actions）啟用步驟。
    2. GitHub Fine-grained PAT 申請（`Actions: Read and write`）。
    3. `cron-job.org` 台灣時間每日 `07:00`（`Asia/Taipei`）`POST` 觸發設定與 Headers/Body。
    4. PowerShell 與 Bash 本機一鍵測試指令。

- [ ] **Step 3: 撰寫正體中文 `README.md` 與 `TechStack.html`**
  - `README.md`：專案目的、安裝步驟、完整參數說明、`config/portfolio.json` 自訂方式（含 `signal_symbol` 與 `BOXX` 說明）、本機 `--dry-run` 範例、預期輸出與限制說明。
  - `TechStack.html`：高階架構圖、模組職責、資料流、外部依賴、設計決策（零參數耦合、BOXX 免配息稅、外部精準排程）與擴充點。

- [ ] **Step 4: 全檔案格式規範檢查與全套件驗證**
  - 檢查 `D:\MyProj\AlphaTrend` 所有文字檔皆為 **Windows CRLF、UTF-8 無 BOM、無行尾空白**。
  - 執行 `python -m pytest tests/ -v` 與 `python scripts/run_daily_signals.py --dry-run` 確認 100% 通過。
  - **不執行 `git commit`**，整理完成報告與遠端建倉上線步驟回報給使用者。
