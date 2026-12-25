"""測試 GitHub Pages 靜態儀表板產生器（src/alphatrend/dashboard.py）。"""

from datetime import date
import json
from pathlib import Path

from src.alphatrend.dashboard import render_dashboard_html, write_dashboard_site
from src.alphatrend.scanner import AssetSignalStatus, DailyScanReport


def _sample_report(has_action: bool = False, is_stale: bool = False) -> DailyScanReport:
    statuses = [
        AssetSignalStatus(
            symbol="QLD",
            signal_symbol="QQQ",
            label="QLD(ByQQQ)",
            weight=0.6,
            is_holding=True,
            parked_symbol="BOXX",
            action_today="BUY" if has_action else "HOLD",
            as_of_date=date(2026, 4, 2),
            signal_date=date(2026, 4, 2),
            latest_close=105.0,
            parked_close=110.2,
            entry_date=date(2026, 2, 10),
            entry_price=95.0,
            unrealized_pnl_pct=105.0 / 95.0 - 1.0,
            last_exit_date=date(2026, 1, 15),
            signal_close=500.0,
            alpha_trend=490.0,
            alpha_trend_2=485.0,
            rsi_14=61.2,
            rsi_distance_to_50=11.2,
            reference_note="出場參考：AT=490.00",
        ),
        AssetSignalStatus(
            symbol="GLD",
            signal_symbol=None,
            label="GLD",
            weight=0.2,
            is_holding=True,
            parked_symbol="BOXX",
            action_today="HOLD",
            as_of_date=date(2026, 4, 2),
            signal_date=date(2026, 4, 2),
            latest_close=280.0,
            parked_close=110.2,
            entry_date=date(2026, 1, 20),
            entry_price=260.0,
            unrealized_pnl_pct=280.0 / 260.0 - 1.0,
            last_exit_date=None,
            signal_close=280.0,
            alpha_trend=272.0,
            alpha_trend_2=269.0,
            rsi_14=58.0,
            rsi_distance_to_50=8.0,
            reference_note="出場參考：AT=272.00",
        ),
        AssetSignalStatus(
            symbol="IEF",
            signal_symbol=None,
            label="IEF",
            weight=0.2,
            is_holding=False,
            parked_symbol="BOXX",
            action_today="WAIT",
            as_of_date=date(2026, 4, 2),
            signal_date=date(2026, 4, 2),
            latest_close=92.5,
            parked_close=110.2,
            entry_date=None,
            entry_price=None,
            unrealized_pnl_pct=None,
            last_exit_date=date(2026, 3, 10),
            signal_close=92.5,
            alpha_trend=93.5,
            alpha_trend_2=94.0,
            rsi_14=44.5,
            rsi_distance_to_50=-5.5,
            reference_note="進場參考：待 AT 上穿 AT2",
        ),
    ]
    return DailyScanReport(
        generated_at="2026-04-02 07:00:00",
        portfolio_name="AlphaTrend 多資產動能配置",
        as_of_date=date(2026, 4, 2),
        is_stale=is_stale,
        cash_symbol="BOXX",
        cash_close=110.2,
        rebalance_freq="Q",
        is_rebalance_day=True,
        has_action_today=has_action,
        statuses=statuses,
        recent_events=[
            {"date": "2026-03-10", "symbol": "IEF", "action": "CLOSED LONG", "price": 93.45, "price_estimated": False}
        ],
    )


def test_render_dashboard_html_contains_assets_boxx_banner_and_no_external_cdn(tmp_path: Path):
    out = write_dashboard_site(_sample_report(), tmp_path)
    html = out.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert all(token in html for token in ("QLD", "QQQ", "GLD", "IEF", "BOXX"))
    assert "CLOSED LONG" in html
    assert "93.45" in html
    assert "進出場價位" in html
    head = html.lower().split("</head>")[0]
    assert "<script src=" not in html.lower()
    assert "https://" not in head
    assert "http://" not in head

    json_path = tmp_path / "latest_signals.json"
    assert json_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert [s["symbol"] for s in data["statuses"]] == ["QLD", "GLD", "IEF"]


def test_dashboard_shows_stale_and_action_banner():
    html = render_dashboard_html(_sample_report(has_action=True, is_stale=True))
    assert "資料可能過舊" in html
    assert "今日訊號切換" in html

    yearly = _sample_report(has_action=False, is_stale=False)
    yearly.rebalance_freq = "Y"
    assert "每年再平衡提醒" in render_dashboard_html(yearly)
