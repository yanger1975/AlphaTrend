# AlphaTrend 獨立每日訊號與 GitHub Pages 系統實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `D:\MyProj\AlphaTrend` 建立完全獨立、零手動維護的每日 `AlphaTrend` 多資產訊號系統，由 `cron-job.org` 透過 `workflow_dispatch` 觸發 GitHub Actions，每日推播 Telegram 日報並自動部署互動式儀表板至 GitHub Pages。

**Architecture:** 將 `D:\MyProj\ETF_DCA\src\alphatrend\` 核心指標與組合引擎複製至獨立新專案，搭配輕量 `yfinance(auto_adjust=True)` 資料載入器與外置設定檔 `config/portfolio.json`（支援自訂標的、`signal_symbol` 參考訊號源、權重比例、停泊標的 `BOXX` 與再平衡週期），由每日掃描器計算持倉／空手狀態與進出參考點，分別輸出至 Telegram Bot API 與靜態單頁 HTML 儀表板 `site/index.html`。

**Tech Stack:** Python 3.12, `pandas`, `numpy`, `yfinance`, `requests`, `pyyaml`（僅測試用）, `pytest`, GitHub Actions (`workflow_dispatch`, `actions/deploy-pages`), `cron-job.org`, Telegram Bot API.

**Spec:** `D:\MyProj\AlphaTrend\docs\intent\alphatrend-daily-signal-system.md`

## Global Constraints

- 所有新增與修改檔案必須為 **正體中文（繁體中文）**、**Windows CRLF (`\r\n`)**、**UTF-8 無 BOM**、**無行尾空白**（由 Task 5 的 `tests/test_repo_rules.py` 自動檢查；專案層級僅產出單一正體中文版本，不產生 `*_zh.*`，覆寫全域雙語規則）。
- 從 `D:\MyProj\ETF_DCA` **複製**相關檔案至 `D:\MyProj\AlphaTrend`，**絕不刪除或修改 `ETF_DCA` 既有原檔**。
- 新專案必須完全獨立，不可依賴 `ETF_DCA` 的 `SQLiteStorage` 或 `EzMoneyScraper`。
- 所有歷史價格必須透過 `yfinance.download(..., auto_adjust=True)` 取得還原權息 Adjusted Price。
- 預設 `AlphaTrend` 參數嚴格鎖定 `AP=14, coeff=1.0, src="close", no_volume_data=True (RSI), signal_mode="Original Cross", trade_dir="Long Only"`；標的、比例、訊號源與停泊標的（`BOXX`）一律由 `config/portfolio.json` 控制。
- GitHub Actions 工作流**不得包含內建 `schedule` Cron**，僅透過 `workflow_dispatch` 由外部 `cron-job.org` 精準觸發。
- **嚴禁自動執行 `git commit`**；所有實作與測試完成後向使用者報告結果並等待明確指示（本計畫因此刻意不含 commit 步驟）。
- 匯入慣例沿用來源碼的 `from src.alphatrend.xxx import ...`；`pytest.ini` 設 `pythonpath = .`，腳本與 workflow 以 `PYTHONPATH=.` 執行（見 Task 1、Task 4、Task 5）。
- 指標輸出欄位以 `compute_alphatrend` 實際為準：`alpha_trend`、`alpha_trend_2`、`osc`（本專案 `no_volume_data=True` 時即 RSI(14)）、`orig_buy_trigger`、`orig_sell_trigger`、`state_dir`；OHLCV 欄位為 `Open/High/Low/Close/Volume`。

## Review Focus

以下失效模式未在 happy-path 涵蓋，各以測試釘死於所屬 Task：

1. **`portfolio.json` 權重與欄位異常**：權重總和 `> 0` 但 `≠ 1`（如 `0.8`）→ 自動正規化；任一權重 `<= 0` 或 `assets` 為空 → `ValueError`；`signal_symbol` 缺漏 → `None`。（Task 1）
2. **資料抓取失敗**：yfinance 回傳空 DataFrame／限流。`fetch_adjusted_ohlcv` 對空資料拋 `ValueError`；腳本對 `symbol`／`signal_symbol` 失敗時整體以非零退出碼結束（不推播錯誤訊號），`cash_symbol` 失敗則降級為 `BOXX N/A`。（Task 1、Task 4）
3. **訊號源與交易標的日期不齊**（`QQQ` 與 `QLD` 最後交易日差 1 天）：以訊號標的的日期為準，交易標的以 `reindex(method="ffill")` 對齊（不使用未來資料），並標示 `signal_date`。（Task 2）
4. **`BOXX` 缺資料或冷啟動無歷史 BUY**：`parked_close=None` 日報顯示 `BOXX N/A`；無歷史 BUY 時 `entry_price=None`。（Task 2、Task 3）
5. **跨季第一個交易日（遇假日順延，如 3/31 → 4/2）**：不得寫死 `day == 1`，比對最後兩根交易日 `(year, quarter)` 是否改變。（Task 2）
6. **資料過舊**（盤中或休市日手動觸發，`as_of_date` 距今 > 5 個日曆日）：日報與儀表板標註「資料可能過舊」，不崩潰。（Task 2、Task 3）
7. **Telegram 異常**：`--dry-run` 絕不發 HTTP；缺 `TELEGRAM_BOT_TOKEN`／HTTP 錯誤／逾時回傳 `False` 不拋例外；訊息含 `<`、`&` 須 `html.escape`；超過 4096 字元須截斷；推播失敗**不影響 `site/index.html` 產出**，但腳本以退出碼 `2` 結束使 Actions 亮紅燈（Pages 仍部署）。（Task 3、Task 4）
8. **持倉超過回測暖機長度**：`lookback_days` 預設 `1825`（約 5 年），避免 `last_dir` 路徑依賴造成狀態與開倉價漂移。（Task 1、Task 2）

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
├── src\
│   ├── __init__.py                      # 空檔（使 src 為套件）
│   └── alphatrend\
│       ├── __init__.py / config.py / indicators.py / engine.py / metrics.py / portfolio.py  # 自 ETF_DCA 複製
│       ├── portfolio_loader.py          # 讀取與驗證 config/portfolio.json
│       ├── data_fetcher.py              # 獨立輕量 yfinance(auto_adjust=True) 載入器
│       ├── scanner.py                   # 每日訊號狀態、開倉/出場/進場點與再平衡偵測
│       ├── notifier.py                  # Telegram 日報格式化與發送器
│       └── dashboard.py                 # GitHub Pages 靜態儀表板產生器
├── tests\
│   ├── test_engine.py / test_indicators.py / test_portfolio.py   # 自 ETF_DCA 複製
│   ├── test_portfolio_loader.py         # Task 1
│   ├── test_data_fetcher.py             # Task 1
│   ├── test_scanner.py                  # Task 2
│   ├── test_notifier.py                 # Task 3
│   ├── test_dashboard.py                # Task 4
│   ├── test_run_daily_signals.py        # Task 4
│   └── test_repo_rules.py               # Task 5
├── .gitattributes                       # * text eol=crlf
├── .gitignore
├── pytest.ini
├── requirements.txt
├── README.md                            # 正體中文使用說明
└── TechStack.html                       # 正體中文技術架構文件
```

