"""投資組合外置設定檔（config/portfolio.json）載入與驗證模組。"""

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import List, Optional, Union

from src.alphatrend.config import AlphaTrendConfig


@dataclass(frozen=True)
class AssetItem:
    """單一配置標的設定。"""

    symbol: str
    signal_symbol: Optional[str]
    weight: float
    label: str


@dataclass(frozen=True)
class PortfolioSettings:
    """完整投資組合設定。"""

    portfolio_name: str
    cash_symbol: str
    rebalance_freq: Optional[str]
    at_config: AlphaTrendConfig
    assets: List[AssetItem]


def _build_default_at_config(raw: Optional[dict]) -> AlphaTrendConfig:
    """建立並鎖定預設基準之 AlphaTrendConfig，拒絕偏離零參數耦合規範之覆寫。"""
    cfg = raw or {}
    built = AlphaTrendConfig(
        ap=int(cfg.get("ap", 14)),
        coeff=float(cfg.get("coeff", 1.0)),
        src=cfg.get("src", "close"),
        no_volume_data=bool(cfg.get("no_volume_data", True)),
        signal_mode=cfg.get("signal_mode", "Original Cross"),
        trade_dir=cfg.get("trade_dir", "Long Only"),
    )
    if (
        built.ap != 14
        or built.coeff != 1.0
        or built.src != "close"
        or built.no_volume_data is not True
        or built.signal_mode != "Original Cross"
        or built.trade_dir != "Long Only"
    ):
        raise ValueError(
            "at_config 必須維持零參數耦合鎖定基準："
            "AP=14, coeff=1.0, src='close', no_volume_data=True, "
            "signal_mode='Original Cross', trade_dir='Long Only'"
        )
    return built


def load_portfolio_settings(path: Union[str, Path]) -> PortfolioSettings:
    """讀取並驗證投資組合 JSON 設定檔，自動正規化總和不為 1 的正權重。"""
    file_path = Path(path)
    data = json.loads(file_path.read_text(encoding="utf-8"))

    raw_assets = data.get("assets")
    if not isinstance(raw_assets, list) or len(raw_assets) == 0:
        raise ValueError("portfolio.json 的 assets 不可為空")

    parsed: List[tuple[str, Optional[str], float, str]] = []
    for item in raw_assets:
        symbol = str(item.get("symbol", "")).strip()
        if not symbol:
            raise ValueError("assets 中存在空白的 symbol")
        raw_sig = item.get("signal_symbol")
        signal_symbol = str(raw_sig).strip() if raw_sig not in (None, "") else None
        weight = float(item.get("weight", 0.0))
        if not math.isfinite(weight) or weight <= 0.0:
            raise ValueError(f"標的 {symbol} 的權重必須為有限且大於 0 的數值，收到: {weight}")
        default_label = f"{symbol}(By{signal_symbol})" if signal_symbol else symbol
        label = str(item.get("label") or default_label).strip()
        parsed.append((symbol, signal_symbol, weight, label))

    total_weight = sum(w for _, _, w, _ in parsed)
    if total_weight <= 0.0:
        raise ValueError("所有標的權重總和必須大於 0")

    assets = [
        AssetItem(
            symbol=sym,
            signal_symbol=sig,
            weight=w / total_weight,
            label=lbl,
        )
        for sym, sig, w, lbl in parsed
    ]

    rebalance_raw = data.get("rebalance_freq")
    rebalance_freq = str(rebalance_raw).strip() if rebalance_raw not in (None, "") else None

    return PortfolioSettings(
        portfolio_name=str(data.get("portfolio_name", "AlphaTrend 投資組合")).strip(),
        cash_symbol=str(data.get("cash_symbol", "BOXX")).strip(),
        rebalance_freq=rebalance_freq,
        at_config=_build_default_at_config(data.get("at_config")),
        assets=assets,
    )
