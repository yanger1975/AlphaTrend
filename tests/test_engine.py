"""AlphaTrend 回測引擎單元測試。"""

import numpy as np
import pandas as pd
import pytest

from src.alphatrend import (
    AlphaTrendBacktestEngine,
    AlphaTrendConfig,
    compute_alphatrend,
    format_metrics_summary,
)


def _make_wave_df(n_down0=25, n_up=45, n_down=45, n_up2=45, start="2023-01-01", freq="1D", spread=0.5):
    wave = np.concatenate(
        [
            np.linspace(130.0, 95.0, n_down0),
            np.linspace(96.0, 180.0, n_up),
            np.linspace(179.0, 95.0, n_down),
            np.linspace(96.0, 190.0, n_up2),
        ]
    )
    idx = pd.date_range(start=start, periods=len(wave), freq=freq)
    opens = np.roll(wave, 1)
    opens[0] = wave[0]
    return pd.DataFrame(
        {
            "Open": opens,
            "High": np.maximum(opens, wave) + spread,
            "Low": np.minimum(opens, wave) - spread,
            "Close": wave,
            "Volume": np.full(len(wave), 10000.0),
        },
        index=idx,
    )


def test_config_validation():
    with pytest.raises(ValueError):
        AlphaTrendConfig(coeff=0)
    with pytest.raises(ValueError):
        AlphaTrendConfig(ap=0)
    with pytest.raises(ValueError):
        AlphaTrendConfig(qty_percent=120)
    with pytest.raises(ValueError):
        AlphaTrendConfig(atr_stop_mult=0.5)


def test_next_bar_open_fill_and_long_only_execution():
    df = _make_wave_df()
    cfg = AlphaTrendConfig(ap=10, coeff=1.0, trade_dir="Long Only", commission_percent=0.05)
    ind = compute_alphatrend(df, cfg)
    first_buy_idx = int(np.flatnonzero(ind["orig_buy_trigger"].to_numpy())[0])

    result = AlphaTrendBacktestEngine(cfg).run(df)
    assert len(result.trades) >= 1

    first_trade = result.trades[0]
    assert first_trade.direction == "Long"
    # 嚴格於訊號確認後的「下一根開盤」成交
    assert first_trade.entry_time == df.index[first_buy_idx + 1]
    assert first_trade.entry_price == pytest.approx(df["Open"].iloc[first_buy_idx + 1])
    assert result.metrics["total_trades"] == len(result.trades)
    assert "AlphaTrend" in format_metrics_summary(result.metrics)


def test_both_direction_opens_long_and_short():
    df = _make_wave_df()
    cfg = AlphaTrendConfig(ap=10, coeff=1.0, trade_dir="Both")
    result = AlphaTrendBacktestEngine(cfg).run(df)

    dirs = {t.direction for t in result.trades}
    assert "Long" in dirs
    assert "Short" in dirs


def test_external_signal_source_uses_signal_df_triggers_and_trade_df_prices():
    sig_df = _make_wave_df()
    # 模擬 2x 標的價格不同但時間軸一致
    trade_df = sig_df.copy()
    trade_df[["Open", "High", "Low", "Close"]] = trade_df[["Open", "High", "Low", "Close"]] * 2.0

    cfg = AlphaTrendConfig(ap=10, coeff=1.0, trade_dir="Long Only")
    res_local = AlphaTrendBacktestEngine(cfg).run(sig_df)
    res_ext = AlphaTrendBacktestEngine(cfg).run(trade_df=trade_df, signal_df=sig_df)

    assert len(res_local.trades) == len(res_ext.trades)
    assert res_ext.trades[0].entry_time == res_local.trades[0].entry_time
    assert res_ext.trades[0].entry_price == pytest.approx(res_local.trades[0].entry_price * 2.0)


def test_atr_catastrophe_stop_triggers_intrabar():
    df = _make_wave_df(n_down0=25, n_up=50, n_down=20, n_up2=10, spread=0.5)
    # 在上升段持倉中製造單日劇烈下影線急殺（觸發 ATR 停損）
    crash_bar = 55
    df.iloc[crash_bar, df.columns.get_loc("Low")] = 50.0

    cfg = AlphaTrendConfig(
        ap=10,
        coeff=1.0,
        trade_dir="Long Only",
        use_atr_stop=True,
        atr_stop_mult=2.0,
    )
    result = AlphaTrendBacktestEngine(cfg).run(df)

    atr_exits = [t for t in result.trades if t.exit_comment == "ATR Stop"]
    assert len(atr_exits) >= 1
    assert result.metrics["atr_stop_count"] == len(atr_exits)


def test_htf_protection_blocks_entries_and_exits_on_flip():
    # 建立 45 天 × 4 小時 K 棒：前 25 天強漲（日線偏多）、後 20 天強跌（日線翻空）
    timestamps = []
    closes = []
    px = 100.0
    for d in range(45):
        day_base = pd.Timestamp("2024-01-01") + pd.Timedelta(days=d)
        step = 1.0 if d < 25 else -1.5
        for h in range(4):
            timestamps.append(day_base + pd.Timedelta(hours=10 + h))
            px = max(px + step, 10.0)
            closes.append(px)

    closes_arr = np.array(closes, dtype=float)
    opens_arr = np.roll(closes_arr, 1)
    opens_arr[0] = closes_arr[0]
    df_1h = pd.DataFrame(
        {
            "Open": opens_arr,
            "High": np.maximum(opens_arr, closes_arr) + 0.3,
            "Low": np.minimum(opens_arr, closes_arr) - 0.3,
            "Close": closes_arr,
            "Volume": 1000.0,
        },
        index=pd.DatetimeIndex(timestamps),
    )

    cfg = AlphaTrendConfig(
        ap=5,
        coeff=1.0,
        signal_mode="Price vs AlphaTrend",
        trade_dir="Long Only",
        use_htf_filter=True,
        htf_timeframe="D",
    )
    result = AlphaTrendBacktestEngine(cfg).run(df_1h)

    # 所有多單進場當下，其前一日 HTF 方向必為 +1
    htf_series = result.equity_curve["htf_dir"]
    for t in result.trades:
        sig_bar_loc = df_1h.index.get_loc(t.entry_time) - 1
        assert htf_series.iloc[sig_bar_loc] == 1

    # 下跌段應能觀察到 HTF 翻空（-1），且不會再在 HTF=-1 期間開新多單
    assert (htf_series == -1).any()


def test_date_range_filter_closes_position_after_end_date():
    df = _make_wave_df(n_down0=25, n_up=60, n_down=20, n_up2=20, start="2023-01-01")
    end_dt = df.index[55].strftime("%Y-%m-%d")
    cfg = AlphaTrendConfig(ap=10, coeff=1.0, start_date="2023-01-01", end_date=end_dt)

    result = AlphaTrendBacktestEngine(cfg).run(df)
    assert any(t.exit_comment == "Date Range End" for t in result.trades)
    assert result.equity_curve["position_size"].iloc[-1] == 0.0
