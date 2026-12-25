"""AlphaTrend 回測引擎模組（精準對齊 TradingView 次日開盤成交、盤中 ATR 停損與 HTF 保護）。"""

from dataclasses import dataclass
from typing import List, Optional
import numpy as np
import pandas as pd

from src.alphatrend.config import AlphaTrendConfig
from src.alphatrend.indicators import (
    compute_alphatrend,
    compute_htf_direction,
    compute_sma_atr,
    normalize_ohlcv,
)
from src.alphatrend.metrics import BacktestResult, TradeRecord, compute_metrics


@dataclass
class _PendingOrder:
    action: str  # "ENTER_LONG", "ENTER_SHORT", "CLOSE"
    comment: str


class AlphaTrendBacktestEngine:
    """AlphaTrend 策略回測引擎（無未來函數、收盤確認訊號、次根開盤成交）。"""

    def __init__(self, config: Optional[AlphaTrendConfig] = None) -> None:
        self.config = config or AlphaTrendConfig()

    def _align_external_signals(
        self,
        signal_ind: pd.DataFrame,
        target_index: pd.DatetimeIndex,
    ) -> pd.DataFrame:
        """將外部訊號源指標以嚴格向後對齊方式映射到主交易標的索引，且不重複觸發事件訊號。"""
        left = pd.DataFrame({"ts": target_index})
        right = signal_ind.copy()
        right["sig_ts"] = right.index

        merged = pd.merge_asof(
            left.sort_values("ts"),
            right.sort_values("sig_ts"),
            left_on="ts",
            right_on="sig_ts",
            direction="backward",
        )
        merged.index = target_index

        # 避免因外部標的休市導致同一根訊號在多根主圖 K 棒重複觸發
        same_sig_bar = merged["sig_ts"] == merged["sig_ts"].shift(1)
        merged.loc[same_sig_bar, "orig_buy_trigger"] = False
        merged.loc[same_sig_bar, "orig_sell_trigger"] = False

        merged["orig_buy_trigger"] = merged["orig_buy_trigger"].fillna(False).astype(bool)
        merged["orig_sell_trigger"] = merged["orig_sell_trigger"].fillna(False).astype(bool)
        merged["price_above_at"] = merged["price_above_at"].fillna(False).astype(bool)
        merged["price_below_at"] = merged["price_below_at"].fillna(False).astype(bool)
        merged["is_trend_up"] = merged["is_trend_up"].fillna(False).astype(bool)
        return merged.drop(columns=["ts", "sig_ts"])

    def run(
        self,
        trade_df: pd.DataFrame,
        signal_df: Optional[pd.DataFrame] = None,
        htf_df: Optional[pd.DataFrame] = None,
    ) -> BacktestResult:
        """
        執行完整回測。

        參數：
        - trade_df: 實際下單交易標的之 OHLCV DataFrame（例如 QLD / 00631L / SPMO）。
        - signal_df: 選填，外部訊號來源之 OHLCV DataFrame（例如 QQQ / 0050）。未提供時使用 trade_df。
        - htf_df: 選填，明確提供的長週期 OHLCV DataFrame。未提供且啟用 HTF 時，自動從訊號源重採樣。
        """
        cfg = self.config
        trade_ohlcv = normalize_ohlcv(trade_df, require_volume=False)
        is_ext = signal_df is not None
        sig_ohlcv = (
            normalize_ohlcv(signal_df, require_volume=not cfg.no_volume_data)
            if is_ext
            else normalize_ohlcv(trade_df, require_volume=not cfg.no_volume_data)
        )

        raw_sig_ind = compute_alphatrend(sig_ohlcv, cfg)
        sig_ind = (
            self._align_external_signals(raw_sig_ind, trade_ohlcv.index)
            if is_ext
            else raw_sig_ind
        )

        # ATR 停損永遠以實際交易標的計算（對應 Pine: chartAtr = ta.sma(ta.tr, ap)）
        chart_atr = compute_sma_atr(trade_ohlcv, cfg.ap).to_numpy()

        if cfg.use_htf_filter:
            htf_dir_arr = compute_htf_direction(
                sig_ohlcv,
                trade_ohlcv.index,
                cfg,
                htf_df=htf_df,
            ).to_numpy()
        else:
            htf_dir_arr = np.zeros(len(trade_ohlcv), dtype=int)

        idx = trade_ohlcv.index
        opens = trade_ohlcv["Open"].astype(float).to_numpy()
        highs = trade_ohlcv["High"].astype(float).to_numpy()
        lows = trade_ohlcv["Low"].astype(float).to_numpy()
        closes = trade_ohlcv["Close"].astype(float).to_numpy()

        orig_buy = sig_ind["orig_buy_trigger"].to_numpy()
        orig_sell = sig_ind["orig_sell_trigger"].to_numpy()
        price_above = sig_ind["price_above_at"].to_numpy()
        price_below = sig_ind["price_below_at"].to_numpy()

        start_ts = pd.to_datetime(cfg.start_date) if cfg.start_date else None
        end_ts = pd.to_datetime(cfg.end_date) if cfg.end_date else None
        comm_rate = cfg.commission_percent / 100.0
        use_price_mode = cfg.signal_mode == "Price vs AlphaTrend"

        n = len(trade_ohlcv)
        cash = float(cfg.initial_capital)
        pos_size = 0.0  # > 0 代表多單股數，< 0 代表空單股數
        entry_price = 0.0
        entry_time: Optional[pd.Timestamp] = None
        entry_bar_idx = -1
        entry_comm = 0.0
        entry_comment = ""
        trade_worst_adverse_pct = 0.0
        active_stop = np.nan
        pending: Optional[_PendingOrder] = None

        trades: List[TradeRecord] = []
        trade_counter = 0
        total_commission = 0.0

        equity_arr = np.zeros(n, dtype=float)
        intrabar_low_eq_arr = np.zeros(n, dtype=float)
        pos_arr = np.zeros(n, dtype=float)
        stop_arr = np.full(n, np.nan, dtype=float)

        def _mark_to_market(price: float) -> float:
            if pos_size > 0:
                return cash + pos_size * price
            if pos_size < 0:
                return cash + abs(pos_size) * (2.0 * entry_price - price)
            return cash

        def _close_position(exit_px: float, exit_ts: pd.Timestamp, bar_i: int, comment: str) -> None:
            nonlocal cash, pos_size, entry_price, entry_time, entry_bar_idx
            nonlocal entry_comm, entry_comment, trade_worst_adverse_pct, active_stop
            nonlocal trade_counter, total_commission

            shares = abs(pos_size)
            direction = "Long" if pos_size > 0 else "Short"
            exit_comm = shares * exit_px * comm_rate
            total_commission += exit_comm

            if pos_size > 0:
                gross_pnl = shares * (exit_px - entry_price)
                cash += shares * exit_px - exit_comm
            else:
                gross_pnl = shares * (entry_price - exit_px)
                cash += shares * (2.0 * entry_price - exit_px) - exit_comm

            total_trade_comm = entry_comm + exit_comm
            net_pnl = gross_pnl - total_trade_comm
            notional = shares * entry_price
            ret_pct = (net_pnl / notional * 100.0) if notional > 0 else 0.0

            trade_counter += 1
            trades.append(
                TradeRecord(
                    trade_id=trade_counter,
                    direction=direction,
                    entry_time=entry_time if entry_time is not None else exit_ts,
                    exit_time=exit_ts,
                    entry_price=round(entry_price, 6),
                    exit_price=round(exit_px, 6),
                    shares=shares,
                    gross_pnl=round(gross_pnl, 4),
                    commission=round(total_trade_comm, 4),
                    net_pnl=round(net_pnl, 4),
                    return_pct=round(ret_pct, 4),
                    mae_pct=round(trade_worst_adverse_pct, 4),
                    holding_bars=max(bar_i - entry_bar_idx, 1),
                    entry_comment=entry_comment,
                    exit_comment=comment,
                )
            )

            pos_size = 0.0
            entry_price = 0.0
            entry_time = None
            entry_bar_idx = -1
            entry_comm = 0.0
            entry_comment = ""
            trade_worst_adverse_pct = 0.0
            active_stop = np.nan

        def _open_position(direction: str, fill_px: float, fill_ts: pd.Timestamp, bar_i: int, comment: str) -> None:
            nonlocal cash, pos_size, entry_price, entry_time, entry_bar_idx
            nonlocal entry_comm, entry_comment, trade_worst_adverse_pct, active_stop
            nonlocal total_commission

            if fill_px <= 0 or cash <= 0:
                return

            target_notional = cash * (cfg.qty_percent / 100.0)
            shares = target_notional / fill_px
            if shares <= 0:
                return

            comm = shares * fill_px * comm_rate
            total_commission += comm
            cash -= shares * fill_px + comm

            pos_size = shares if direction == "Long" else -shares
            entry_price = fill_px
            entry_time = fill_ts
            entry_bar_idx = bar_i
            entry_comm = comm
            entry_comment = comment
            trade_worst_adverse_pct = 0.0

            if cfg.use_atr_stop:
                atr_ref = chart_atr[bar_i - 1] if (bar_i > 0 and not np.isnan(chart_atr[bar_i - 1])) else chart_atr[bar_i]
                if not np.isnan(atr_ref):
                    if direction == "Long":
                        active_stop = entry_price - atr_ref * cfg.atr_stop_mult
                    else:
                        active_stop = entry_price + atr_ref * cfg.atr_stop_mult

        for i in range(n):
            ts = idx[i]
            o_px, h_px, l_px, c_px = opens[i], highs[i], lows[i], closes[i]

            # 1. 在當根 K 棒開盤執行前一根收盤確認的掛單
            if pending is not None:
                order = pending
                pending = None

                if order.action == "CLOSE" and pos_size != 0:
                    fill_px = (o_px - cfg.slippage) if pos_size > 0 else (o_px + cfg.slippage)
                    _close_position(max(fill_px, 1e-9), ts, i, order.comment)
                elif order.action == "ENTER_LONG":
                    if pos_size < 0:
                        _close_position(o_px + cfg.slippage, ts, i, order.comment)
                    if pos_size == 0:
                        _open_position("Long", o_px + cfg.slippage, ts, i, order.comment)
                elif order.action == "ENTER_SHORT":
                    if pos_size > 0:
                        _close_position(max(o_px - cfg.slippage, 1e-9), ts, i, order.comment)
                    if pos_size == 0:
                        _open_position("Short", max(o_px - cfg.slippage, 1e-9), ts, i, order.comment)

            # 2. 計算盤中權益與 MAE，並檢查 ATR 災難停損
            if pos_size > 0:
                worst_px = l_px
                adverse = max((entry_price - worst_px) / entry_price * 100.0, 0.0) if entry_price > 0 else 0.0
                if adverse > trade_worst_adverse_pct:
                    trade_worst_adverse_pct = adverse

                if cfg.use_atr_stop and not np.isnan(active_stop) and l_px <= active_stop:
                    stop_fill = max(min(o_px, active_stop) - cfg.slippage, 1e-9)
                    intrabar_low_eq = _mark_to_market(stop_fill)
                    _close_position(stop_fill, ts, i, "ATR Stop")
                else:
                    intrabar_low_eq = _mark_to_market(worst_px)
            elif pos_size < 0:
                worst_px = h_px
                adverse = max((worst_px - entry_price) / entry_price * 100.0, 0.0) if entry_price > 0 else 0.0
                if adverse > trade_worst_adverse_pct:
                    trade_worst_adverse_pct = adverse

                if cfg.use_atr_stop and not np.isnan(active_stop) and h_px >= active_stop:
                    stop_fill = max(o_px, active_stop) + cfg.slippage
                    intrabar_low_eq = _mark_to_market(stop_fill)
                    _close_position(stop_fill, ts, i, "ATR Stop")
                else:
                    intrabar_low_eq = _mark_to_market(worst_px)
            else:
                intrabar_low_eq = cash

            equity_arr[i] = _mark_to_market(c_px)
            intrabar_low_eq_arr[i] = min(intrabar_low_eq, equity_arr[i])
            pos_arr[i] = pos_size
            stop_arr[i] = active_stop

            # 3. 當根收盤確認訊號，排程於下一根開盤成交
            in_date_range = True
            past_end_date = False
            if start_ts is not None and ts < start_ts:
                in_date_range = False
            if end_ts is not None and ts > end_ts:
                in_date_range = False
                past_end_date = True

            htf_bull = (not cfg.use_htf_filter) or (htf_dir_arr[i] == 1)
            htf_bear = (not cfg.use_htf_filter) or (htf_dir_arr[i] == -1)
            can_long = cfg.allow_long and htf_bull
            can_short = cfg.allow_short and htf_bear

            if past_end_date:
                if pos_size != 0:
                    pending = _PendingOrder("CLOSE", "Date Range End")
            elif in_date_range:
                entered_long_this_bar = False
                entered_short_this_bar = False

                if use_price_mode:
                    if price_above[i]:
                        if can_long and pos_size <= 0:
                            pending = _PendingOrder("ENTER_LONG", "AT Price Buy")
                            entered_long_this_bar = True
                        elif (not can_long) and pos_size < 0:
                            pending = _PendingOrder("CLOSE", "AT Price Exit")
                    elif price_below[i]:
                        if can_short and pos_size >= 0:
                            pending = _PendingOrder("ENTER_SHORT", "AT Price Sell")
                            entered_short_this_bar = True
                        elif (not can_short) and pos_size > 0:
                            pending = _PendingOrder("CLOSE", "AT Price Exit")
                else:
                    if orig_buy[i]:
                        if can_long:
                            pending = _PendingOrder("ENTER_LONG", "AT Buy")
                            entered_long_this_bar = True
                        elif pos_size < 0:
                            pending = _PendingOrder("CLOSE", "AT Buy Exit")
                    elif orig_sell[i]:
                        if can_short:
                            pending = _PendingOrder("ENTER_SHORT", "AT Sell")
                            entered_short_this_bar = True
                        elif pos_size > 0:
                            pending = _PendingOrder("CLOSE", "AT Sell Exit")

                # HTF 方向反轉保護：強制平倉逆勢持倉（當根未觸發反向開倉時）
                if cfg.use_htf_filter:
                    if pos_size > 0 and (not htf_bull) and (not entered_short_this_bar):
                        pending = _PendingOrder("CLOSE", "HTF Exit")
                    elif pos_size < 0 and (not htf_bear) and (not entered_long_this_bar):
                        pending = _PendingOrder("CLOSE", "HTF Exit")

        equity_curve = pd.DataFrame(
            {
                "close": closes,
                "equity": equity_arr,
                "intrabar_low_equity": intrabar_low_eq_arr,
                "position_size": pos_arr,
                "alpha_trend": sig_ind["alpha_trend"].to_numpy(),
                "alpha_trend_2": sig_ind["alpha_trend_2"].to_numpy(),
                "htf_dir": htf_dir_arr,
                "active_stop": stop_arr,
            },
            index=idx,
        )

        # 若指定 start_date / end_date，績效統計只針對回測視窗區間計算
        eval_curve = equity_curve
        if start_ts is not None:
            eval_curve = eval_curve[eval_curve.index >= start_ts]
        if end_ts is not None:
            eval_curve = eval_curve[eval_curve.index <= end_ts]
        if eval_curve.empty:
            eval_curve = equity_curve

        metrics = compute_metrics(
            equity_curve=eval_curve,
            trades=trades,
            initial_capital=cfg.initial_capital,
            total_commission=total_commission,
        )

        return BacktestResult(
            config=cfg,
            equity_curve=equity_curve,
            trades=trades,
            metrics=metrics,
        )
