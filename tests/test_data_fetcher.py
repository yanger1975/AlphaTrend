"""測試獨立 yfinance 調整後價格抓取模組。"""

import inspect
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

import src.alphatrend.data_fetcher as data_fetcher
from src.alphatrend.data_fetcher import fetch_adjusted_ohlcv


def test_fetch_flattens_multiindex_dedups_and_sorts(monkeypatch):
    dates = pd.to_datetime(["2026-01-05", "2026-01-02", "2026-01-05", "2026-01-06"])
    cols = pd.MultiIndex.from_tuples(
        [
            ("Open", "QQQ"),
            ("High", "QQQ"),
            ("Low", "QQQ"),
            ("Close", "QQQ"),
            ("Volume", "QQQ"),
        ]
    )
    raw = pd.DataFrame(
        [
            [102.0, 104.0, 101.0, 103.0, 1000.0],
            [100.0, 101.0, 99.0, 100.5, 900.0],
            [102.5, 104.5, 101.5, 103.5, 1100.0],
            [np.nan, 105.0, 102.0, 104.0, 1200.0],
        ],
        index=dates,
        columns=cols,
    )

    monkeypatch.setattr(data_fetcher.yf, "download", lambda *a, **k: raw)
    df = fetch_adjusted_ohlcv("QQQ")

    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert df.index.is_monotonic_increasing
    assert not df.index.has_duplicates
    assert not df[["Open", "High", "Low", "Close"]].isna().any().any()
    assert len(df) == 2


def test_fetch_passes_auto_adjust_true_and_default_lookback_1825(monkeypatch):
    sig = inspect.signature(fetch_adjusted_ohlcv)
    assert sig.parameters["lookback_days"].default == 1825

    captured = {}

    def fake_download(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        idx = pd.to_datetime(["2026-01-02", "2026-01-05"])
        return pd.DataFrame(
            {
                "Open": [100.0, 101.0],
                "High": [102.0, 103.0],
                "Low": [99.0, 100.0],
                "Close": [101.0, 102.0],
                "Volume": [1000.0, 1200.0],
            },
            index=idx,
        )

    monkeypatch.setattr(data_fetcher.yf, "download", fake_download)
    fetch_adjusted_ohlcv("QQQ")
    assert captured["kwargs"]["auto_adjust"] is True
    assert captured["kwargs"].get("end") is None

    fetch_adjusted_ohlcv("QQQ", end_date="2026-01-05")
    assert captured["kwargs"]["end"] == "2026-01-06"
    start_dt = datetime.strptime(captured["kwargs"]["start"], "%Y-%m-%d")
    end_dt = datetime.strptime("2026-01-05", "%Y-%m-%d")
    assert (end_dt - start_dt).days == 1825


def test_fetch_empty_raises_value_error(monkeypatch):
    monkeypatch.setattr(data_fetcher.yf, "download", lambda *a, **k: pd.DataFrame())
    with pytest.raises(ValueError):
        fetch_adjusted_ohlcv("INVALID_SYM")


def _make_price_df(dates, base: float = 100.0) -> pd.DataFrame:
    idx = pd.to_datetime(dates)
    closes = [base + i for i in range(len(idx))]
    return pd.DataFrame(
        {
            "Open": closes,
            "High": [c + 1.0 for c in closes],
            "Low": [c - 1.0 for c in closes],
            "Close": closes,
            "Volume": [1000.0] * len(idx),
        },
        index=idx,
    )


def test_fetch_writes_and_reuses_local_cache_incrementally(tmp_path, monkeypatch):
    calls = []
    initial_df = _make_price_df(["2026-01-02", "2026-01-05", "2026-01-06"], base=100.0)
    inc_df = _make_price_df(["2026-01-05", "2026-01-06", "2026-01-07"], base=101.0)

    def fake_download(symbol, **kwargs):
        calls.append(kwargs)
        return initial_df if len(calls) == 1 else inc_df

    monkeypatch.setattr(data_fetcher.yf, "download", fake_download)

    first = fetch_adjusted_ohlcv("QQQ", end_date="2026-01-06", cache_dir=tmp_path)
    cache_file = tmp_path / "QQQ.csv"
    assert cache_file.exists()
    assert len(first) == 3

    second = fetch_adjusted_ohlcv("QQQ", end_date="2026-01-07", cache_dir=tmp_path)
    assert len(calls) == 2
    # 第二次僅抓取重疊視窗（2026-01-06 往前 5 天 = 2026-01-01），非完整 1825 天
    assert calls[1]["start"] == "2026-01-01"
    assert len(second) == 4
    assert second.index[-1] == pd.Timestamp("2026-01-07")
    assert second["Close"].iloc[-1] == pytest.approx(103.0)


def test_fetch_cache_auto_refreshes_on_dividend_adjustment_drift(tmp_path, monkeypatch):
    calls = []
    initial_df = _make_price_df(["2026-01-02", "2026-01-05", "2026-01-06"], base=100.0)
    # 模擬除息後 Yahoo 溯及調整歷史價格（下跌 2%）
    drifted_inc = _make_price_df(["2026-01-05", "2026-01-06", "2026-01-07"], base=98.0)
    full_refreshed = _make_price_df(["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"], base=97.0)

    def fake_download(symbol, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return initial_df
        if len(calls) == 2:
            return drifted_inc
        return full_refreshed

    monkeypatch.setattr(data_fetcher.yf, "download", fake_download)

    fetch_adjusted_ohlcv("SCHD", end_date="2026-01-06", cache_dir=tmp_path)
    updated = fetch_adjusted_ohlcv("SCHD", end_date="2026-01-07", cache_dir=tmp_path)

    # 偵測到溯及調整後自動觸發第 3 次完整重抓，確保全序列價格一致
    assert len(calls) == 3
    assert updated["Close"].iloc[0] == pytest.approx(97.0)
    assert len(updated) == 4


def test_fetch_cache_returns_cached_when_incremental_is_empty(tmp_path, monkeypatch):
    initial_df = _make_price_df(["2026-01-02", "2026-01-05"], base=100.0)
    call_count = {"n": 0}

    def fake_download(symbol, **kwargs):
        call_count["n"] += 1
        return initial_df if call_count["n"] == 1 else pd.DataFrame()

    monkeypatch.setattr(data_fetcher.yf, "download", fake_download)

    fetch_adjusted_ohlcv("GLD", end_date="2026-01-05", cache_dir=tmp_path)
    result = fetch_adjusted_ohlcv("GLD", end_date="2026-01-06", cache_dir=tmp_path)
    assert len(result) == 2
    assert result.index[-1] == pd.Timestamp("2026-01-05")