---

### Task 1: 專案骨架、核心模組複製、`portfolio.json` 載入器與 `data_fetcher.py`

**Files:**
- Create: `.gitignore`（排除 `__pycache__/`, `.pytest_cache/`, `site/`, `temp/`, `.env`）、`.gitattributes`（`* text eol=crlf`）、`pytest.ini`（`testpaths = tests`、`pythonpath = .`）、`requirements.txt`（`pandas`, `numpy`, `yfinance`, `requests`, `pytest`, `pyyaml`）、`src/__init__.py`（空檔）
- Create: `config/portfolio.json`
- Copy from `ETF_DCA`: `src\alphatrend\{__init__,config,indicators,engine,metrics,portfolio}.py`、`pine\{AlphaTrend,AlphaTrend_Strategy}.pine`、`docs\AlphaTrend\AlphaTrend_Backtest_Analysis.html`（至 `docs\`）、`tests\alphatrend\test_{engine,indicators,portfolio}.py`（至 `tests\`）
- Create: `src/alphatrend/portfolio_loader.py`、`src/alphatrend/data_fetcher.py`
- Test: `tests/test_portfolio_loader.py`、`tests/test_data_fetcher.py`

**Interfaces:**
- Consumes: `src.alphatrend.config.AlphaTrendConfig`
- Produces:
  - `@dataclass AssetItem(symbol: str, signal_symbol: Optional[str], weight: float, label: str)`
  - `@dataclass PortfolioSettings(portfolio_name: str, cash_symbol: str, rebalance_freq: Optional[str], at_config: AlphaTrendConfig, assets: List[AssetItem])`
  - `load_portfolio_settings(path: str | Path) -> PortfolioSettings`
  - `fetch_adjusted_ohlcv(symbol: str, lookback_days: int = 1825, end_date: Optional[str] = None) -> pd.DataFrame`（升冪 `DatetimeIndex`、欄位 `Open/High/Low/Close/Volume`；`end_date=None` 時不傳 `end` 以抓取至最新收盤日，有傳 `end_date`（含當日 `YYYY-MM-DD`）時對 `yfinance` 傳 `end_date + 1 天`；空資料拋 `ValueError`）

- [ ] **Step 1: 建立骨架並複製檔案**：依 Files 清單建立設定檔，**複製（`Copy-Item`）**來源檔案（不移動、不修改 `ETF_DCA`），並將複製後的文字檔統一正規化為 CRLF、UTF-8 無 BOM、無行尾空白；`config/portfolio.json` 預設 `QLD`(`signal_symbol: "QQQ"`, 0.60)、`GLD` 0.20、`IEF` 0.20、`cash_symbol: "BOXX"`、`rebalance_freq: "Q"`，`at_config` 鎖定 Global Constraints 的參數。
- [ ] **Step 2: 撰寫 `tests/test_portfolio_loader.py` 失敗測試**（路徑一律用 `Path(__file__).resolve().parents[1] / "config" / "portfolio.json"`，不依賴工作目錄）

```python
ROOT = Path(__file__).resolve().parents[1]

