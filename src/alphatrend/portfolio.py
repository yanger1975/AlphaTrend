"""AlphaTrend 多資產投資組合回測模組（支援優先順序輪動與固定權重分桶，含空手停泊短債 ETF）。"""

from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional
import numpy as np
import pandas as pd

from src.alphatrend.config import AlphaTrendConfig
from src.alphatrend.indicators import compute_alphatrend, normalize_ohlcv

PortfolioMode = Literal["priority", "fixed_weight"]
RebalanceFreq = Optional[Literal["M", "Q", "Y"]]


@dataclass
class AssetSpec:
    """多資產組合中的單一標的定義。"""

    symbol: str
    weight: float = 0.0
    signal_symbol: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.symbol or not self.symbol.strip():
            raise ValueError("symbol 不可為空")
        if self.weight < 0:
            raise ValueError("weight 不可為負數")


@dataclass
class PortfolioConfig:
    """多資產 AlphaTrend 投資組合回測設定。"""

    assets: List[AssetSpec]
    mode: PortfolioMode = "priority"
    cash_symbol: Optional[str] = "BIL"
    cash_risk_free_rate: float = 0.0
    at_config: AlphaTrendConfig = field(default_factory=AlphaTrendConfig)
    initial_capital: float = 100000.0
    qty_percent: float = 95.0
    commission_percent: float = 0.05
    rebalance_freq: RebalanceFreq = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.assets:
            raise ValueError("assets 不可為空")
        if self.mode not in ("priority", "fixed_weight"):
            raise ValueError(f"不支援的 mode: {self.mode}")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital 必須大於 0")
        if not (0 < self.qty_percent <= 100):
            raise ValueError("qty_percent 必須介於 (0, 100]")
        if self.commission_percent < 0:
            raise ValueError("commission_percent 不可為負數")
        if self.cash_risk_free_rate < 0:
            raise ValueError("cash_risk_free_rate 不可為負數")
        if self.rebalance_freq not in (None, "M", "Q", "Y"):
            raise ValueError(f"不支援的 rebalance_freq: {self.rebalance_freq}")
        if self.mode == "fixed_weight":
            total_w = sum(a.weight for a in self.assets)
            if total_w <= 0:
                raise ValueError("fixed_weight 模式下所有資產 weight 總和必須大於 0")


@dataclass
class PortfolioResult:
    """多資產投資組合回測結果。"""

    config: PortfolioConfig
    equity_curve: pd.DataFrame
    metrics: Dict[str, float]
    allocation_pcts: Dict[str, float]
    correlation_matrix: pd.DataFrame
    benchmark_metrics: Dict[str, Dict[str, float]] = field(default_factory=dict)


