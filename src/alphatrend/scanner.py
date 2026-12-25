"""每日 AlphaTrend 多資產訊號掃描器。"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.alphatrend.indicators import compute_alphatrend
from src.alphatrend.portfolio_loader import PortfolioSettings


@dataclass
class AssetSignalStatus:
    """單一標的每日掃描狀態。"""

    symbol: str
    signal_symbol: Optional[str]
    label: str
    weight: float
    is_holding: bool
    parked_symbol: str
    action_today: str
    as_of_date: date
    signal_date: date
    latest_close: float
    parked_close: Optional[float]
    entry_date: Optional[date]
    entry_price: Optional[float]
    unrealized_pnl_pct: Optional[float]
    last_exit_date: Optional[date]
    signal_close: float
    alpha_trend: float
    alpha_trend_2: float
    rsi_14: float
    rsi_distance_to_50: float
    reference_note: str


@dataclass
class DailyScanReport:
    """整體投資組合每日掃描結果。"""

    generated_at: str
    portfolio_name: str
    as_of_date: date
    is_stale: bool
    cash_symbol: str
    cash_close: Optional[float]
    rebalance_freq: Optional[str]
    is_rebalance_day: bool
    has_action_today: bool
    statuses: List[AssetSignalStatus]
    recent_events: List[Dict[str, Any]]


def _is_rebalance_boundary(index: pd.DatetimeIndex, rebalance_freq: Optional[str]) -> bool:
    """比對主日曆最後兩根交易日是否跨越季（Q）或年（Y）邊界。"""
    if not rebalance_freq or len(index) < 2:
        return False
    freq = rebalance_freq.upper()
    prev_ts = pd.Timestamp(index[-2])
    curr_ts = pd.Timestamp(index[-1])
    if freq == "Q":
        return (prev_ts.year, prev_ts.quarter) != (curr_ts.year, curr_ts.quarter)
    if freq == "Y":
        return prev_ts.year != curr_ts.year
    return False


def _extract_cash_close(price_map: Dict[str, pd.DataFrame], cash_symbol: str) -> Optional[float]:
    """取得停泊標的最新收盤價，缺資料時回傳 None。"""
    cash_df = price_map.get(cash_symbol)
    if cash_df is None or cash_df.empty or "Close" not in cash_df.columns:
        return None
    val = cash_df["Close"].iloc[-1]
    return None if pd.isna(val) else float(val)


def _resolve_event_price(
    trade_df: pd.DataFrame,
    sig_ts: pd.Timestamp,
    is_last_bar: bool,
    latest_close: float,
) -> Tuple[Optional[float], bool]:
    """取得訊號觸發後之次日開盤進出場價位；若為今日最新收盤觸發則回傳估計價。"""
    post_bars = trade_df.loc[trade_df.index > sig_ts]
    if not post_bars.empty:
        raw_open = post_bars["Open"].iloc[0]
        if not pd.isna(raw_open) and float(raw_open) > 0.0:
            return round(float(raw_open), 2), False
    if is_last_bar:
        return round(float(latest_close), 2), True
    return None, False


def _build_reference_note(
    sig_symbol: str,
    cash_symbol: str,
    is_holding: bool,
    buy_today: bool,
    sell_today: bool,
    signal_close: float,
    alpha_trend: float,
    alpha_trend_2: float,
    rsi_14: float,
    rsi_distance_to_50: float,
    entry_price: Optional[float],
) -> str:
    """產出白話易懂的進／出場心理準備說明。"""
    dist_pct = ((signal_close / alpha_trend) - 1.0) * 100.0 if alpha_trend > 0 else 0.0

    if buy_today:
        est_str = f"{entry_price:.2f}" if entry_price is not None else "N/A"
        return (
            f"🟢 今日翻多：{sig_symbol} AT({alpha_trend:.2f}) 上穿 AT2({alpha_trend_2:.2f})，"
            f"RSI(14)={rsi_14:.1f}，次日開盤進場（估計價 {est_str}）。"
        )
    if sell_today:
        return (
            f"🔴 今日翻空：{sig_symbol} AT({alpha_trend:.2f}) 跌破 AT2({alpha_trend_2:.2f})，"
            f"RSI(14)={rsi_14:.1f}，次日開盤平倉（CLOSED LONG）並轉停泊 {cash_symbol}。"
        )
    if is_holding:
        if rsi_14 < 50.0 or alpha_trend <= alpha_trend_2:
            return (
                f"🟡 警戒：{sig_symbol} 收盤 {signal_close:.2f}，RSI(14)={rsi_14:.1f}（距 50 {rsi_distance_to_50:+.1f}）"
                f"且支撐 AT={alpha_trend:.2f} 走平，若續跌拉破 AT2({alpha_trend_2:.2f}) 將觸發平倉出場。"
            )
        if rsi_distance_to_50 <= 3.0:
            return (
                f"🟡 留意：{sig_symbol} 收盤 {signal_close:.2f}（高於支撐 AT={alpha_trend:.2f} {dist_pct:+.1f}%），"
                f"RSI(14)={rsi_14:.1f} 接近 50 關卡；須先跌破 RSI 50 且 AT 破 AT2({alpha_trend_2:.2f}) 才會出場。"
            )
        return (
            f"🟢 安全：{sig_symbol} 收盤 {signal_close:.2f}（高於支撐 AT={alpha_trend:.2f} {dist_pct:+.1f}%），"
            f"RSI(14)={rsi_14:.1f}（距 50 {rsi_distance_to_50:+.1f}）；只要 RSI 守住 50 以上即不觸發出場。"
        )
    if rsi_14 >= 50.0:
        return (
            f"🟡 蓄勢待進場：{sig_symbol} 收盤 {signal_close:.2f}，RSI(14)={rsi_14:.1f} 已站上 50，"
            f"待 AT({alpha_trend:.2f}) 突破 AT2({alpha_trend_2:.2f}) 即觸發 BUY 進場。"
        )
    return (
        f"⚪ 觀望停泊：{sig_symbol} 收盤 {signal_close:.2f}（壓力 AT={alpha_trend:.2f}，距突破 {dist_pct:+.1f}%），"
        f"RSI(14)={rsi_14:.1f}（距 50 {rsi_distance_to_50:+.1f}）；須先站回 RSI 50 且 AT 突破 AT2({alpha_trend_2:.2f}) 才會重新進場。"
    )


def scan_portfolio_signals(
    settings: PortfolioSettings,
    price_map: Dict[str, pd.DataFrame],
    today: Optional[date] = None,
) -> DailyScanReport:
    """依據外置組合設定與已還原歷史價格，計算所有標的之每日持倉／空手狀態與進出參考點。"""
    if not settings.assets:
        raise ValueError("組合設定不包含任何標的")

    primary_symbol = settings.assets[0].symbol
    primary_df = price_map[primary_symbol]
    portfolio_as_of_date = pd.Timestamp(primary_df.index[-1]).date()
    is_rebalance_day = _is_rebalance_boundary(primary_df.index, settings.rebalance_freq)

    ref_today = today or date.today()
    is_stale = (ref_today - portfolio_as_of_date).days > 5

    cash_close = _extract_cash_close(price_map, settings.cash_symbol)
    statuses: List[AssetSignalStatus] = []
    all_events: List[Dict[str, Any]] = []

    for asset in settings.assets:
        trade_df = price_map[asset.symbol]
        sig_key = asset.signal_symbol or asset.symbol
        sig_df = price_map[sig_key]

        ind = compute_alphatrend(sig_df, settings.at_config)
        aligned_trade = trade_df.reindex(sig_df.index, method="ffill")

        sig_last_ts = pd.Timestamp(sig_df.index[-1])
        sig_date = sig_last_ts.date()
        valid_trade_dates = trade_df.index[trade_df.index <= sig_last_ts]
        if len(valid_trade_dates) == 0:
            raise ValueError(f"標的 {asset.symbol} 在訊號基準日 {sig_date} 之前無有效交易資料")
        asset_as_of_date = pd.Timestamp(valid_trade_dates[-1]).date()

        last_state = int(ind["state_dir"].iloc[-1])
        is_holding = last_state == 1
        buy_today = bool(ind["orig_buy_trigger"].iloc[-1])
        sell_today = bool(ind["orig_sell_trigger"].iloc[-1])

        if buy_today:
            action_today = "BUY"
        elif sell_today:
            action_today = "SELL"
        elif is_holding:
            action_today = "HOLD"
        else:
            action_today = "WAIT"

        latest_close = float(aligned_trade["Close"].iloc[-1])
        signal_close = float(sig_df["Close"].iloc[-1])
        alpha_trend = float(ind["alpha_trend"].iloc[-1])
        alpha_trend_2 = float(ind["alpha_trend_2"].iloc[-1])
        rsi_14 = float(ind["osc"].iloc[-1])
        if any(pd.isna(v) for v in (latest_close, signal_close, alpha_trend, alpha_trend_2, rsi_14)):
            raise ValueError(f"標的 {asset.symbol} 指標暖機不足或出現 NaN（K 線數={len(sig_df)}）")
        rsi_distance_to_50 = rsi_14 - 50.0

        buy_positions = [i for i, flag in enumerate(ind["orig_buy_trigger"].to_numpy()) if bool(flag)]
        sell_positions = [i for i, flag in enumerate(ind["orig_sell_trigger"].to_numpy()) if bool(flag)]

        last_bar_pos = len(sig_df) - 1
        for pos in buy_positions:
            ev_ts = pd.Timestamp(sig_df.index[pos])
            ev_price, ev_est = _resolve_event_price(trade_df, ev_ts, pos == last_bar_pos, latest_close)
            all_events.append(
                {
                    "date": ev_ts.strftime("%Y-%m-%d"),
                    "symbol": asset.label,
                    "action": "BUY",
                    "price": ev_price,
                    "price_estimated": ev_est,
                }
            )
        for pos in sell_positions:
            ev_ts = pd.Timestamp(sig_df.index[pos])
            ev_price, ev_est = _resolve_event_price(trade_df, ev_ts, pos == last_bar_pos, latest_close)
            all_events.append(
                {
                    "date": ev_ts.strftime("%Y-%m-%d"),
                    "symbol": asset.label,
                    "action": "CLOSED LONG",
                    "price": ev_price,
                    "price_estimated": ev_est,
                }
            )

        entry_date: Optional[date] = None
        entry_price: Optional[float] = None
        unrealized_pnl_pct: Optional[float] = None
        last_exit_date: Optional[date] = (
            pd.Timestamp(sig_df.index[sell_positions[-1]]).date() if sell_positions else None
        )

        if buy_today:
            entry_date = sig_date
            entry_price = latest_close
            unrealized_pnl_pct = 0.0
        elif is_holding:
            if buy_positions:
                last_buy_ts = pd.Timestamp(sig_df.index[buy_positions[-1]])
                post_buy_bars = trade_df.loc[trade_df.index > last_buy_ts]
                if not post_buy_bars.empty:
                    raw_open = post_buy_bars["Open"].iloc[0]
                    if not pd.isna(raw_open) and float(raw_open) > 0.0:
                        entry_date = pd.Timestamp(post_buy_bars.index[0]).date()
                        entry_price = float(raw_open)
                        unrealized_pnl_pct = (latest_close / entry_price) - 1.0

        reference_note = _build_reference_note(
            sig_symbol=sig_key,
            cash_symbol=settings.cash_symbol,
            is_holding=is_holding,
            buy_today=buy_today,
            sell_today=sell_today,
            signal_close=signal_close,
            alpha_trend=alpha_trend,
            alpha_trend_2=alpha_trend_2,
            rsi_14=rsi_14,
            rsi_distance_to_50=rsi_distance_to_50,
            entry_price=entry_price,
        )

        statuses.append(
            AssetSignalStatus(
                symbol=asset.symbol,
                signal_symbol=asset.signal_symbol,
                label=asset.label,
                weight=asset.weight,
                is_holding=is_holding,
                parked_symbol=settings.cash_symbol,
                action_today=action_today,
                as_of_date=asset_as_of_date,
                signal_date=sig_date,
                latest_close=latest_close,
                parked_close=cash_close,
                entry_date=entry_date,
                entry_price=entry_price,
                unrealized_pnl_pct=unrealized_pnl_pct,
                last_exit_date=last_exit_date,
                signal_close=signal_close,
                alpha_trend=alpha_trend,
                alpha_trend_2=alpha_trend_2,
                rsi_14=rsi_14,
                rsi_distance_to_50=rsi_distance_to_50,
                reference_note=reference_note,
            )
        )

    has_action_today = any(st.action_today in ("BUY", "SELL") for st in statuses)
    all_events.sort(key=lambda item: (item["date"], item["symbol"]), reverse=True)
    recent_events = all_events[:12]

    return DailyScanReport(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        portfolio_name=settings.portfolio_name,
        as_of_date=portfolio_as_of_date,
        is_stale=is_stale,
        cash_symbol=settings.cash_symbol,
        cash_close=cash_close,
        rebalance_freq=settings.rebalance_freq,
        is_rebalance_day=is_rebalance_day,
        has_action_today=has_action_today,
        statuses=statuses,
        recent_events=recent_events,
    )