def _write(tmp_path, assets, **extra):
    data = {"portfolio_name": "t", "cash_symbol": "BOXX", "rebalance_freq": "Q", "assets": assets, **extra}
    p = tmp_path / "p.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p

def test_load_default_portfolio_json():
    s = load_portfolio_settings(ROOT / "config" / "portfolio.json")
    assert s.cash_symbol == "BOXX" and s.rebalance_freq == "Q"
    assert [a.symbol for a in s.assets] == ["QLD", "GLD", "IEF"]
    assert s.assets[0].signal_symbol == "QQQ" and s.assets[1].signal_symbol is None
    assert sum(a.weight for a in s.assets) == pytest.approx(1.0)
    assert (s.at_config.ap, s.at_config.coeff, s.at_config.src) == (14, 1.0, "close")

def test_load_normalizes_weights_and_missing_signal_symbol(tmp_path):
    s = load_portfolio_settings(_write(tmp_path, [{"symbol": "A", "weight": 0.4}, {"symbol": "B", "weight": 0.4}]))
    assert [a.weight for a in s.assets] == pytest.approx([0.5, 0.5])
    assert all(a.signal_symbol is None for a in s.assets)

@pytest.mark.parametrize("assets", [[], [{"symbol": "A", "weight": 0}], [{"symbol": "A", "weight": -1}, {"symbol": "B", "weight": 2}]])
def test_load_rejects_empty_assets_or_non_positive_weights(tmp_path, assets):
    with pytest.raises(ValueError):
        load_portfolio_settings(_write(tmp_path, assets))
