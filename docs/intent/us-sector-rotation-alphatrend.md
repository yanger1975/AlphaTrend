# 意圖聲明：美股 10 大產業 ETF AlphaTrend 強勢輪動回測研究

- **建立日期**：2026-12-31
- **專案路徑**：`D:\MyProj\AlphaTrend`

## 已確認意圖
- **目標產出（Outcome）**：將 10 檔美股產業 ETF（`XLK, XLF, XLE, XLV, XLI, XLY, XLP, XLU, XLB, SMH`）歷史還原價快取至 `data/`，實測「AlphaTrend 多頭 + `(Close - AT) / AT` 排序取前 3 / 前 4 檔等權，不足名額停泊短債（`BIL` 代理 `SGOV`/`BOXX`），每週重排、週中破線即退場停泊」輪動策略，並另存獨立比較報告至 `data/report/`。
- **使用對象（User）**：使用者本人，用來評估產業輪動策略是否能擊敗或補充現有配置。
- **動機（Why now）**：剛完成核心配置切換（`60/20/20 QLD+GLD+DIVB`），想驗證「跨產業強勢輪動 + 不足名額停泊短債」在 15 年與 9 年區間是否能提供更佳的風險報酬比。
- **成功標準（Success）**：於 2012～2026（15 年）與 2018～2026（9 年）提供 Top 3 / Top 4 完整績效（CAGR、收盤／盤中 MDD、Sharpe、Calmar、換倉次數、2022 熊市與逐年報酬），並與 `QQQ Buy & Hold`、`60/20/20 QLD+GLD+DIVB` 及原 `IEF` 基準橫向對照。
- **核心限制（Constraint）**：嚴格維持 `AlphaTrend (AP=14, Coeff=1.0, RSI, Original Cross, Long Only)` 零調參基準、嚴格無前視（收盤計算、次日開盤成交）、獨立新報告檔、Windows CRLF / UTF-8 無 BOM、不自動 `git commit`。
- **不在範圍內（Out of scope）**：不改動現有 `config/portfolio.json`、每日推播與 GitHub Pages 系統、不納入 `XLC`/`XLRE`、不做過度參數尋優。
