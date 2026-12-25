"""GitHub Pages 靜態互動儀表板產生器（無外部 CDN 依賴）。"""

from dataclasses import asdict
from datetime import date
import html
import json
from pathlib import Path
from typing import Any, List, Union

from src.alphatrend.scanner import AssetSignalStatus, DailyScanReport


def _json_default(obj: Any) -> Any:
    if isinstance(obj, date):
        return obj.isoformat()
    raise TypeError(f"無法序列化型別: {type(obj).__name__}")


def _render_asset_card(st: AssetSignalStatus) -> str:
    label = html.escape(st.label)
    symbol = html.escape(st.symbol)
    sig_label = html.escape(st.signal_symbol or st.symbol)
    cash_sym = html.escape(st.parked_symbol)
    weight_pct = f"{st.weight * 100.0:.0f}%"

    if st.is_holding:
        badge_cls = "badge-hold"
        status_text = f"🟢 持倉中（{symbol}）"
        entry_date_str = st.entry_date.isoformat() if st.entry_date else "N/A"
        entry_price_str = f"{st.entry_price:.2f}" if st.entry_price is not None else "N/A"
        pnl_str = f"{st.unrealized_pnl_pct * 100.0:+.2f}%" if st.unrealized_pnl_pct is not None else "N/A"
        pnl_cls = "pos" if (st.unrealized_pnl_pct or 0.0) >= 0 else "neg"
        detail_html = (
            f'<div class="metric-row"><span>開倉日 / 開倉價</span><strong>{entry_date_str} / {entry_price_str}</strong></div>'
            f'<div class="metric-row"><span>未實現損益</span><strong class="{pnl_cls}">{pnl_str}</strong></div>'
        )
    else:
        badge_cls = "badge-cash"
        cash_price = f"{st.parked_close:.2f}" if st.parked_close is not None else "N/A"
        status_text = f"🅿️ 空手停泊 {cash_sym}（{cash_price}）"
        exit_str = st.last_exit_date.isoformat() if st.last_exit_date else "N/A"
        detail_html = (
            f'<div class="metric-row"><span>停泊標的</span><strong>{cash_sym}（{cash_price}）</strong></div>'
            f'<div class="metric-row"><span>上次平倉日</span><strong>{exit_str}</strong></div>'
        )

    action_cls = "act-buy" if st.action_today == "BUY" else ("act-sell" if st.action_today == "SELL" else "act-idle")
    display_action = "CLOSED LONG" if st.action_today == "SELL" else st.action_today
    note = html.escape(st.reference_note)

    return f"""
      <article class="card">
        <div class="card-head">
          <div>
            <h2>{label}</h2>
            <div class="sub">權重 {weight_pct}｜訊號源 {sig_label}（{st.signal_date.isoformat()}）</div>
          </div>
          <span class="action-tag {action_cls}">{html.escape(display_action)}</span>
        </div>
        <div class="status-pill {badge_cls}">{status_text}</div>
        <div class="metrics">
          <div class="metric-row"><span>最新收盤（{st.as_of_date.isoformat()}）</span><strong>{st.latest_close:.2f}</strong></div>
          {detail_html}
          <div class="metric-row"><span>AlphaTrend / AT2</span><strong>{st.alpha_trend:.2f} / {st.alpha_trend_2:.2f}</strong></div>
          <div class="metric-row"><span>RSI(14) / 距 50</span><strong>{st.rsi_14:.1f}（{st.rsi_distance_to_50:+.1f}）</strong></div>
        </div>
        <p class="note">{note}</p>
      </article>"""


