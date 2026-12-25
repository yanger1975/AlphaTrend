"""tests/alphatrend/test_portfolio.py — 多資產 AlphaTrend 投資組合引擎單元測試。"""

import numpy as np
import pandas as pd
import pytest

from src.alphatrend import (
    AlphaTrendConfig,
    AlphaTrendPortfolioEngine,
    AssetSpec,
    PortfolioConfig,
)


def _make_ohlcv(prices: np.ndarray, start: str = "2020-01-01") -> pd.DataFrame:
    idx = pd.bdate_range(start, periods=len(prices))
    close = prices.astype(float)
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    high = np.maximum(open_, close) * 1.01
    low = np.minimum(open_, close) * 0.99
    return pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": 100000.0},
        index=idx,
    )


def test_priority_rotation_switches_to_fallback_and_cash():
    # A: 先小跌暖機 -> 大漲轉多 -> 後半段大跌翻空；B: 先小跌暖機 -> 穩定上漲轉多；CASH: 穩定緩漲
    t_down = np.arange(20, dtype=float)
    a_px = np.concatenate([
        100.0 * (0.992 ** t_down),
        100.0 * (0.992 ** 19) * (1.012 ** np.arange(1, 51)),
        100.0 * (0.992 ** 19) * (1.012 ** 50) * (0.985 ** np.arange(1, 51)),
    ])
    b_px = np.concatenate([
        100.0 * (0.995 ** t_down),
        100.0 * (0.995 ** 19) * (1.006 ** np.arange(1, 101)),
    ])
    cash_px = 100.0 * (1.0002 ** np.arange(len(a_px), dtype=float))

    price_map = {
        "A": _make_ohlcv(a_px),
        "B": _make_ohlcv(b_px),
        "CASH": _make_ohlcv(cash_px),
    }

    cfg = PortfolioConfig(
        assets=[AssetSpec("A"), AssetSpec("B")],
        mode="priority",
        cash_symbol="CASH",
        at_config=AlphaTrendConfig(ap=10, coeff=1.0, no_volume_data=True),
        initial_capital=100000.0,
        qty_percent=95.0,
        commission_percent=0.05,
    )
    res = AlphaTrendPortfolioEngine(cfg).run(price_map)

    assert res.metrics["final_equity"] > 100000.0
    assert res.metrics["switch_count"] >= 2
    assert "A" in res.allocation_pcts
    assert "B" in res.allocation_pcts
    assert res.metrics["intrabar_mdd_pct"] >= res.metrics["close_mdd_pct"]
    assert res.correlation_matrix.shape == (3, 3)


def test_fixed_weight_sleeves_reduces_mdd_vs_single_volatile_asset():
    n = 120
    t = np.arange(n, dtype=float)
    # A 有明顯波段震盪，B 低相關穩定走升
    a_px = 100.0 * np.exp(0.002 * t + 0.15 * np.sin(t / 8.0))
    b_px = 100.0 * np.exp(0.002 * t - 0.10 * np.sin(t / 8.0))
    cash_px = 100.0 * (1.0001 ** t)

    price_map = {
        "A": _make_ohlcv(a_px),
        "B": _make_ohlcv(b_px),
        "CASH": _make_ohlcv(cash_px),
    }
    at_cfg = AlphaTrendConfig(ap=10, coeff=1.0, no_volume_data=True)

    res_single = AlphaTrendPortfolioEngine(
        PortfolioConfig(assets=[AssetSpec("A", weight=1.0)], mode="fixed_weight", cash_symbol="CASH", at_config=at_cfg)
    ).run(price_map)

    res_blend = AlphaTrendPortfolioEngine(
        PortfolioConfig(
            assets=[AssetSpec("A", weight=0.5), AssetSpec("B", weight=0.5)],
            mode="fixed_weight",
            cash_symbol="CASH",
            at_config=at_cfg,
        )
    ).run(price_map)

    assert res_blend.metrics["intrabar_mdd_pct"] < res_single.metrics["intrabar_mdd_pct"]
    assert pytest.approx(sum(res_blend.allocation_pcts.values()), abs=0.2) == 100.0


def test_fixed_weight_rebalancing_quarterly_and_yearly():
    # 跨 2 年資料（約 520 個交易日），驗證 None / Q / Y 再平衡次數與資產守恆
    n = 520
    t = np.arange(n, dtype=float)
    a_px = 100.0 * (1.0025 ** t)  # 強勢上漲，會造成權重漂移
    b_px = 100.0 * (1.0005 ** t)
    cash_px = 100.0 * (1.0001 ** t)

    price_map = {
        "A": _make_ohlcv(a_px, start="2020-01-02"),
        "B": _make_ohlcv(b_px, start="2020-01-02"),
        "CASH": _make_ohlcv(cash_px, start="2020-01-02"),
    }
    at_cfg = AlphaTrendConfig(ap=10, coeff=1.0, no_volume_data=True)

    res_none = AlphaTrendPortfolioEngine(
        PortfolioConfig(
            assets=[AssetSpec("A", weight=0.5), AssetSpec("B", weight=0.5)],
            mode="fixed_weight",
            cash_symbol="CASH",
            at_config=at_cfg,
            rebalance_freq=None,
        )
    ).run(price_map)

    res_q = AlphaTrendPortfolioEngine(
        PortfolioConfig(
            assets=[AssetSpec("A", weight=0.5), AssetSpec("B", weight=0.5)],
            mode="fixed_weight",
            cash_symbol="CASH",
            at_config=at_cfg,
            rebalance_freq="Q",
        )
    ).run(price_map)

    res_y = AlphaTrendPortfolioEngine(
        PortfolioConfig(
            assets=[AssetSpec("A", weight=0.5), AssetSpec("B", weight=0.5)],
            mode="fixed_weight",
            cash_symbol="CASH",
            at_config=at_cfg,
            rebalance_freq="Y",
        )
    ).run(price_map)

    assert res_none.metrics["rebalance_count"] == 0
    assert res_y.metrics["rebalance_count"] >= 1
    assert res_q.metrics["rebalance_count"] > res_y.metrics["rebalance_count"]
    assert res_q.metrics["final_equity"] > 100000.0
    assert res_y.metrics["final_equity"] > 100000.0


def test_portfolio_config_validation():
    with pytest.raises(ValueError):
        PortfolioConfig(assets=[], mode="priority")
    with pytest.raises(ValueError):
        PortfolioConfig(assets=[AssetSpec("A", weight=0.0)], mode="fixed_weight")
    with pytest.raises(ValueError):
        PortfolioConfig(assets=[AssetSpec("A", weight=1.0)], mode="fixed_weight", rebalance_freq="W")