```

- [ ] **Step 3: 撰寫 `tests/test_data_fetcher.py` 失敗測試**（`monkeypatch` 替換 `src.alphatrend.data_fetcher.yf.download`）
  - `test_fetch_flattens_multiindex_dedups_and_sorts`：回傳含 MultiIndex 欄位 `(Close, "QQQ")`、重複日期、亂序、NaN 列的 DataFrame → 結果欄位為單層 `Open/High/Low/Close/Volume`、索引嚴格遞增且無重複、無 NaN。
  - `test_fetch_passes_auto_adjust_true_and_default_lookback_1825`：斷言 `download` 被呼叫時 `kwargs["auto_adjust"] is True`、未傳 `end_date` 時不傳 `end`（或 `end is None`），且預設 `lookback_days == 1825`（Review Focus #8）。
  - `test_fetch_empty_raises_value_error`：`download` 回傳空 DataFrame → `pytest.raises(ValueError)`。
- [ ] **Step 4: 執行測試確認失敗**：`python -m pytest tests/test_portfolio_loader.py tests/test_data_fetcher.py -v`；Expected: FAIL（`ModuleNotFoundError: No module named 'src.alphatrend.portfolio_loader'`）。
- [ ] **Step 5: 實作 `portfolio_loader.py` 與 `data_fetcher.py`**（簽名見 Interfaces）
  - Loader：權重全部 `> 0` 才通過，再除以總和正規化；`assets` 為空拋 `ValueError`；`label` 預設為 `symbol`（有 `signal_symbol` 時為 `f"{symbol}(By{signal_symbol})"`）；JSON 省略 `at_config` 時預設為鎖定之 `AlphaTrendConfig(ap=14, coeff=1.0, src="close", no_volume_data=True, signal_mode="Original Cross", trade_dir="Long Only")`。
  - Fetcher：`yf.download(symbol, start=..., end=..., auto_adjust=True, progress=False)`（`end_date=None` 時省略 `end`；有傳時 `+ 1 day`），扁平化 MultiIndex，`dropna`、`~index.duplicated`、`sort_index`。
- [ ] **Step 6: 執行全套測試**：`python -m pytest tests/ -v`；Expected: ALL PASSED（複製進來的 engine/indicators/portfolio 測試 + 新增測試）。

---

### Task 2: 每日訊號掃描器（`src/alphatrend/scanner.py`）

**Files:**
- Create: `src/alphatrend/scanner.py`
- Test: `tests/test_scanner.py`

**Interfaces:**
- Consumes: `PortfolioSettings`／`AssetItem`（Task 1）、`compute_alphatrend(df, config) -> DataFrame`（含 `alpha_trend`, `alpha_trend_2`, `osc`, `orig_buy_trigger`, `orig_sell_trigger`, `state_dir`）
- Produces:
  - `AssetSignalStatus` dataclass：`symbol, signal_symbol, label, weight, is_holding, parked_symbol, action_today, as_of_date, signal_date, latest_close, parked_close, entry_date, entry_price, unrealized_pnl_pct, last_exit_date, signal_close, alpha_trend, alpha_trend_2, rsi_14, rsi_distance_to_50, reference_note`（可為 `None` 者皆 `Optional`）
  - `DailyScanReport` dataclass：`generated_at, portfolio_name, as_of_date, is_stale, cash_symbol, cash_close, rebalance_freq, is_rebalance_day, has_action_today, statuses: List[AssetSignalStatus], recent_events: List[Dict]`
  - `scan_portfolio_signals(settings: PortfolioSettings, price_map: Dict[str, pd.DataFrame], today: Optional[date] = None) -> DailyScanReport`

**語意定義（實作者不得自行解讀）：**
- `action_today`（以訊號標的最後一根已收盤 K 線）：`orig_buy_trigger` → `"BUY"`；`orig_sell_trigger` → `"SELL"`；否則 `state_dir == 1` → `"HOLD"`、`state_dir != 1` → `"WAIT"`。`has_action_today` = 任一檔為 `BUY`/`SELL`。
- `is_holding = (state_dir[-1] == 1)`；`rsi_14 = osc[-1]`；`rsi_distance_to_50 = rsi_14 - 50.0`（正值為多頭動能緩衝）。
- 日期對齊：以訊號標的 index 為準；交易標的先 `reindex(sig_df.index, method="ffill")`；`AssetSignalStatus.signal_date` = 訊號標的最後日期、`AssetSignalStatus.as_of_date` = 該檔交易標的 `trade_df` 最後日期、`DailyScanReport.as_of_date` = 主日曆（第一檔 `assets[0].symbol`）最後日期。
- 開倉價：最後一次 `orig_buy_trigger` 日之**下一根**交易標的 `Open` 為 `entry_price`、該日為 `entry_date`（若因交易標的歷史較短導致 `ffill` 後為 `NaN`，則 `entry_price = None`）；若 BUY 即為最後一根（今日剛觸發）→ `entry_date = signal_date`、`entry_price = latest_close`，且 `reference_note` 含「次日開盤進場（估計）」；歷史完全無 BUY → `entry_date = entry_price = None`。`unrealized_pnl_pct = latest_close / entry_price - 1`（無 `entry_price` 時為 `None`）。
- `last_exit_date`：最後一次 `orig_sell_trigger` 日期（空手時使用）；`parked_close`：`price_map[cash_symbol]` 最後 `Close`，缺資料為 `None`。
- `is_rebalance_day`：僅在 `rebalance_freq` 為 `"Q"`／`"Y"` 時，比對主日曆最後兩根交易日的 `(year, quarter)`／`year` 是否不同；`None` → `False`。
- `is_stale`：`(today or date.today()) - as_of_date > 5 天`。
- `recent_events`：所有資產最近 12 筆 BUY/SELL（`{"date","symbol","action"}`，日期降冪）。

- [ ] **Step 1: 撰寫 `tests/test_scanner.py` 失敗測試**（共用 helper `make_ohlcv(closes, start="2025-01-02")` 以 `pd.bdate_range` 建立 `Open=Close.shift(1).fillna(first)`、`High/Low=Close±1`、`Volume=1e6`；上升段後接下降段以製造 BUY → SELL，必要時 `monkeypatch` `scanner.compute_alphatrend` 回傳手工 `state_dir/orig_*_trigger` 序列以確保確定性）

```python
def test_holding_status_reports_entry_price_pnl_and_reference():
    # 手工序列：第 50 天 orig_buy_trigger=True 並持續 state_dir=1
    st = report.statuses[0]
    assert st.is_holding and st.action_today == "HOLD"
    assert st.entry_date == df.index[51].date()
    assert st.entry_price == pytest.approx(df["Open"].iloc[51])
    assert st.unrealized_pnl_pct == pytest.approx(df["Close"].iloc[-1] / df["Open"].iloc[51] - 1)
    assert st.rsi_distance_to_50 == pytest.approx(st.rsi_14 - 50.0)