def render_dashboard_html(report: DailyScanReport) -> str:
    """產出單頁自包含響應式 HTML5 儀表板。"""
    title = html.escape(report.portfolio_name)
    cash_sym = html.escape(report.cash_symbol)
    cash_val = f"{report.cash_close:.2f}" if report.cash_close is not None else f"{cash_sym} N/A"
    holding_count = sum(1 for st in report.statuses if st.is_holding)
    holding_weight = sum(st.weight for st in report.statuses if st.is_holding) * 100.0
    cash_weight = 100.0 - holding_weight

    banners: List[str] = []
    if report.has_action_today:
        banners.append('<div class="banner banner-alert">🚨 <strong>AlphaTrend 今日訊號切換</strong>：請檢視下方標註 BUY / CLOSED LONG 之標的。</div>')
    if report.is_rebalance_day:
        rebal_banner = (
            "每年再平衡提醒</strong>：今日為本年首個交易日，請依目標權重調整部位。"
            if (report.rebalance_freq or "").upper() == "Y"
            else "每季再平衡提醒</strong>：今日為本季首個交易日，請依目標權重調整部位。"
        )
        banners.append(f'<div class="banner banner-rebal">⚖️ <strong>{rebal_banner}</div>')
    if report.is_stale:
        banners.append(
            f'<div class="banner banner-stale">⚠️ <strong>資料可能過舊</strong>：最新收盤基準日為 {report.as_of_date.isoformat()}，可能因美股休市或資料延遲。</div>'
        )
    banners_html = "\n".join(banners)

    cards_html = "\n".join(_render_asset_card(st) for st in report.statuses)

    if report.recent_events:
        rows = []
        for ev in report.recent_events:
            ev_date = html.escape(str(ev.get("date", "")))
            ev_sym = html.escape(str(ev.get("symbol", "")))
            raw_act = str(ev.get("action", ""))
            ev_act = html.escape("CLOSED LONG" if raw_act == "SELL" else raw_act)
            cls = "act-buy" if raw_act == "BUY" else "act-sell"
            raw_price = ev.get("price")
            if raw_price is None:
                price_str = "N/A"
            else:
                suffix = "（估）" if ev.get("price_estimated") else ""
                price_str = f"{float(raw_price):.2f}{suffix}"
            rows.append(
                f'<tr><td>{ev_date}</td><td>{ev_sym}</td><td><span class="action-tag {cls}">{ev_act}</span></td><td>{price_str}</td></tr>'
            )
        events_html = "\n".join(rows)
    else:
        events_html = '<tr><td colspan="4" class="empty">尚無歷史訊號切換紀錄</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title} — 每日訊號儀表板</title>
  <style>
    :root {{
      --bg: #0f172a;
      --panel: #1e293b;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --green: #22c55e;
      --red: #ef4444;
      --amber: #f59e0b;
      --blue: #38bdf8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px 16px 48px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.6;
    }}
    .container {{ max-width: 1120px; margin: 0 auto; }}
    header {{ margin-bottom: 20px; }}
    h1 {{ margin: 0 0 6px; font-size: 1.75rem; }}
    .meta {{ color: var(--muted); font-size: 0.92rem; }}
    .banner {{
      padding: 12px 16px;
      border-radius: 10px;
      margin-bottom: 12px;
      border: 1px solid var(--border);
    }}
    .banner-alert {{ background: rgba(239, 68, 68, 0.16); border-color: var(--red); }}
    .banner-rebal {{ background: rgba(56, 189, 248, 0.14); border-color: var(--blue); }}
    .banner-stale {{ background: rgba(245, 158, 11, 0.16); border-color: var(--amber); }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 12px;
      margin: 18px 0 24px;
    }}
    .kpi {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px 16px;
    }}
    .kpi .label {{ color: var(--muted); font-size: 0.85rem; }}
    .kpi .value {{ font-size: 1.35rem; font-weight: 700; margin-top: 4px; }}
    .cards {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(310px, 1fr));
      gap: 16px;
      margin-bottom: 28px;
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px;
    }}
    .card-head {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 8px;
      margin-bottom: 12px;
    }}
    .card-head h2 {{ margin: 0; font-size: 1.2rem; }}
    .sub {{ color: var(--muted); font-size: 0.84rem; }}
    .status-pill {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.88rem;
      font-weight: 600;
      margin-bottom: 12px;
    }}
    .badge-hold {{ background: rgba(34, 197, 94, 0.18); color: #86efac; }}
    .badge-cash {{ background: rgba(148, 163, 184, 0.2); color: #e2e8f0; }}
    .action-tag {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.8rem;
      font-weight: 700;
    }}
    .act-buy {{ background: rgba(34, 197, 94, 0.25); color: #86efac; }}
    .act-sell {{ background: rgba(239, 68, 68, 0.25); color: #fca5a5; }}
    .act-idle {{ background: rgba(148, 163, 184, 0.18); color: var(--muted); }}
    .metrics {{ border-top: 1px solid var(--border); padding-top: 10px; }}
    .metric-row {{
      display: flex;
      justify-content: space-between;
      padding: 4px 0;
      font-size: 0.92rem;
    }}
    .metric-row span {{ color: var(--muted); }}
    .pos {{ color: var(--green); }}
    .neg {{ color: var(--red); }}
    .note {{
      margin: 12px 0 0;
      padding-top: 10px;
      border-top: 1px dashed var(--border);
      color: var(--muted);
      font-size: 0.86rem;
    }}
    .table-wrap {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 18px;
      overflow-x: auto;
    }}
    .table-wrap h3 {{ margin: 0 0 12px; font-size: 1.05rem; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ padding: 8px 10px; text-align: left; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; }}
    .empty {{ color: var(--muted); text-align: center; }}
    footer {{ margin-top: 24px; color: var(--muted); font-size: 0.82rem; text-align: center; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>{title}</h1>
      <div class="meta">基準日：{report.as_of_date.isoformat()}｜產出時間：{html.escape(report.generated_at)}｜基準參數：AP=14, Coeff=1.0, RSI, Original Cross, Long Only</div>
    </header>
    {banners_html}
    <section class="kpi-grid">
      <div class="kpi"><div class="label">目前持倉標的</div><div class="value">{holding_count} / {len(report.statuses)}</div></div>
      <div class="kpi"><div class="label">風險資產配置比例</div><div class="value">{holding_weight:.0f}%</div></div>
      <div class="kpi"><div class="label">空手停泊比例（{cash_sym}）</div><div class="value">{cash_weight:.0f}%</div></div>
      <div class="kpi"><div class="label">{cash_sym} 最新收盤</div><div class="value">{cash_val}</div></div>
    </section>
    <section class="cards">
      {cards_html}
    </section>
    <section class="table-wrap">
      <h3>近期訊號切換紀錄（最多 12 筆）</h3>
      <table>
        <thead><tr><th>訊號日</th><th>標的</th><th>訊號</th><th>進出場價位（次日開盤）</th></tr></thead>
        <tbody>
          {events_html}
        </tbody>
      </table>
    </section>
    <footer>AlphaTrend 每日訊號系統・自動產生之靜態儀表板</footer>
  </div>
</body>
</html>
"""


def write_dashboard_site(report: DailyScanReport, output_dir: Union[str, Path]) -> Path:
    """輸出 site/index.html 與 site/latest_signals.json，並回傳 index.html 路徑。"""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    html_content = render_dashboard_html(report)
    index_path = out_dir / "index.html"
    index_path.write_text(html_content, encoding="utf-8", newline="\r\n")

    json_path = out_dir / "latest_signals.json"
    json_text = json.dumps(
        asdict(report),
        ensure_ascii=False,
        indent=2,
        default=_json_default,
        allow_nan=False,
    )
    json_path.write_text(json_text + "\n", encoding="utf-8", newline="\r\n")

    return index_path
