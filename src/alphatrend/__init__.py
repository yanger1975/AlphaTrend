"""AlphaTrend 獨立策略回測模組（與 src/dca 完全分離）。"""

from src.alphatrend.config import AlphaTrendConfig
from src.alphatrend.engine import AlphaTrendBacktestEngine
from src.alphatrend.indicators import (
    compute_alphatrend,
    compute_htf_direction,
    compute_mfi,
    compute_sma_atr,
    compute_true_range,
    compute_wilder_rsi,
)
from src.alphatrend.metrics import BacktestResult, TradeRecord, compute_metrics, format_metrics_summary
from src.alphatrend.portfolio import (
    AlphaTrendPortfolioEngine,
    AssetSpec,
    PortfolioConfig,
    PortfolioResult,
)

__all__ = [
    "AlphaTrendConfig",
    "AlphaTrendBacktestEngine",
    "AlphaTrendPortfolioEngine",
    "AssetSpec",
    "BacktestResult",
    "PortfolioConfig",
    "PortfolioResult",
    "TradeRecord",
    "compute_alphatrend",
    "compute_htf_direction",
    "compute_mfi",
    "compute_sma_atr",
    "compute_true_range",
    "compute_wilder_rsi",
    "compute_metrics",
    "format_metrics_summary",
]