def test_cash_status_reports_boxx_and_last_exit():
    st = report.statuses[0]
    assert not st.is_holding and st.action_today == "WAIT"
    assert st.parked_symbol == "BOXX" and st.parked_close == pytest.approx(boxx["Close"].iloc[-1])
    assert st.last_exit_date == sell_day.date()

def test_buy_today_marks_estimated_entry_and_has_action():
    assert st.action_today == "BUY" and report.has_action_today
    assert st.entry_price == pytest.approx(st.latest_close) and "次日開盤進場" in st.reference_note

def test_signal_date_mismatch_ffills_trade_data_without_crash():   # Review Focus #3
    # QQQ 多一根最後交易日；QLD 少該日
    assert st.signal_date == qqq.index[-1].date()
    assert st.latest_close == pytest.approx(qld["Close"].iloc[-1])  # ffill 值，非未來資料

def test_missing_cash_data_and_no_history_buy_do_not_crash():   # Review Focus #4
    # price_map 不含 BOXX；全程下降無 BUY
    assert report.cash_close is None and st.parked_close is None
    assert st.entry_price is None and st.unrealized_pnl_pct is None

@pytest.mark.parametrize("last_two, expected", [
    (("2026-03-31", "2026-04-02"), True),   # 假日順延
    (("2026-12-31", "2027-01-04"), True),   # 跨年亦跨季
    (("2026-04-02", "2026-04-03"), False),
])
def test_quarterly_rebalance_detection(last_two, expected):   # Review Focus #5
    assert report.is_rebalance_day is expected

def test_stale_data_flagged():   # Review Focus #6
    report = scan_portfolio_signals(settings, price_map, today=date(2026, 5, 1))  # as_of 距今 > 5 天
    assert report.is_stale is True

def test_long_holding_over_450_bars_preserves_entry_price():   # Review Focus #8
    # 600 根連續上漲序列（第 50 根 orig_buy_trigger=True、之後全程 state_dir=1）
    st = report.statuses[0]
    assert st.is_holding and st.entry_date == df.index[51].date()
    assert st.entry_price == pytest.approx(df["Open"].iloc[51])
```
（各測試的手工序列細節由實作者決定，但上述斷言為必備。）
- [ ] **Step 2: 執行測試確認失敗**：`python -m pytest tests/test_scanner.py -v`；Expected: FAIL（`ModuleNotFoundError`）。
- [ ] **Step 3: 實作 `scan_portfolio_signals`**（語意見上方「語意定義」）。
- [ ] **Step 4: 執行測試確認通過**：`python -m pytest tests/test_scanner.py -v`；Expected: PASS。

---

### Task 3: Telegram 日報格式化與推播模組（`src/alphatrend/notifier.py`）

**Files:**
- Create: `src/alphatrend/notifier.py`
- Test: `tests/test_notifier.py`

**Interfaces:**
- Consumes: `DailyScanReport`, `AssetSignalStatus`（Task 2）
- Produces:
  - `format_telegram_message(report: DailyScanReport, pages_url: Optional[str] = None) -> str`（長度 ≤ 4096）
  - `send_telegram_message(text: str, bot_token: Optional[str], chat_id: Optional[str], dry_run: bool = False, timeout: int = 15) -> bool`

**標題規則（優先序由上而下，取第一個符合者）：**
1. 有 `BUY`/`SELL`：`🚨 <b>AlphaTrend 今日訊號切換</b>`
2. `is_rebalance_day`：`⚖️ <b>每季再平衡提醒（本季首交易日）</b>`
3. 其他：`📊 <b>AlphaTrend 每日訊號日報</b>`
- 若同時有訊號切換與再平衡，標題用 1，並在其下加一行再平衡提醒；`is_stale` 時加 `⚠️ 資料可能過舊（as_of=YYYY-MM-DD）`。
- 各檔：權重、`label`、狀態（`🟢 持倉中` 顯示開倉日／開倉價／損益 %／出場參考 `AT 價位 + RSI(14) 與距 50`；`🅿️ 停泊 BOXX` 顯示 `parked_close`（`None` 時為 `BOXX N/A`）、上次平倉日、進場參考）。
- 所有動態文字經 `html.escape`；超過 4096 字元時須**逐行截斷**（不可切斷 HTML 標籤或實體），保留底部 `pages_url`（若有）並補上 `…（已截斷）`，總長 `<= 4096`。

- [ ] **Step 1: 撰寫 `tests/test_notifier.py` 失敗測試**（以 `dataclasses` 手工建構 `DailyScanReport`/`AssetSignalStatus`）

```python
def test_header_priority_signal_over_rebalance_over_daily():
    assert "今日訊號切換" in format_telegram_message(report_with_buy_and_rebalance).splitlines()[0]
    assert "每季再平衡提醒" in format_telegram_message(report_with_buy_and_rebalance)   # 次行提醒
    assert "每季再平衡提醒" in format_telegram_message(report_rebalance_only).splitlines()[0]
    assert "每日訊號日報" in format_telegram_message(report_plain).splitlines()[0]

