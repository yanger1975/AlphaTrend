"""測試每日訊號掃描器（src/alphatrend/scanner.py）。"""

from datetime import date
from typing import List, Optional

import numpy as np
import pandas as pd
import pytest

from src.alphatrend.config import AlphaTrendConfig
from src.alphatrend.portfolio_loader import AssetItem, PortfolioSettings
import src.alphatrend.scanner as scanner
from src.alphatrend.scanner import scan_portfolio_signals


def make_ohlcv(closes: List[float], start: str = "2025-01-02", dates=None) -> pd.DataFrame:
    """以收盤價序列建立確定性合成 OHLCV DataFrame。"""
    idx = pd.to_datetime(dates) if dates is not None else pd.bdate_range(start=start, periods=len(closes))
    close_s = pd.Series(closes, index=idx, dtype=float)
    open_s = close_s.shift(1).fillna(close_s.iloc[0])
    return pd.DataFrame(
        {
            "Open": open_s,
            "High": close_s + 1.0,
            "Low": close_s - 1.0,
            "Close": close_s,
            "Volume": 1_000_000.0,
        },
        index=idx,
    )


def make_indicator_df(
    index: pd.DatetimeIndex,
    state_dir: List[int],
    buy_indices: Optional[List[int]] = None,
    sell_indices: Optional[List[int]] = None,
    at_val: float = 100.0,
    at2_val: float = 99.0,
    rsi_val: float = 62.5,
) -> pd.DataFrame:
    """建立確定性 compute_alphatrend 輸出 DataFrame。"""
    n = len(index)
    orig_buy = np.zeros(n, dtype=bool)
    orig_sell = np.zeros(n, dtype=bool)
    for i in (buy_indices or []):
        orig_buy[i] = True
    for i in (sell_indices or []):
        orig_sell[i] = True
    return pd.DataFrame(
        {
            "alpha_trend": np.full(n, at_val, dtype=float),
            "alpha_trend_2": np.full(n, at2_val, dtype=float),
            "osc": np.full(n, rsi_val, dtype=float),
            "orig_buy_trigger": orig_buy,
            "orig_sell_trigger": orig_sell,
            "state_dir": np.array(state_dir, dtype=int),
        },
        index=index,
    )


def _single_asset_settings(symbol: str = "QLD", signal_symbol: Optional[str] = None, rebalance_freq: Optional[str] = "Q") -> PortfolioSettings:
    label = f"{symbol}(By{signal_symbol})" if signal_symbol else symbol
    return PortfolioSettings(
        portfolio_name="測試組合",
        cash_symbol="BOXX",
        rebalance_freq=rebalance_freq,
        at_config=AlphaTrendConfig(),
        assets=[AssetItem(symbol=symbol, signal_symbol=signal_symbol, weight=1.0, label=label)],
    )


