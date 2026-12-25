"""AlphaTrend 指標與無重繪 HTF 計算單元測試。"""

import numpy as np
import pandas as pd
import pytest

from src.alphatrend.config import AlphaTrendConfig
from src.alphatrend.indicators import (
    compute_alphatrend,
    compute_htf_direction,
    compute_mfi,
    compute_sma_atr,
    compute_wilder_rsi,
)


def _make_ohlcv(closes, start="2024-01-01", freq="1D", spread=1.0, volume=1000.0):
    idx = pd.date_range(start=start, periods=len(closes), freq=freq)
    closes = np.asarray(closes, dtype=float)
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    highs = np.maximum(opens, closes) + spread
    lows = np.minimum(opens, closes) - spread
    return pd.DataFrame(
        {
            "Open": opens,
            "High": highs,
            "Low": lows,
            "Close": closes,
            "Volume": np.full(len(closes), volume, dtype=float),
        },
        index=idx,
    )


def test_wilder_rsi_monotonic_up_and_down():
    up_s = pd.Series(np.linspace(100.0, 150.0, 30))
    rsi_up = compute_wilder_rsi(up_s, 14)
    assert np.isnan(rsi_up.iloc[13])
    assert rsi_up.iloc[14] == pytest.approx(100.0)
    assert rsi_up.iloc[-1] == pytest.approx(100.0)

    down_s = pd.Series(np.linspace(150.0, 100.0, 30))
    rsi_down = compute_wilder_rsi(down_s, 14)
    assert rsi_down.iloc[14] == pytest.approx(0.0)
    assert rsi_down.iloc[-1] == pytest.approx(0.0)


def test_mfi_requires_volume_and_tracks_direction():
    df = _make_ohlcv(np.linspace(100.0, 140.0, 25))
    mfi = compute_mfi(df, 14)
    assert np.isnan(mfi.iloc[13])
    assert mfi.iloc[14] == pytest.approx(100.0)


def test_alphatrend_bull_ratchet_never_decreases():
    # 持續上漲時 RSI >= 50，AlphaTrend 應呈單調不遞減（ratchet）
    closes = np.linspace(100.0, 200.0, 60)
    df = _make_ohlcv(closes, spread=0.5)
    cfg = AlphaTrendConfig(ap=14, coeff=1.0, no_volume_data=True)
    ind = compute_alphatrend(df, cfg)

    valid_at = ind["alpha_trend"].dropna()
    assert len(valid_at) == len(df) - 14
    diffs = valid_at.diff().dropna()
    assert (diffs >= -1e-12).all()
    assert bool(ind["is_trend_up"].iloc[-1]) is True


def test_alphatrend_triggers_alternate_buy_and_sell():
    # 先漲後跌再漲，確認 Original Cross 買賣訊號嚴格交替（不會連續出現兩個 BUY）
    wave = np.concatenate(
        [
            np.linspace(100, 160, 40),
            np.linspace(159, 90, 40),
            np.linspace(91, 170, 40),
        ]
    )
    df = _make_ohlcv(wave, spread=0.5)
    cfg = AlphaTrendConfig(ap=10, coeff=1.0, no_volume_data=True)
    ind = compute_alphatrend(df, cfg)

    events = []
    for buy, sell in zip(ind["orig_buy_trigger"], ind["orig_sell_trigger"]):
        if buy:
            events.append("BUY")
        if sell:
            events.append("SELL")

    assert len(events) >= 2
    for prev_ev, cur_ev in zip(events[:-1], events[1:]):
        assert prev_ev != cur_ev


def test_htf_direction_is_strictly_non_repainting():
    # 建立 40 天 × 6 小時 K 棒：前 12 天先小跌、第 12~39 天強漲（產生日線 Original Cross 多頭訊號）
    # 最後一天盤中暴跌不應改變「最後一天盤中」所看到的 HTF 方向（因為必須只讀前一天已收盤日線）
    days = 40
    bars_per_day = 6
    timestamps = []
    closes = []
    px = 120.0
    for d in range(days):
        base_day = pd.Timestamp("2024-01-01") + pd.Timedelta(days=d)
        step = -0.4 if d < 12 else 0.6
        for h in range(bars_per_day):
            timestamps.append(base_day + pd.Timedelta(hours=9 + h))
            px += step
            closes.append(px)

    df_a = pd.DataFrame(
        {
            "Open": closes,
            "High": np.array(closes) + 0.3,
            "Low": np.array(closes) - 0.3,
            "Close": closes,
            "Volume": 1000.0,
        },
        index=pd.DatetimeIndex(timestamps),
    )

    df_b = df_a.copy()
    # 刻意篡改最後一天盤中最後 3 根小時線成極端崩跌
    df_b.iloc[-3:, df_b.columns.get_loc("Close")] = 10.0
    df_b.iloc[-3:, df_b.columns.get_loc("Low")] = 9.0

    cfg = AlphaTrendConfig(ap=5, coeff=1.0, use_htf_filter=True, htf_timeframe="D")
    htf_a = compute_htf_direction(df_a, df_a.index, cfg)
    htf_b = compute_htf_direction(df_b, df_b.index, cfg)

    # 最後一天的所有盤中小時線，兩個版本的 HTF 狀態必須完全一致（無未來函數、無重繪）
    pd.testing.assert_series_equal(htf_a, htf_b)
    assert htf_a.iloc[-1] == 1


def test_sma_atr_matches_expected_window():
    df = _make_ohlcv([100.0] * 20, spread=2.0)
    atr = compute_sma_atr(df, 5)
    assert np.isnan(atr.iloc[4])
    assert atr.iloc[5] == pytest.approx(4.0)