def test_holding_and_boxx_sections():
    msg = format_telegram_message(report_mixed, pages_url="https://x.github.io/AlphaTrend/")
    assert "🟢 持倉中" in msg and "開倉價" in msg and "RSI(14)" in msg
    assert "🅿️" in msg and "BOXX" in msg and "https://x.github.io/AlphaTrend/" in msg

def test_boxx_missing_shows_na_and_stale_banner():   # Review Focus #4, #6
    msg = format_telegram_message(report_cash_none_stale)
    assert "BOXX N/A" in msg and "資料可能過舊" in msg

def test_message_escapes_html_and_truncates_to_4096():   # Review Focus #7
    assert "<script>" not in format_telegram_message(report_label_with_html)
    truncated = format_telegram_message(report_huge, pages_url="https://x.github.io/AlphaTrend/")
    assert len(truncated) <= 4096 and truncated.count("<b>") == truncated.count("</b>")
    assert "https://x.github.io/AlphaTrend/" in truncated

def test_send_dry_run_never_posts(monkeypatch):
    monkeypatch.setattr(notifier.requests, "post", lambda *a, **k: pytest.fail("不應發送 HTTP"))
    assert send_telegram_message("x", None, None, dry_run=True) is True

def test_send_missing_credentials_returns_false(monkeypatch):
    assert send_telegram_message("x", None, "1") is False and send_telegram_message("x", "t", None) is False

@pytest.mark.parametrize("behavior", ["http_401", "timeout"])
def test_send_http_error_or_timeout_returns_false(monkeypatch, behavior):
    # http_401：fake response.status_code=401 且 raise_for_status 拋 HTTPError；timeout：post 拋 requests.Timeout
    assert send_telegram_message("x", "t", "1") is False
```
- [ ] **Step 2: 執行測試確認失敗**：`python -m pytest tests/test_notifier.py -v`；Expected: FAIL（`ModuleNotFoundError`）。
- [ ] **Step 3: 實作 `notifier.py`**（`parse_mode="HTML"`、`requests.post(..., timeout=timeout)`，攔截 `requests.RequestException` 並以 `logging` 記錄，不記錄 token）。
- [ ] **Step 4: 執行測試確認通過**：`python -m pytest tests/test_notifier.py -v`；Expected: PASS。

---

### Task 4: 儀表板產生器（`dashboard.py`）與主入口（`scripts/run_daily_signals.py`）

**Files:**
- Create: `src/alphatrend/dashboard.py`、`scripts/run_daily_signals.py`
- Test: `tests/test_dashboard.py`、`tests/test_run_daily_signals.py`

**Interfaces:**
- Consumes: `DailyScanReport`, `load_portfolio_settings`, `fetch_adjusted_ohlcv`, `scan_portfolio_signals`, `format_telegram_message`, `send_telegram_message`
- Produces:
  - `render_dashboard_html(report: DailyScanReport) -> str`
  - `write_dashboard_site(report: DailyScanReport, output_dir: str | Path) -> Path`（輸出 `index.html` 與 `latest_signals.json`，回傳 `index.html` 路徑）
  - `main(argv: Optional[List[str]] = None) -> int`；CLI：`python scripts/run_daily_signals.py --config config/portfolio.json --output-dir site [--dry-run] [--pages-url URL]`；環境變數 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`、`PAGES_URL`（`--pages-url` 優先）
  - 退出碼：`0` 成功；`1` 任一 `symbol`/`signal_symbol` 抓取失敗（不寫站台、不推播）；`2` Telegram 推播失敗（站台已產出）。`--dry-run` 時終端機印出日報預覽，且不呼叫 HTTP。

- [ ] **Step 1: 撰寫失敗測試**

