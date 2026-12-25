"""AlphaTrend 回測交易紀錄與績效指標計算模組。"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional
import numpy as np
import pandas as pd

from src.alphatrend.config import AlphaTrendConfig


@dataclass
class TradeRecord:
    """單筆已平倉交易紀錄。"""

    trade_id: int
    direction: str  # "Long" or "Short"
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    shares: float
    gross_pnl: float
    commission: float
    net_pnl: float
    return_pct: float
    mae_pct: float  # 持倉期間最大不利偏移 %（正值代表浮虧幅度）
    holding_bars: int
    entry_comment: str = ""
    exit_comment: str = ""


@dataclass
class BacktestResult:
    """完整回測結果封裝。"""

    config: AlphaTrendConfig
    equity_curve: pd.DataFrame
    trades: List[TradeRecord] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)

    def trades_df(self) -> pd.DataFrame:
        """將交易紀錄轉換為 DataFrame。"""
        if not self.trades:
            return pd.DataFrame(
                columns=[
                    "trade_id",
                    "direction",
                    "entry_time",
                    "exit_time",
                    "entry_price",
                    "exit_price",
                    "shares",
                    "gross_pnl",
                    "commission",
                    "net_pnl",
                    "return_pct",
                    "mae_pct",
                    "holding_bars",
                    "entry_comment",
                    "exit_comment",
                ]
            )
        return pd.DataFrame([t.__dict__ for t in self.trades])


def compute_metrics(
    equity_curve: pd.DataFrame,
    trades: List[TradeRecord],
    initial_capital: float,
    total_commission: float,
) -> Dict[str, float]:
    """計算對齊 TradingView Strategy Tester 的核心績效指標。"""
    if equity_curve.empty:
        return {}

    close_eq = equity_curve["equity"].astype(float)
    intrabar_low_eq = equity_curve["intrabar_low_equity"].astype(float)
    prices = equity_curve["close"].astype(float)

    final_equity = float(close_eq.iloc[-1])
    total_return_pct = (final_equity / initial_capital - 1.0) * 100.0

    # 年化報酬 CAGR（以實際日曆年計算）
    elapsed_days = (equity_curve.index[-1] - equity_curve.index[0]).total_seconds() / 86400.0
    years = elapsed_days / 365.25 if elapsed_days > 0 else 0.0
    if years > 0 and final_equity > 0:
        cagr_pct = ((final_equity / initial_capital) ** (1.0 / years) - 1.0) * 100.0
    else:
        cagr_pct = 0.0

    # 同期間 Buy & Hold 報酬
    bh_return_pct = (float(prices.iloc[-1]) / float(prices.iloc[0]) - 1.0) * 100.0 if float(prices.iloc[0]) > 0 else 0.0

    # 收盤最大回撤（Close MDD）與盤中最大回撤（Intrabar MDD）
    running_peak = close_eq.cummax()
    close_dd = (close_eq / running_peak - 1.0) * 100.0
    close_mdd_pct = abs(float(close_dd.min())) if not close_dd.empty else 0.0

    intrabar_dd = (intrabar_low_eq / running_peak - 1.0) * 100.0
    intrabar_mdd_pct = abs(float(intrabar_dd.min())) if not intrabar_dd.empty else 0.0

    # 在場時間比例
    in_market_pct = float((equity_curve["position_size"] != 0).mean() * 100.0)

    # Sortino Ratio（以日報酬為基準；若為日內資料則先取每日收盤權益）
    daily_eq = close_eq.resample("1D").last().dropna()
    daily_ret = daily_eq.pct_change().dropna()
    if len(daily_ret) > 1:
        downside = daily_ret[daily_ret < 0.0]
        downside_std = float(np.sqrt(np.mean(downside**2))) if len(downside) > 0 else 0.0
        sortino = (float(daily_ret.mean()) / downside_std * np.sqrt(252.0)) if downside_std > 0 else 0.0
    else:
        sortino = 0.0

    # 交易統計
    total_trades = len(trades)
    winners = [t for t in trades if t.net_pnl > 0]
    losers = [t for t in trades if t.net_pnl <= 0]

    gross_profit = float(sum(t.net_pnl for t in winners))
    gross_loss = abs(float(sum(t.net_pnl for t in losers)))
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0.0)

    win_rate_pct = (len(winners) / total_trades * 100.0) if total_trades > 0 else 0.0
    avg_win = (gross_profit / len(winners)) if winners else 0.0
    avg_loss = (gross_loss / len(losers)) if losers else 0.0
    payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else (float("inf") if avg_win > 0 else 0.0)

    avg_holding_bars = float(np.mean([t.holding_bars for t in trades])) if trades else 0.0
    avg_win_bars = float(np.mean([t.holding_bars for t in winners])) if winners else 0.0
    avg_loss_bars = float(np.mean([t.holding_bars for t in losers])) if losers else 0.0

    max_single_win_pct_of_gross = (
        (max(t.net_pnl for t in winners) / gross_profit * 100.0) if (winners and gross_profit > 0) else 0.0
    )
    max_single_loss_pct = min((t.return_pct for t in trades), default=0.0)
    atr_stop_count = sum(1 for t in trades if t.exit_comment == "ATR Stop")
    htf_exit_count = sum(1 for t in trades if t.exit_comment == "HTF Exit")

    return {
        "years": round(years, 2),
        "initial_capital": round(initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "total_return_pct": round(total_return_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "buy_and_hold_return_pct": round(bh_return_pct, 2),
        "close_mdd_pct": round(close_mdd_pct, 2),
        "intrabar_mdd_pct": round(intrabar_mdd_pct, 2),
        "profit_factor": round(profit_factor, 3) if np.isfinite(profit_factor) else profit_factor,
        "win_rate_pct": round(win_rate_pct, 2),
        "payoff_ratio": round(payoff_ratio, 2) if np.isfinite(payoff_ratio) else payoff_ratio,
        "total_trades": total_trades,
        "avg_holding_bars": round(avg_holding_bars, 1),
        "avg_win_bars": round(avg_win_bars, 1),
        "avg_loss_bars": round(avg_loss_bars, 1),
        "max_single_win_pct_of_gross": round(max_single_win_pct_of_gross, 2),
        "max_single_loss_pct": round(max_single_loss_pct, 2),
        "sortino_ratio": round(sortino, 3),
        "total_commission": round(total_commission, 2),
        "in_market_pct": round(in_market_pct, 2),
        "atr_stop_count": atr_stop_count,
        "htf_exit_count": htf_exit_count,
    }


def format_metrics_summary(metrics: Dict[str, float], title: str = "AlphaTrend 回測績效摘要") -> str:
    """將績效指標格式化為易讀文字報表。"""
    if not metrics:
        return f"=== {title} ===\n（無可用回測資料）"

    lines = [
        f"=== {title} ===",
        f"回測年數:           {metrics['years']:.2f} 年",
        f"初始資金 / 最終權益: {metrics['initial_capital']:,.2f} -> {metrics['final_equity']:,.2f}",
        f"策略總報酬 / CAGR:  {metrics['total_return_pct']:+.2f}% / {metrics['cagr_pct']:+.2f}%",
        f"同期間 Buy & Hold:  {metrics['buy_and_hold_return_pct']:+.2f}%",
        f"最大回撤 (收盤/盤中): {metrics['close_mdd_pct']:.2f}% / {metrics['intrabar_mdd_pct']:.2f}%",
        f"Profit Factor:      {metrics['profit_factor']}",
        f"勝率 / 賺賠比:      {metrics['win_rate_pct']:.2f}% / {metrics['payoff_ratio']}",
        f"總交易次數:         {metrics['total_trades']} 筆 (平均持倉 {metrics['avg_holding_bars']} 根; 贏 {metrics['avg_win_bars']} / 輸 {metrics['avg_loss_bars']})",
        f"單筆最大虧損 %:     {metrics['max_single_loss_pct']:.2f}%",
        f"最大單筆佔毛利比:   {metrics['max_single_win_pct_of_gross']:.2f}%",
        f"Sortino Ratio:      {metrics['sortino_ratio']:.3f}",
        f"在場時間比例:       {metrics['in_market_pct']:.2f}%",
        f"手續費總支出:       {metrics['total_commission']:,.2f}",
        f"ATR 停損 / HTF 平倉: {metrics['atr_stop_count']} 次 / {metrics['htf_exit_count']} 次",
    ]
    return "\n".join(lines)
