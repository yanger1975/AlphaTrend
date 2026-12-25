"""AlphaTrend 策略設定模組（對應 docs/AlphaTrend/AlphaTrend_Strategy.pine）。"""

from dataclasses import dataclass
from typing import Literal, Optional

SignalMode = Literal["Original Cross", "Price vs AlphaTrend"]
TradeDirection = Literal["Long Only", "Both", "Short Only"]
PriceSource = Literal["close", "open", "high", "low", "hl2", "hlc3", "ohlc4"]


@dataclass
class AlphaTrendConfig:
    """AlphaTrend 策略與回測執行設定。"""

    # AlphaTrend Core
    coeff: float = 1.0
    ap: int = 14
    src: PriceSource = "close"
    no_volume_data: bool = True

    # Strategy Controls
    signal_mode: SignalMode = "Original Cross"
    trade_dir: TradeDirection = "Long Only"
    start_date: Optional[str] = None
    end_date: Optional[str] = None

    # HTF Trend Protection (Optional)
    use_htf_filter: bool = False
    htf_timeframe: str = "D"

    # Catastrophe Stop (Optional)
    use_atr_stop: bool = False
    atr_stop_mult: float = 3.5

    # Execution & Accounting (預設對齊 TradingView Strategy Tester)
    initial_capital: float = 100000.0
    qty_percent: float = 95.0
    commission_percent: float = 0.05
    slippage: float = 0.0

    def __post_init__(self) -> None:
        if self.coeff <= 0:
            raise ValueError("coeff 必須大於 0")
        if self.ap < 1:
            raise ValueError("ap 必須大於等於 1")
        if self.src not in ("close", "open", "high", "low", "hl2", "hlc3", "ohlc4"):
            raise ValueError(f"不支援的價格來源: {self.src}")
        if self.signal_mode not in ("Original Cross", "Price vs AlphaTrend"):
            raise ValueError(f"不支援的 signal_mode: {self.signal_mode}")
        if self.trade_dir not in ("Long Only", "Both", "Short Only"):
            raise ValueError(f"不支援的 trade_dir: {self.trade_dir}")
        if self.atr_stop_mult < 1.0:
            raise ValueError("atr_stop_mult 必須大於等於 1.0")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital 必須大於 0")
        if not (0 < self.qty_percent <= 100):
            raise ValueError("qty_percent 必須介於 (0, 100]")
        if self.commission_percent < 0:
            raise ValueError("commission_percent 不可為負數")
        if self.slippage < 0:
            raise ValueError("slippage 不可為負數")

    @property
    def allow_long(self) -> bool:
        return self.trade_dir in ("Long Only", "Both")

    @property
    def allow_short(self) -> bool:
        return self.trade_dir in ("Short Only", "Both")