```python
# tests/test_dashboard.py
def test_render_dashboard_html_contains_assets_boxx_banner_and_no_external_cdn(tmp_path):
    out = write_dashboard_site(sample_report, tmp_path)
    html = out.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert all(s in html for s in ("QLD", "QQQ", "BOXX"))
    head = html.lower().split("</head>")[0]
    assert "<script src=" not in html.lower() and "https://" not in head and "http://" not in head
    data = json.loads((tmp_path / "latest_signals.json").read_text(encoding="utf-8"))
    assert [s["symbol"] for s in data["statuses"]] == ["QLD", "GLD", "IEF"]

def test_dashboard_shows_stale_and_action_banner():
    html = render_dashboard_html(report_buy_stale)
    assert "資料可能過舊" in html and "今日訊號切換" in html

# tests/test_run_daily_signals.py（monkeypatch fetch_adjusted_ohlcv 回傳合成資料；monkeypatch requests.post）
def test_dry_run_writes_site_prints_preview_and_never_posts(tmp_path, monkeypatch, capsys):
    assert main(["--config", cfg, "--output-dir", str(tmp_path), "--dry-run"]) == 0
    assert (tmp_path / "index.html").exists() and "AlphaTrend" in capsys.readouterr().out

def test_telegram_failure_still_writes_site_and_returns_2(tmp_path, monkeypatch):   # Review Focus #7
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t"); monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    # requests.post 拋 Timeout
    assert main(["--config", cfg, "--output-dir", str(tmp_path)]) == 2
    assert (tmp_path / "index.html").exists()

def test_fetch_failure_of_signal_symbol_returns_1_without_site(tmp_path, monkeypatch):   # Review Focus #2
    # QQQ 抓取拋 ValueError
    assert main(["--config", cfg, "--output-dir", str(tmp_path)]) == 1
    assert not (tmp_path / "index.html").exists()

def test_cash_symbol_fetch_failure_degrades_to_na(tmp_path, monkeypatch, capsys):   # Review Focus #2
    # BOXX 抓取拋 ValueError
    assert main(["--config", cfg, "--output-dir", str(tmp_path), "--dry-run"]) == 0
    assert "BOXX N/A" in capsys.readouterr().out

def test_script_runs_as_subprocess_with_pythonpath(tmp_path):   # 匯入路徑 smoke test
    r = subprocess.run([sys.executable, "scripts/run_daily_signals.py", "--help"], env={**os.environ, "PYTHONPATH": "."}, capture_output=True, text=True)
    assert r.returncode == 0
```
- [ ] **Step 2: 執行測試確認失敗**：`python -m pytest tests/test_dashboard.py tests/test_run_daily_signals.py -v`；Expected: FAIL（`ModuleNotFoundError`）。
- [ ] **Step 3: 實作**
  - `dashboard.py`：響應式單頁 HTML，無外部 CDN；含 KPI 卡、今日動作／再平衡／過舊橫幅、各標的持倉與進出參考卡、近期訊號切換表；所有動態文字 `html.escape`。
  - `run_daily_signals.py`：腳本開頭 `sys.path.insert(0, str(Path(__file__).resolve().parents[1]))` 以免依賴外部 `PYTHONPATH`；流程 `load_portfolio_settings` → 抓取全部 `symbol`／`signal_symbol`（失敗 → 退出碼 `1`）與 `cash_symbol`（失敗 → 略過）→ `scan_portfolio_signals` → `write_dashboard_site` → `format_telegram_message` → `send_telegram_message`（失敗 → 退出碼 `2`）。
- [ ] **Step 4: 執行測試與端對端驗證**
  - Run: `python -m pytest tests/ -v`；Expected: 全部通過。
  - Run: `python scripts/run_daily_signals.py --dry-run`；Expected: 終端機印出完整日報預覽，`site\index.html` 與 `site\latest_signals.json` 產生，退出碼 `0`。

---

### Task 5: GitHub Actions 工作流、外部排程指南、專案文件與規範檢查

**Files:**
- Create: `.github/workflows/daily_alphatrend_signals.yml`、`docs/external_cron_trigger_guide.md`、`README.md`、`TechStack.html`
- Test: `tests/test_repo_rules.py`

**Interfaces:**
- Consumes: `scripts/run_daily_signals.py`（退出碼語意見 Task 4）、`config/portfolio.json`、`site/`
- Produces: 可推送至新 GitHub Repo 並由 `cron-job.org` 觸發的完整 CI/CD 與操作文件。

- [ ] **Step 1: 撰寫 `tests/test_repo_rules.py` 失敗測試**

