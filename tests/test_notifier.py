"""測試 Telegram 日報格式化與推播模組（src/alphatrend/notifier.py）。"""

from datetime import date

import pytest
import requests

import src.alphatrend.notifier as notifier
from src.alphatrend.notifier import format_telegram_message, send_telegram_message
from src.alphatrend.scanner import AssetSignalStatus, DailyScanReport


def _make_status(
    symbol: str = "QLD",
    label: str = "QLD(ByQQQ)",
    is_holding: bool = True,
    action_today: str = "HOLD",
    parked_close=110.5,
    note: str = "🟢 安全：QQQ 收盤 500.00（高於支撐 AT=490.00 +2.0%），RSI(14)=61.2（距 50 +11.2）",
) -> AssetSignalStatus:
    return AssetSignalStatus(
        symbol=symbol,
        signal_symbol="QQQ" if symbol == "QLD" else None,
        label=label,
        weight=0.6 if symbol == "QLD" else 0.2,
        is_holding=is_holding,
        parked_symbol="BOXX",
        action_today=action_today,
        as_of_date=date(2026, 4, 2),
        signal_date=date(2026, 4, 2),
        latest_close=105.0,
        parked_close=parked_close,
        entry_date=date(2026, 2, 10) if is_holding else None,
        entry_price=95.0 if is_holding else None,
        unrealized_pnl_pct=(105.0 / 95.0 - 1.0) if is_holding else None,
        last_exit_date=date(2026, 3, 20) if not is_holding else None,
        signal_close=500.0,
        alpha_trend=490.0,
        alpha_trend_2=485.0,
        rsi_14=61.2,
        rsi_distance_to_50=11.2,
        reference_note=note,
    )


def _make_report(
    statuses=None,
    has_action_today: bool = False,
    is_rebalance_day: bool = False,
    is_stale: bool = False,
    cash_close=110.5,
) -> DailyScanReport:
    return DailyScanReport(
        generated_at="2026-04-02 07:00:00",
        portfolio_name="AlphaTrend 多資產動能配置",
        as_of_date=date(2026, 4, 2),
        is_stale=is_stale,
        cash_symbol="BOXX",
        cash_close=cash_close,
        rebalance_freq="Q",
        is_rebalance_day=is_rebalance_day,
        has_action_today=has_action_today,
        statuses=statuses or [_make_status()],
        recent_events=[],
    )


def test_header_priority_signal_over_rebalance_over_daily():
    report_both = _make_report(
        statuses=[_make_status(action_today="BUY")],
        has_action_today=True,
        is_rebalance_day=True,
    )
    msg_both = format_telegram_message(report_both)
    assert "今日訊號切換" in msg_both.splitlines()[0]
    assert "每季再平衡提醒" in msg_both

    report_reb = _make_report(has_action_today=False, is_rebalance_day=True)
    assert "每季再平衡提醒" in format_telegram_message(report_reb).splitlines()[0]

    report_plain = _make_report(has_action_today=False, is_rebalance_day=False)
    assert "每日訊號日報" in format_telegram_message(report_plain).splitlines()[0]

    report_yearly = _make_report(has_action_today=False, is_rebalance_day=True)
    report_yearly.rebalance_freq = "Y"
    assert "每年再平衡提醒" in format_telegram_message(report_yearly).splitlines()[0]


def test_holding_and_boxx_sections():
    report_mixed = _make_report(
        statuses=[
            _make_status("QLD", "QLD(ByQQQ)", is_holding=True, action_today="HOLD"),
            _make_status("IEF", "IEF", is_holding=False, action_today="WAIT", parked_close=110.5),
        ]
    )
    msg = format_telegram_message(report_mixed, pages_url="https://x.github.io/AlphaTrend/")
    assert "🟢 持倉中" in msg
    assert "開倉價" in msg
    assert "RSI(14)" in msg
    assert "🅿️" in msg
    assert "BOXX" in msg
    assert "https://x.github.io/AlphaTrend/" in msg


def test_boxx_missing_shows_na_and_stale_banner():
    report_cash_none_stale = _make_report(
        statuses=[_make_status("IEF", "IEF", is_holding=False, action_today="WAIT", parked_close=None)],
        cash_close=None,
        is_stale=True,
    )
    msg = format_telegram_message(report_cash_none_stale)
    assert "BOXX N/A" in msg
    assert "資料可能過舊" in msg


def test_message_escapes_html_and_truncates_to_4096():
    report_html = _make_report(
        statuses=[_make_status("QLD", "<script>alert(1)&x</script>", is_holding=True)]
    )
    escaped = format_telegram_message(report_html)
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped

    huge_statuses = [
        _make_status(f"SYM{i}", f"SYM{i}", is_holding=True, note="說明文字" * 40)
        for i in range(40)
    ]
    report_huge = _make_report(statuses=huge_statuses)
    truncated = format_telegram_message(report_huge, pages_url="https://x.github.io/AlphaTrend/")
    assert len(truncated) <= 4096
    assert truncated.count("<b>") == truncated.count("</b>")
    assert "https://x.github.io/AlphaTrend/" in truncated
    assert "…（已截斷）" in truncated


def test_send_dry_run_never_posts(monkeypatch):
    monkeypatch.setattr(notifier.requests, "post", lambda *a, **k: pytest.fail("不應發送 HTTP"))
    assert send_telegram_message("test", None, None, dry_run=True) is True


def test_send_missing_credentials_returns_false():
    assert send_telegram_message("test", None, "123") is False
    assert send_telegram_message("test", "token", None) is False
    assert send_telegram_message("test", "", "123") is False


@pytest.mark.parametrize("behavior", ["http_401", "timeout"])
def test_send_http_error_or_timeout_returns_false(monkeypatch, behavior):
    class FakeResponse:
        status_code = 401
        text = "Unauthorized"

        def raise_for_status(self):
            raise requests.HTTPError("401 Unauthorized")

    def fake_post(*args, **kwargs):
        if behavior == "timeout":
            raise requests.Timeout("timed out")
        return FakeResponse()

    monkeypatch.setattr(notifier.requests, "post", fake_post)
    assert send_telegram_message("test", "token", "123") is False