def test_holding_status_reports_entry_price_pnl_and_reference(monkeypatch):
    closes = [100.0 + i * 0.5 for i in range(80)]
    df = make_ohlcv(closes)
    state = [-1] * 50 + [1] * 30
    ind = make_indicator_df(df.index, state, buy_indices=[50], at_val=135.0, at2_val=133.0, rsi_val=64.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("GLD")
    boxx = make_ohlcv([105.0] * 80)
    report = scan_portfolio_signals(settings, {"GLD": df, "BOXX": boxx}, today=df.index[-1].date())
    st = report.statuses[0]

    assert st.is_holding is True
    assert st.action_today == "HOLD"
    assert report.has_action_today is False
    assert st.entry_date == df.index[51].date()
    assert st.entry_price == pytest.approx(df["Open"].iloc[51])
    assert st.unrealized_pnl_pct == pytest.approx(df["Close"].iloc[-1] / df["Open"].iloc[51] - 1.0)
    assert st.alpha_trend == pytest.approx(135.0)
    assert st.rsi_14 == pytest.approx(64.0)
    assert st.rsi_distance_to_50 == pytest.approx(14.0)
    assert "安全" in st.reference_note and "RSI(14)" in st.reference_note
    assert any(ev["action"] == "BUY" and ev["price"] == pytest.approx(df["Open"].iloc[51]) for ev in report.recent_events)


def test_cash_status_reports_boxx_and_last_exit(monkeypatch):
    closes = [120.0 - i * 0.3 for i in range(60)]
    df = make_ohlcv(closes)
    boxx = make_ohlcv([108.25] * 60)
    state = [1] * 40 + [-1] * 20
    ind = make_indicator_df(df.index, state, buy_indices=[10], sell_indices=[40], at_val=105.0, rsi_val=42.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("GLD")
    report = scan_portfolio_signals(settings, {"GLD": df, "BOXX": boxx}, today=df.index[-1].date())
    st = report.statuses[0]

    assert st.is_holding is False
    assert st.action_today == "WAIT"
    assert st.parked_symbol == "BOXX"
    assert st.parked_close == pytest.approx(108.25)
    assert st.last_exit_date == df.index[40].date()
    assert st.rsi_distance_to_50 == pytest.approx(-8.0)
    assert "觀望停泊" in st.reference_note
    sell_events = [ev for ev in report.recent_events if ev["date"] == df.index[40].strftime("%Y-%m-%d")]
    assert len(sell_events) == 1
    assert sell_events[0]["action"] == "CLOSED LONG"
    assert sell_events[0]["price"] == pytest.approx(df["Open"].iloc[41])
    assert all(ev["action"] != "SELL" for ev in report.recent_events)


def test_buy_today_marks_estimated_entry_and_has_action(monkeypatch):
    closes = [100.0 + i * 0.2 for i in range(40)]
    df = make_ohlcv(closes)
    state = [-1] * 39 + [1]
    ind = make_indicator_df(df.index, state, buy_indices=[39], at_val=106.0, rsi_val=55.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("GLD")
    report = scan_portfolio_signals(settings, {"GLD": df}, today=df.index[-1].date())
    st = report.statuses[0]

    assert st.action_today == "BUY"
    assert report.has_action_today is True
    assert st.entry_date == df.index[-1].date()
    assert st.entry_price == pytest.approx(st.latest_close)
    assert st.unrealized_pnl_pct == pytest.approx(0.0)
    assert "次日開盤進場" in st.reference_note


def test_signal_date_mismatch_ffills_trade_data_without_crash(monkeypatch):
    qqq = make_ohlcv([400.0 + i for i in range(50)])
    qld = make_ohlcv([80.0 + i * 0.5 for i in range(49)], dates=qqq.index[:-1])
    state = [-1] * 20 + [1] * 30
    ind = make_indicator_df(qqq.index, state, buy_indices=[20], at_val=440.0, rsi_val=60.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("QLD", signal_symbol="QQQ")
    report = scan_portfolio_signals(settings, {"QLD": qld, "QQQ": qqq}, today=qqq.index[-1].date())
    st = report.statuses[0]

    assert st.signal_date == qqq.index[-1].date()
    assert st.as_of_date == qld.index[-1].date()
    assert report.as_of_date == qld.index[-1].date()
    assert st.latest_close == pytest.approx(qld["Close"].iloc[-1])


def test_missing_cash_data_and_no_history_buy_do_not_crash(monkeypatch):
    df = make_ohlcv([100.0 - i * 0.2 for i in range(40)])
    state = [-1] * 40
    ind = make_indicator_df(df.index, state, buy_indices=[], sell_indices=[], at_val=95.0, rsi_val=35.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("IEF")
    report = scan_portfolio_signals(settings, {"IEF": df}, today=df.index[-1].date())
    st = report.statuses[0]

    assert report.cash_close is None
    assert st.parked_close is None
    assert st.entry_date is None
    assert st.entry_price is None
    assert st.unrealized_pnl_pct is None


@pytest.mark.parametrize(
    "last_two, expected",
    [
        (("2026-03-31", "2026-04-02"), True),
        (("2026-12-31", "2027-01-04"), True),
        (("2026-04-02", "2026-04-03"), False),
    ],
)
def test_quarterly_rebalance_detection(monkeypatch, last_two, expected):
    base_dates = list(pd.bdate_range("2026-01-05", periods=30))
    dates = base_dates + [pd.Timestamp(last_two[0]), pd.Timestamp(last_two[1])]
    df = make_ohlcv([100.0 + i * 0.1 for i in range(len(dates))], dates=dates)
    ind = make_indicator_df(df.index, [1] * len(df), buy_indices=[5])
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("GLD", rebalance_freq="Q")
    report = scan_portfolio_signals(settings, {"GLD": df}, today=df.index[-1].date())
    assert report.is_rebalance_day is expected


def test_stale_data_flagged(monkeypatch):
    df = make_ohlcv([100.0 + i * 0.1 for i in range(30)], start="2026-01-02")
    ind = make_indicator_df(df.index, [1] * 30, buy_indices=[5])
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("GLD")
    report = scan_portfolio_signals(settings, {"GLD": df}, today=date(2026, 5, 1))
    assert report.is_stale is True


def test_long_holding_over_450_bars_preserves_entry_price(monkeypatch):
    closes = [100.0 + i * 0.2 for i in range(600)]
    df = make_ohlcv(closes, start="2023-01-02")
    state = [-1] * 50 + [1] * 550
    ind = make_indicator_df(df.index, state, buy_indices=[50], at_val=215.0, rsi_val=68.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("QLD")
    report = scan_portfolio_signals(settings, {"QLD": df}, today=df.index[-1].date())
    st = report.statuses[0]

    assert st.is_holding is True
    assert st.entry_date == df.index[51].date()
    assert st.entry_price == pytest.approx(df["Open"].iloc[51])


def test_entry_price_skips_missing_next_bar_without_using_buy_day_open(monkeypatch):
    qqq = make_ohlcv([400.0 + i for i in range(60)])
    # QLD 故意缺漏第 51 根（BUY 次日）
    qld_dates = qqq.index.delete(51)
    qld = make_ohlcv([80.0 + i * 2.0 for i in range(len(qld_dates))], dates=qld_dates)
    state = [-1] * 50 + [1] * 10
    ind = make_indicator_df(qqq.index, state, buy_indices=[50], at_val=450.0, rsi_val=60.0)
    monkeypatch.setattr(scanner, "compute_alphatrend", lambda _df, _cfg: ind)

    settings = _single_asset_settings("QLD", signal_symbol="QQQ")
    report = scan_portfolio_signals(settings, {"QLD": qld, "QQQ": qqq}, today=qqq.index[-1].date())
    st = report.statuses[0]

    # 必須取 BUY 日（index 50）之後第一個真實交易日（qqq.index[52]），絕不可 ffill BUY 當日開盤價
    assert st.entry_date == qqq.index[52].date()
    assert st.entry_price == pytest.approx(qld.loc[qqq.index[52], "Open"])


def test_short_series_with_nan_indicators_raises_value_error():
    df = make_ohlcv([100.0 + i for i in range(10)])
    settings = _single_asset_settings("GLD")
    with pytest.raises(ValueError):
        scan_portfolio_signals(settings, {"GLD": df}, today=df.index[-1].date())