def _compute_portfolio_metrics(
    equity_curve: pd.DataFrame,
    initial_capital: float,
    total_commission: float,
    switch_count: int,
    rebalance_count: int = 0,
) -> Dict[str, float]:
    """計算組合級別核心績效指標（CAGR、Close MDD、Intrabar MDD、Sharpe、Sortino、Calmar）。"""
    if equity_curve.empty:
        return {}

    close_eq = equity_curve["equity"].astype(float)
    low_eq = equity_curve["intrabar_low_equity"].astype(float)

    final_equity = float(close_eq.iloc[-1])
    total_return_pct = (final_equity / initial_capital - 1.0) * 100.0

    elapsed_days = (equity_curve.index[-1] - equity_curve.index[0]).total_seconds() / 86400.0
    years = elapsed_days / 365.25 if elapsed_days > 0 else 0.0
    cagr_pct = ((final_equity / initial_capital) ** (1.0 / years) - 1.0) * 100.0 if (years > 0 and final_equity > 0) else 0.0

    running_peak = close_eq.cummax()
    close_dd = (close_eq / running_peak - 1.0) * 100.0
    close_mdd_pct = abs(float(close_dd.min())) if not close_dd.empty else 0.0

    intrabar_dd = (low_eq / running_peak - 1.0) * 100.0
    intrabar_mdd_pct = abs(float(intrabar_dd.min())) if not intrabar_dd.empty else 0.0

    daily_ret = close_eq.pct_change().dropna()
    if len(daily_ret) > 1:
        mean_r = float(daily_ret.mean())
        std_r = float(daily_ret.std(ddof=1))
        sharpe = (mean_r / std_r * np.sqrt(252.0)) if std_r > 0 else 0.0
        downside = daily_ret[daily_ret < 0.0]
        downside_std = float(np.sqrt(np.mean(downside**2))) if len(downside) > 0 else 0.0
        sortino = (mean_r / downside_std * np.sqrt(252.0)) if downside_std > 0 else 0.0
    else:
        sharpe = 0.0
        sortino = 0.0

    calmar = (cagr_pct / intrabar_mdd_pct) if intrabar_mdd_pct > 0 else 0.0

    return {
        "years": round(years, 2),
        "initial_capital": round(initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "total_return_pct": round(total_return_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "close_mdd_pct": round(close_mdd_pct, 2),
        "intrabar_mdd_pct": round(intrabar_mdd_pct, 2),
        "sharpe_ratio": round(sharpe, 3),
        "sortino_ratio": round(sortino, 3),
        "calmar_ratio": round(calmar, 3),
        "switch_count": switch_count,
        "rebalance_count": rebalance_count,
        "total_commission": round(total_commission, 2),
    }


def _compute_bh_metrics(ohlcv: pd.DataFrame, initial_capital: float) -> Dict[str, float]:
    """計算單一標的在相同區間的 Buy & Hold 基準指標（含盤中 MDD）。"""
    closes = ohlcv["Close"].astype(float)
    lows = ohlcv["Low"].astype(float)
    shares = initial_capital / float(closes.iloc[0])
    eq = shares * closes
    low_eq = shares * lows
    df = pd.DataFrame({"equity": eq, "intrabar_low_equity": np.minimum(eq, low_eq)}, index=ohlcv.index)
    return _compute_portfolio_metrics(df, initial_capital, total_commission=0.0, switch_count=0)


class AlphaTrendPortfolioEngine:
    """
    多資產 AlphaTrend 投資組合回測引擎。

    設計原則：
    - 嚴格無重繪、無未來函數：收盤確認 AlphaTrend 狀態，次日開盤執行換倉。
    - 支援兩種輪動／配置模式：
      1. `priority`：依資產優先順序，100% 押注最高順位處於多頭的資產；全空頭則停泊於 `cash_symbol`（如 BIL/SGOV）。
      2. `fixed_weight`：依設定權重分桶，各桶獨立跑 AlphaTrend，空手時該桶資金停泊於 `cash_symbol`。
    """

    def __init__(self, config: PortfolioConfig) -> None:
        self.config = config

    def _prepare_signals(
        self,
        price_map: Dict[str, pd.DataFrame],
        signal_map: Optional[Dict[str, pd.DataFrame]],
    ) -> tuple[pd.DatetimeIndex, Dict[str, pd.DataFrame], Dict[str, np.ndarray], Optional[pd.DataFrame]]:
        cfg = self.config
        norm_prices: Dict[str, pd.DataFrame] = {}
        full_bull_series: Dict[str, pd.Series] = {}

        for spec in cfg.assets:
            if spec.symbol not in price_map:
                raise ValueError(f"price_map 缺少資產資料: {spec.symbol}")
            t_df = normalize_ohlcv(price_map[spec.symbol], require_volume=False)
            norm_prices[spec.symbol] = t_df

            if spec.signal_symbol and signal_map and spec.signal_symbol in signal_map:
                s_df = normalize_ohlcv(signal_map[spec.signal_symbol], require_volume=not cfg.at_config.no_volume_data)
            elif spec.signal_symbol and spec.signal_symbol in price_map:
                s_df = normalize_ohlcv(price_map[spec.signal_symbol], require_volume=not cfg.at_config.no_volume_data)
            else:
                s_df = normalize_ohlcv(price_map[spec.symbol], require_volume=not cfg.at_config.no_volume_data)

            ind = compute_alphatrend(s_df, cfg.at_config)
            full_bull_series[spec.symbol] = (ind["state_dir"] == 1)

        cash_df: Optional[pd.DataFrame] = None
        if cfg.cash_symbol:
            if cfg.cash_symbol not in price_map:
                raise ValueError(f"price_map 缺少避險停泊標的資料: {cfg.cash_symbol}")
            cash_df = normalize_ohlcv(price_map[cfg.cash_symbol], require_volume=False)

        # 取所有參與資產之共同交易日交集
        common_idx = norm_prices[cfg.assets[0].symbol].index
        for spec in cfg.assets[1:]:
            common_idx = common_idx.intersection(norm_prices[spec.symbol].index)
        if cash_df is not None:
            common_idx = common_idx.intersection(cash_df.index)

        if cfg.start_date:
            common_idx = common_idx[common_idx >= pd.to_datetime(cfg.start_date)]
        if cfg.end_date:
            common_idx = common_idx[common_idx <= pd.to_datetime(cfg.end_date)]

        common_idx = common_idx.sort_values()
        if len(common_idx) < 2:
            raise ValueError("共同交易日區間資料不足（少於 2 根 K 棒）")

        aligned_prices: Dict[str, pd.DataFrame] = {}
        bull_arrays: Dict[str, np.ndarray] = {}
        for spec in cfg.assets:
            aligned_prices[spec.symbol] = norm_prices[spec.symbol].reindex(common_idx)
            # 嚴格向後對齊訊號至共同交易日
            left = pd.DataFrame({"ts": common_idx})
            right = pd.DataFrame({"ts": full_bull_series[spec.symbol].index, "bull": full_bull_series[spec.symbol].to_numpy()})
            merged = pd.merge_asof(left, right.sort_values("ts"), on="ts", direction="backward")
            bull_arrays[spec.symbol] = merged["bull"].fillna(False).astype(bool).to_numpy()

        aligned_cash = cash_df.reindex(common_idx) if cash_df is not None else None
        return common_idx, aligned_prices, bull_arrays, aligned_cash

    def _run_single_sleeve(
        self,
        common_idx: pd.DatetimeIndex,
        target_seq: List[Optional[str]],
        all_prices: Dict[str, pd.DataFrame],
        initial_cash: float,
    ) -> tuple[np.ndarray, np.ndarray, float, int]:
        """執行單一資金桶（依每日收盤決定之 target_seq，於次日開盤換倉）。"""
        cfg = self.config
        n = len(common_idx)
        comm_rate = cfg.commission_percent / 100.0
        daily_rf = (1.0 + cfg.cash_risk_free_rate) ** (1.0 / 252.0) - 1.0

        opens = {sym: df["Open"].astype(float).to_numpy() for sym, df in all_prices.items()}
        lows = {sym: df["Low"].astype(float).to_numpy() for sym, df in all_prices.items()}
        closes = {sym: df["Close"].astype(float).to_numpy() for sym, df in all_prices.items()}

        cash = float(initial_cash)
        holding: Optional[str] = None
        shares = 0.0
        pending_target: Optional[str] = None
        has_pending = False

        total_comm = 0.0
        switches = 0
        eq_arr = np.zeros(n, dtype=float)
        low_eq_arr = np.zeros(n, dtype=float)

        for i in range(n):
            # 1. 閒置現金複利計息（僅於未配置至 cash_symbol 時生效）
            if cash > 0 and daily_rf > 0:
                cash *= 1.0 + daily_rf

            # 2. 次日開盤執行前一日收盤決定之換倉
            if has_pending:
                has_pending = False
                if pending_target != holding:
                    if holding is not None and shares > 0:
                        sell_px = opens[holding][i]
                        proceeds = shares * sell_px
                        c_sell = proceeds * comm_rate
                        cash += proceeds - c_sell
                        total_comm += c_sell
                        holding = None
                        shares = 0.0
                        switches += 1

                    if pending_target is not None and cash > 0:
                        buy_px = opens[pending_target][i]
                        if buy_px > 0:
                            notional = cash * (cfg.qty_percent / 100.0)
                            buy_shares = notional / buy_px
                            c_buy = notional * comm_rate
                            if notional + c_buy > cash:
                                buy_shares = cash / (buy_px * (1.0 + comm_rate))
                                notional = buy_shares * buy_px
                                c_buy = notional * comm_rate
                            cash -= notional + c_buy
                            total_comm += c_buy
                            holding = pending_target
                            shares = buy_shares
                            switches += 1

            # 3. 記錄收盤淨值與盤中最低淨值
            if holding is not None and shares > 0:
                close_eq = cash + shares * closes[holding][i]
                low_eq = cash + shares * lows[holding][i]
            else:
                close_eq = cash
                low_eq = cash

            eq_arr[i] = close_eq
            low_eq_arr[i] = min(close_eq, low_eq)

            # 4. 收盤排程次日開盤目標
            if target_seq[i] != holding:
                pending_target = target_seq[i]
                has_pending = True

        return eq_arr, low_eq_arr, total_comm, switches

    @staticmethod
    def _is_rebalance_day(prev_ts: pd.Timestamp, curr_ts: pd.Timestamp, freq: RebalanceFreq) -> bool:
        """判斷 curr_ts 是否為新再平衡週期（月／季／年）的第一個交易日。"""
        if freq is None:
            return False
        if freq == "M":
            return (curr_ts.year, curr_ts.month) != (prev_ts.year, prev_ts.month)
        if freq == "Q":
            return (curr_ts.year, (curr_ts.month - 1) // 3) != (prev_ts.year, (prev_ts.month - 1) // 3)
        if freq == "Y":
            return curr_ts.year != prev_ts.year
        return False

    def _run_fixed_weight_sleeves(
        self,
        common_idx: pd.DatetimeIndex,
        norm_weights: Dict[str, float],
        bull_arrays: Dict[str, np.ndarray],
        all_prices: Dict[str, pd.DataFrame],
    ) -> tuple[np.ndarray, np.ndarray, float, int, int]:
        """同步執行多資產固定權重分桶，支援不定期（None）、每季（Q）與每年（Y）再平衡。"""
        cfg = self.config
        n = len(common_idx)
        comm_rate = cfg.commission_percent / 100.0
        daily_rf = (1.0 + cfg.cash_risk_free_rate) ** (1.0 / 252.0) - 1.0
        qty_ratio = cfg.qty_percent / 100.0

        opens = {sym: df["Open"].astype(float).to_numpy() for sym, df in all_prices.items()}
        lows = {sym: df["Low"].astype(float).to_numpy() for sym, df in all_prices.items()}
        closes = {sym: df["Close"].astype(float).to_numpy() for sym, df in all_prices.items()}

        sleeve_syms = [spec.symbol for spec in cfg.assets]
        cash: Dict[str, float] = {sym: float(cfg.initial_capital * norm_weights[sym]) for sym in sleeve_syms}
        holding: Dict[str, Optional[str]] = {sym: None for sym in sleeve_syms}
        shares: Dict[str, float] = {sym: 0.0 for sym in sleeve_syms}
        pending_target: Dict[str, Optional[str]] = {sym: None for sym in sleeve_syms}
        has_pending: Dict[str, bool] = {sym: False for sym in sleeve_syms}

        total_comm = 0.0
        total_switches = 0
        rebalance_count = 0
        port_eq = np.zeros(n, dtype=float)
        port_low_eq = np.zeros(n, dtype=float)

        for i in range(n):
            # 1. 各桶閒置現金計息 + 次日開盤換倉
            for sym in sleeve_syms:
                if cash[sym] > 0 and daily_rf > 0:
                    cash[sym] *= 1.0 + daily_rf

                if has_pending[sym]:
                    has_pending[sym] = False
                    tgt = pending_target[sym]
                    cur = holding[sym]
                    if tgt != cur:
                        if cur is not None and shares[sym] > 0:
                            sell_px = opens[cur][i]
                            proceeds = shares[sym] * sell_px
                            c_sell = proceeds * comm_rate
                            cash[sym] += proceeds - c_sell
                            total_comm += c_sell
                            holding[sym] = None
                            shares[sym] = 0.0
                            total_switches += 1

                        if tgt is not None and cash[sym] > 0:
                            buy_px = opens[tgt][i]
                            if buy_px > 0:
                                notional = cash[sym] * qty_ratio
                                buy_shares = notional / buy_px
                                c_buy = notional * comm_rate
                                if notional + c_buy > cash[sym]:
                                    buy_shares = cash[sym] / (buy_px * (1.0 + comm_rate))
                                    notional = buy_shares * buy_px
                                    c_buy = notional * comm_rate
                                cash[sym] -= notional + c_buy
                                total_comm += c_buy
                                holding[sym] = tgt
                                shares[sym] = buy_shares
                                total_switches += 1

            # 2. 定期再平衡（於新季／新年的第一個交易日開盤執行，僅對差額部位計收手續費）
            if i > 0 and self._is_rebalance_day(common_idx[i - 1], common_idx[i], cfg.rebalance_freq):
                sleeve_vals: Dict[str, float] = {}
                for sym in sleeve_syms:
                    cur = holding[sym]
                    val = cash[sym] + (shares[sym] * opens[cur][i] if (cur is not None and shares[sym] > 0) else 0.0)
                    sleeve_vals[sym] = val

                total_val = sum(sleeve_vals.values())
                if total_val > 0:
                    rebalance_count += 1
                    pool_cash = 0.0
                    underweight_needs: Dict[str, float] = {}

                    # Pass 1: 減碼超重桶，將超額資金轉入再平衡現金池
                    for sym in sleeve_syms:
                        target_val = total_val * norm_weights[sym]
                        delta = target_val - sleeve_vals[sym]
                        if delta < -1e-6:
                            excess = -delta
                            cur = holding[sym]
                            if cur is not None and shares[sym] > 0:
                                px = opens[cur][i]
                                target_invested = target_val * qty_ratio
                                cur_invested = shares[sym] * px
                                if cur_invested > target_invested:
                                    sell_notional = min(cur_invested - target_invested, cur_invested)
                                    sell_shares = sell_notional / px
                                    c_sell = sell_notional * comm_rate
                                    shares[sym] -= sell_shares
                                    cash[sym] += sell_notional - c_sell
                                    total_comm += c_sell
                            transfer = min(cash[sym], excess)
                            cash[sym] -= transfer
                            pool_cash += transfer
                        elif delta > 1e-6:
                            underweight_needs[sym] = delta

                    # Pass 2: 將再平衡現金池依缺口比例補入低權重桶，並依 qty_ratio 補足持股
                    total_need = sum(underweight_needs.values())
                    if pool_cash > 0 and total_need > 0:
                        for sym, need in underweight_needs.items():
                            added = pool_cash * (need / total_need)
                            cash[sym] += added
                            cur = holding[sym]
                            if cur is not None:
                                px = opens[cur][i]
                                if px > 0:
                                    sleeve_now = cash[sym] + shares[sym] * px
                                    desired_invested = sleeve_now * qty_ratio
                                    cur_invested = shares[sym] * px
                                    buy_notional = desired_invested - cur_invested
                                    if buy_notional > 1e-6 and cash[sym] > 0:
                                        max_affordable = cash[sym] / (1.0 + comm_rate)
                                        buy_notional = min(buy_notional, max_affordable)
                                        buy_shares = buy_notional / px
                                        c_buy = buy_notional * comm_rate
                                        shares[sym] += buy_shares
                                        cash[sym] -= buy_notional + c_buy
                                        total_comm += c_buy

            # 3. 記錄組合收盤淨值與盤中最低淨值
            day_close = 0.0
            day_low = 0.0
            for sym in sleeve_syms:
                cur = holding[sym]
                if cur is not None and shares[sym] > 0:
                    s_close = cash[sym] + shares[sym] * closes[cur][i]
                    s_low = cash[sym] + shares[sym] * lows[cur][i]
                else:
                    s_close = cash[sym]
                    s_low = cash[sym]
                day_close += s_close
                day_low += min(s_close, s_low)

            port_eq[i] = day_close
            port_low_eq[i] = min(day_close, day_low)

            # 4. 收盤排程各桶次日開盤目標
            for sym in sleeve_syms:
                tgt = sym if bull_arrays[sym][i] else cfg.cash_symbol
                if tgt != holding[sym]:
                    pending_target[sym] = tgt
                    has_pending[sym] = True

        return port_eq, port_low_eq, total_comm, total_switches, rebalance_count

    def run(
        self,
        price_map: Dict[str, pd.DataFrame],
        signal_map: Optional[Dict[str, pd.DataFrame]] = None,
    ) -> PortfolioResult:
        """執行多資產投資組合回測。"""
        cfg = self.config
        common_idx, aligned_prices, bull_arrays, aligned_cash = self._prepare_signals(price_map, signal_map)
        n = len(common_idx)

        all_prices = dict(aligned_prices)
        if cfg.cash_symbol and aligned_cash is not None:
            all_prices[cfg.cash_symbol] = aligned_cash

        cash_label = cfg.cash_symbol if cfg.cash_symbol else "CASH"

        # 計算各資產日報酬相關係數矩陣
        close_df = pd.DataFrame({sym: df["Close"].astype(float) for sym, df in all_prices.items()}, index=common_idx)
        corr_matrix = close_df.pct_change().dropna().corr().round(3)

        # 各資產同期間 Buy & Hold 基準
        benchmarks = {
            sym: _compute_bh_metrics(df, cfg.initial_capital)
            for sym, df in all_prices.items()
        }

        rebalance_count = 0
        if cfg.mode == "priority":
            target_seq: List[Optional[str]] = []
            active_labels: List[str] = []
            for i in range(n):
                chosen: Optional[str] = None
                for spec in cfg.assets:
                    if bull_arrays[spec.symbol][i]:
                        chosen = spec.symbol
                        break
                if chosen is None:
                    chosen = cfg.cash_symbol
                target_seq.append(chosen)
                active_labels.append(chosen if chosen is not None else cash_label)

            eq_arr, low_eq_arr, total_comm, switches = self._run_single_sleeve(
                common_idx, target_seq, all_prices, cfg.initial_capital
            )

            counts = pd.Series(active_labels).value_counts(normalize=True) * 100.0
            alloc_pcts = {k: round(float(v), 2) for k, v in counts.items()}

            equity_curve = pd.DataFrame(
                {
                    "equity": eq_arr,
                    "intrabar_low_equity": low_eq_arr,
                    "active_asset": active_labels,
                },
                index=common_idx,
            )
        else:
            total_w = sum(a.weight for a in cfg.assets)
            norm_weights = {a.symbol: a.weight / total_w for a in cfg.assets}

            port_eq, port_low_eq, total_comm, switches, rebalance_count = self._run_fixed_weight_sleeves(
                common_idx, norm_weights, bull_arrays, all_prices
            )

            alloc_pcts = {}
            cash_time_weighted = 0.0
            for spec in cfg.assets:
                w = norm_weights[spec.symbol]
                in_asset_ratio = float(np.mean(bull_arrays[spec.symbol]))
                alloc_pcts[spec.symbol] = round(w * in_asset_ratio * 100.0, 2)
                cash_time_weighted += w * (1.0 - in_asset_ratio) * 100.0
            alloc_pcts[cash_label] = round(cash_time_weighted, 2)

            equity_curve = pd.DataFrame(
                {
                    "equity": port_eq,
                    "intrabar_low_equity": port_low_eq,
                },
                index=common_idx,
            )

        metrics = _compute_portfolio_metrics(
            equity_curve=equity_curve,
            initial_capital=cfg.initial_capital,
            total_commission=total_comm,
            switch_count=switches,
            rebalance_count=rebalance_count,
        )

        return PortfolioResult(
            config=cfg,
            equity_curve=equity_curve,
            metrics=metrics,
            allocation_pcts=alloc_pcts,
            correlation_matrix=corr_matrix,
            benchmark_metrics=benchmarks,
        )