```python
def test_workflow_is_dispatch_only_with_pages_deploy_job():
    wf = yaml.safe_load((ROOT / ".github/workflows/daily_alphatrend_signals.yml").read_text(encoding="utf-8"))
    triggers = wf.get("on") or wf.get(True)          # PyYAML 會把 `on` 解析為 True
    assert "workflow_dispatch" in triggers and "schedule" not in triggers
    assert "dry_run" in triggers["workflow_dispatch"]["inputs"]
    deploy = wf["jobs"]["deploy"]
    needs = [deploy["needs"]] if isinstance(deploy["needs"], str) else deploy["needs"]
    assert deploy["environment"]["name"] == "github-pages" and "scan" in needs
    assert "dry_run" in deploy["if"] and "needs.scan.outputs.has_site" in deploy["if"]
    assert "hashFiles" not in deploy["if"]

def test_text_files_are_crlf_utf8_no_bom_no_trailing_whitespace():
    exts = {".py", ".md", ".html", ".yml", ".json", ".ini", ".txt", ".pine"}
    names = {".gitignore", ".gitattributes"}
    for p in ROOT.rglob("*"):
        if p.is_file() and (p.suffix in exts or p.name in names) and not set(p.parts) & {".git", "site", "__pycache__", ".pytest_cache"}:
            raw = p.read_bytes()
            assert not raw.startswith(b"\xef\xbb\xbf"), p
            raw.decode("utf-8")
            assert b"\n" not in raw.replace(b"\r\n", b""), f"非 CRLF: {p}"
            assert all(not l.rstrip(b"\r").endswith((b" ", b"\t")) for l in raw.split(b"\n")), f"行尾空白: {p}"
```
- [ ] **Step 2: 執行測試確認失敗**：`python -m pytest tests/test_repo_rules.py -v`；Expected: FAIL（workflow 不存在；格式不符的檔案會被點名）。
- [ ] **Step 3: 建立 `daily_alphatrend_signals.yml`**
  - `on: workflow_dispatch:` 含 boolean input `dry_run`（預設 `false`），**不得有 `schedule:`**。
  - Job `scan`：`runs-on: ubuntu-latest`、`permissions: contents: read`、env `PYTHONPATH: .`、`outputs: { has_site: "${{ steps.upload.outcome == 'success' }}" }`；steps：
    1. checkout → setup-python 3.12 → `pip install -r requirements.txt`
    2. `id: run_scan`、`continue-on-error: true`：`python scripts/run_daily_signals.py ${{ inputs.dry_run && '--dry-run' || '' }}`（Secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `PAGES_URL`）
    3. `actions/configure-pages@v5`（`if: ${{ !inputs.dry_run && hashFiles('site/index.html') != '' }}`）
    4. `id: upload`、`actions/upload-pages-artifact@v3`（`path: site`，同上 `if:`；`dry_run: true` 時只預覽不上傳，抓取失敗無 `site/index.html` 時亦略過）
    5. 最後一步：`if: ${{ steps.run_scan.outcome == 'failure' }}` → `exit 1`（使 Telegram 失敗時 Pages 仍部署、Actions 仍亮紅燈）。
  - Job `deploy`：`needs: scan`、`if: ${{ always() && !inputs.dry_run && needs.scan.result != 'cancelled' && needs.scan.outputs.has_site == 'true' }}`、`permissions: pages: write, id-token: write`、`environment: { name: github-pages, url: ${{ steps.deployment.outputs.page_url }} }`、step `actions/deploy-pages@v4`（`id: deployment`）。
- [ ] **Step 4: 撰寫 `docs/external_cron_trigger_guide.md`**（參照 `D:\MyProj\SuperTrend\docs\external_cron_trigger_guide.md` 結構，針對 `yanger1975/AlphaTrend` 與 `daily_alphatrend_signals.yml`）
  1. GitHub Secrets（`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `PAGES_URL`）與 Pages（Source = GitHub Actions）啟用。
  2. Fine-grained PAT（`Actions: Read and write`）。
  3. `cron-job.org` 每日 `07:00`（`Asia/Taipei`）`POST https://api.github.com/repos/yanger1975/AlphaTrend/actions/workflows/daily_alphatrend_signals.yml/dispatches`，Headers 與 Body（`{"ref":"main"}`）。
  4. PowerShell 與 Bash 本機一鍵測試指令；說明休市日／手動盤中觸發時日報會標註資料過舊。
- [ ] **Step 5: 撰寫正體中文 `README.md` 與 `TechStack.html`**
  - `README.md`：目的、安裝、完整 CLI 參數與環境變數、`config/portfolio.json` 欄位說明（含 `signal_symbol`、`BOXX`、`rebalance_freq`）、`--dry-run` 範例、預期輸出、退出碼 `0/1/2`、限制（`BOXX` 上市時間較短、資料來源為 yfinance、`lookback_days` 暖機假設）。
  - `TechStack.html`：高階架構、模組職責、資料流、外部依賴與套件用途、設計決策（零參數耦合、BOXX 免配息稅、外部精準排程、推播失敗不阻斷 Pages）與擴充點；須為合法 HTML5。
- [ ] **Step 6: 全套驗證**
  - Run: `python -m pytest tests/ -v`；Expected: 全部通過（含 `test_repo_rules.py`）。
  - Run: `python scripts/run_daily_signals.py --dry-run`；Expected: 退出碼 `0`、`site\index.html` 產生。
  - **不執行 `git commit`**，整理完成報告與遠端建倉上線步驟回報使用者，等待指示。
