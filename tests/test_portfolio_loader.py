"""測試 config/portfolio.json 載入與驗證邏輯。"""

import json
from pathlib import Path

import pytest

from src.alphatrend.portfolio_loader import load_portfolio_settings

ROOT = Path(__file__).resolve().parents[1]


def _write(tmp_path: Path, assets, **extra) -> Path:
    data = {
        "portfolio_name": "測試組合",
        "cash_symbol": "BOXX",
        "rebalance_freq": "Q",
        "assets": assets,
        **extra,
    }
    p = tmp_path / "portfolio.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def test_load_default_portfolio_json():
    settings = load_portfolio_settings(ROOT / "config" / "portfolio.json")
    assert settings.cash_symbol == "BOXX"
    assert settings.rebalance_freq == "Q"
    assert [a.symbol for a in settings.assets] == ["QLD", "GLD", "DIVB"]
    assert settings.assets[0].signal_symbol == "QQQ"
    assert settings.assets[1].signal_symbol is None
    assert settings.assets[2].signal_symbol is None
    assert sum(a.weight for a in settings.assets) == pytest.approx(1.0)
    assert (
        settings.at_config.ap,
        settings.at_config.coeff,
        settings.at_config.src,
        settings.at_config.no_volume_data,
        settings.at_config.signal_mode,
        settings.at_config.trade_dir,
    ) == (14, 1.0, "close", True, "Original Cross", "Long Only")


def test_load_normalizes_weights_and_missing_signal_symbol(tmp_path: Path):
    path = _write(
        tmp_path,
        [{"symbol": "A", "weight": 0.4}, {"symbol": "B", "weight": 0.4}],
    )
    settings = load_portfolio_settings(path)
    assert [a.weight for a in settings.assets] == pytest.approx([0.5, 0.5])
    assert all(a.signal_symbol is None for a in settings.assets)
    assert [a.label for a in settings.assets] == ["A", "B"]
    assert settings.at_config.ap == 14
    assert settings.at_config.coeff == 1.0


@pytest.mark.parametrize(
    "assets",
    [
        [],
        [{"symbol": "A", "weight": 0}],
        [{"symbol": "A", "weight": -1}, {"symbol": "B", "weight": 2}],
    ],
)
def test_load_rejects_empty_assets_or_non_positive_weights(tmp_path: Path, assets):
    path = _write(tmp_path, assets)
    with pytest.raises(ValueError):
        load_portfolio_settings(path)


@pytest.mark.parametrize("raw_weight", ["NaN", "Infinity", "-Infinity"])
def test_load_rejects_non_finite_weights(tmp_path: Path, raw_weight: str):
    p = tmp_path / "nan.json"
    p.write_text(
        '{"assets": [{"symbol": "A", "weight": ' + raw_weight + '}]}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_portfolio_settings(p)


def test_load_rejects_deviating_at_config(tmp_path: Path):
    path = _write(
        tmp_path,
        [{"symbol": "A", "weight": 1.0}],
        at_config={"signal_mode": "Price vs AlphaTrend"},
    )
    with pytest.raises(ValueError):
        load_portfolio_settings(path)
