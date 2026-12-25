"""AlphaTrend 指標計算模組（精準對齊 Pine Script v6 邏輯與無重繪 HTF 濾網）。"""

from typing import Optional
import numpy as np
import pandas as pd

from src.alphatrend.config import AlphaTrendConfig, PriceSource


def normalize_ohlcv(df: pd.DataFrame, require_volume: bool = False) -> pd.DataFrame:
    """標準化 OHLCV 欄位名稱並確保時間索引遞增排序。"""
    if df.empty:
        raise ValueError("輸入的 OHLCV DataFrame 不可為空")

    col_map = {}
    lower_lookup = {str(c).strip().lower(): c for c in df.columns}
    for canonical in ("Open", "High", "Low", "Close"):
        key = canonical.lower()
        if key not in lower_lookup:
            raise ValueError(f"缺少必要欄位: {canonical}")
        col_map[lower_lookup[key]] = canonical

    if "volume" in lower_lookup:
        col_map[lower_lookup["volume"]] = "Volume"
    elif require_volume:
        raise ValueError("MFI 模式需要 Volume 欄位")

    out = df[list(col_map.keys())].rename(columns=col_map).copy()
    if "Volume" not in out.columns:
        out["Volume"] = 0.0

    out.index = pd.to_datetime(out.index)
    if out.index.tz is not None:
        out.index = out.index.tz_localize(None)
    out = out[~out.index.duplicated(keep="first")].sort_index()
    return out


def get_price_source(df: pd.DataFrame, src: PriceSource) -> pd.Series:
    """依 Pine Script 規則取得價格序列。"""
    if src == "close":
        return df["Close"].astype(float)
    if src == "open":
        return df["Open"].astype(float)
    if src == "high":
        return df["High"].astype(float)
    if src == "low":
        return df["Low"].astype(float)
    if src == "hl2":
        return (df["High"] + df["Low"]).astype(float) / 2.0
    if src == "hlc3":
        return (df["High"] + df["Low"] + df["Close"]).astype(float) / 3.0
    if src == "ohlc4":
        return (df["Open"] + df["High"] + df["Low"] + df["Close"]).astype(float) / 4.0
    raise ValueError(f"不支援的價格來源: {src}")


def compute_true_range(df: pd.DataFrame) -> pd.Series:
    """計算 True Range，對齊 Pine Script `ta.tr`（首根為 NaN）。"""
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    prev_close = df["Close"].astype(float).shift(1)

    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1, skipna=False)
    return tr


def compute_sma_atr(df: pd.DataFrame, ap: int) -> pd.Series:
    """對齊 Pine Script `ta.sma(ta.tr, ap)`。"""
    tr = compute_true_range(df)
    return tr.rolling(window=ap, min_periods=ap).mean()


def compute_wilder_rsi(series: pd.Series, ap: int) -> pd.Series:
    """對齊 Pine Script `ta.rsi(src, ap)`（Wilder RMA，前 ap 期以 SMA 播種）。"""
    values = series.astype(float).to_numpy()
    n = len(values)
    rsi = np.full(n, np.nan, dtype=float)
    if n <= ap:
        return pd.Series(rsi, index=series.index, dtype=float)

    deltas = np.diff(values)
    gains = np.where(deltas > 0.0, deltas, 0.0)
    losses = np.where(deltas < 0.0, -deltas, 0.0)

    avg_gain = float(np.mean(gains[:ap]))
    avg_loss = float(np.mean(losses[:ap]))

    def _rsi_from_avgs(g: float, l: float) -> float:
        if l == 0.0:
            return 100.0 if g > 0.0 else 50.0
        if g == 0.0:
            return 0.0
        rs = g / l
        return 100.0 - (100.0 / (1.0 + rs))

    rsi[ap] = _rsi_from_avgs(avg_gain, avg_loss)
    for i in range(ap + 1, n):
        g = gains[i - 1]
        l = losses[i - 1]
        avg_gain = (avg_gain * (ap - 1) + g) / ap
        avg_loss = (avg_loss * (ap - 1) + l) / ap
        rsi[i] = _rsi_from_avgs(avg_gain, avg_loss)

    return pd.Series(rsi, index=series.index, dtype=float)


def compute_mfi(df: pd.DataFrame, ap: int) -> pd.Series:
    """對齊 Pine Script `ta.mfi(hlc3, ap)`。"""
    tp = (df["High"] + df["Low"] + df["Close"]).astype(float) / 3.0
    vol = df["Volume"].astype(float)
    raw_mf = tp * vol
    tp_diff = tp.diff()

    pos_mf = pd.Series(np.where(tp_diff > 0.0, raw_mf, 0.0), index=df.index)
    neg_mf = pd.Series(np.where(tp_diff < 0.0, raw_mf, 0.0), index=df.index)

    # 首根 diff 為 NaN，與 Pine 一致從第 ap 根開始有效
    pos_mf.iloc[0] = np.nan
    neg_mf.iloc[0] = np.nan

    pos_sum = pos_mf.rolling(window=ap, min_periods=ap).sum()
    neg_sum = neg_mf.rolling(window=ap, min_periods=ap).sum()

    mfi = pd.Series(np.nan, index=df.index, dtype=float)
    valid = pos_sum.notna() & neg_sum.notna()
    both_zero = valid & (pos_sum == 0.0) & (neg_sum == 0.0)
    neg_zero = valid & (neg_sum == 0.0) & (pos_sum > 0.0)
    normal = valid & (neg_sum > 0.0)

    mfi.loc[both_zero] = 50.0
    mfi.loc[neg_zero] = 100.0
    ratio = pos_sum.loc[normal] / neg_sum.loc[normal]
    mfi.loc[normal] = 100.0 - (100.0 / (1.0 + ratio))
    return mfi


def compute_alphatrend(df: pd.DataFrame, config: AlphaTrendConfig) -> pd.DataFrame:
    """
    計算完整 AlphaTrend 指標與訊號狀態，完全對應 Pine Script `f_calcAlphaTrend()`。

    回傳 DataFrame 欄位：
    - atr, osc, alpha_trend, alpha_trend_2
    - orig_buy_trigger, orig_sell_trigger
    - price_above_at, price_below_at, is_trend_up
    - last_dir, price_dir, state_dir
    """
    ohlcv = normalize_ohlcv(df, require_volume=not config.no_volume_data)
    atr_series = compute_sma_atr(ohlcv, config.ap)

    if config.no_volume_data:
        osc_series = compute_wilder_rsi(get_price_source(ohlcv, config.src), config.ap)
    else:
        osc_series = compute_mfi(ohlcv, config.ap)

    low_arr = ohlcv["Low"].astype(float).to_numpy()
    high_arr = ohlcv["High"].astype(float).to_numpy()
    close_arr = ohlcv["Close"].astype(float).to_numpy()
    atr_arr = atr_series.to_numpy()
    osc_arr = osc_series.to_numpy()

    n = len(ohlcv)
    at = np.full(n, np.nan, dtype=float)
    orig_buy = np.zeros(n, dtype=bool)
    orig_sell = np.zeros(n, dtype=bool)
    last_dir_arr = np.zeros(n, dtype=int)
    price_dir_arr = np.zeros(n, dtype=int)
    trend_up = np.zeros(n, dtype=bool)

    last_dir = 0
    price_dir = 0

    for i in range(n):
        if not np.isnan(atr_arr[i]) and not np.isnan(osc_arr[i]):
            up_t = low_arr[i] - atr_arr[i] * config.coeff
            dn_t = high_arr[i] + atr_arr[i] * config.coeff
            is_bull = osc_arr[i] >= 50.0
            prev = at[i - 1] if (i > 0 and not np.isnan(at[i - 1])) else (up_t if is_bull else dn_t)
            if is_bull:
                at[i] = prev if up_t < prev else up_t
            else:
                at[i] = prev if dn_t > prev else dn_t

        # ta.crossover(_at, _at[2]) / ta.crossunder(_at, _at[2])
        raw_buy = False
        raw_sell = False
        if i >= 3:
            c0, c2 = at[i], at[i - 2]
            p0, p2 = at[i - 1], at[i - 3]
            if not (np.isnan(c0) or np.isnan(c2) or np.isnan(p0) or np.isnan(p2)):
                raw_buy = (c0 > c2) and (p0 <= p2)
                raw_sell = (c0 < c2) and (p0 >= p2)

        buy_trig = raw_buy and (last_dir != 1)
        sell_trig = raw_sell and (last_dir != -1)

        if buy_trig:
            last_dir = 1
        elif sell_trig:
            last_dir = -1

        orig_buy[i] = buy_trig
        orig_sell[i] = sell_trig
        last_dir_arr[i] = last_dir

        if not np.isnan(at[i]):
            if close_arr[i] > at[i]:
                price_dir = 1
            elif close_arr[i] < at[i]:
                price_dir = -1
        price_dir_arr[i] = price_dir

        # _trendUp = _at > _at[2] ? true : _at < _at[2] ? false : _at[1] > _at[3]
        if i >= 2 and not (np.isnan(at[i]) or np.isnan(at[i - 2])):
            if at[i] > at[i - 2]:
                trend_up[i] = True
            elif at[i] < at[i - 2]:
                trend_up[i] = False
            elif i >= 3 and not (np.isnan(at[i - 1]) or np.isnan(at[i - 3])):
                trend_up[i] = at[i - 1] > at[i - 3]

    at_2 = np.full(n, np.nan, dtype=float)
    if n > 2:
        at_2[2:] = at[:-2]

    price_above = (~np.isnan(at)) & (close_arr > at)
    price_below = (~np.isnan(at)) & (close_arr < at)
    state_dir = price_dir_arr if config.signal_mode == "Price vs AlphaTrend" else last_dir_arr

    return pd.DataFrame(
        {
            "atr": atr_arr,
            "osc": osc_arr,
            "alpha_trend": at,
            "alpha_trend_2": at_2,
            "orig_buy_trigger": orig_buy,
            "orig_sell_trigger": orig_sell,
            "price_above_at": price_above,
            "price_below_at": price_below,
            "is_trend_up": trend_up,
            "last_dir": last_dir_arr,
            "price_dir": price_dir_arr,
            "state_dir": state_dir,
        },
        index=ohlcv.index,
    )


def normalize_htf_rule(htf_timeframe: str) -> str:
    """將 TradingView 時框代碼轉換為 pandas resample 頻率字串（皆以區間起點標記）。"""
    tf = htf_timeframe.strip().upper()
    mapping = {
        "D": "1D",
        "1D": "1D",
        "W": "W-MON",
        "1W": "W-MON",
        "M": "MS",
        "1M": "MS",
        "240": "4h",
        "4H": "4h",
        "120": "2h",
        "2H": "2h",
        "60": "1h",
        "1H": "1h",
        "30": "30min",
        "30M": "30min",
        "15": "15min",
        "15M": "15min",
    }
    if tf in mapping:
        return mapping[tf]
    if tf.isdigit():
        return f"{int(tf)}min"
    return htf_timeframe


def compute_htf_direction(
    signal_df: pd.DataFrame,
    target_index: pd.DatetimeIndex,
    config: AlphaTrendConfig,
    htf_df: Optional[pd.DataFrame] = None,
) -> pd.Series:
    """
    計算嚴格無重繪、無未來函數的 HTF AlphaTrend 方向（1=多, -1=空, 0=初始化）。

    對應 Pine Script：
        request.security(sigSym, htfTimeframe, f_calcHtfTrend(), gaps=gaps_off, lookahead=lookahead_on)
    其中 f_calcHtfTrend() 回傳前一根已收盤 HTF K 棒的方向 `_dir[1]`。
    """
    if htf_df is not None:
        htf_ohlcv = normalize_ohlcv(htf_df, require_volume=not config.no_volume_data)
    else:
        base_ohlcv = normalize_ohlcv(signal_df, require_volume=not config.no_volume_data)
        rule = normalize_htf_rule(config.htf_timeframe)
        htf_ohlcv = (
            base_ohlcv.resample(rule, label="left", closed="left")
            .agg(
                {
                    "Open": "first",
                    "High": "max",
                    "Low": "min",
                    "Close": "last",
                    "Volume": "sum",
                }
            )
            .dropna(subset=["Close"])
        )

    htf_ind = compute_alphatrend(htf_ohlcv, config)
    # 嚴格取「前一根已收盤」HTF 狀態，避免盤中偷看未收盤 HTF K 棒
    closed_htf_dir = htf_ind["state_dir"].shift(1).fillna(0).astype(int)

    target_idx = pd.to_datetime(target_index)
    if target_idx.tz is not None:
        target_idx = target_idx.tz_localize(None)

    left = pd.DataFrame({"ts": target_idx})
    right = pd.DataFrame({"ts": closed_htf_dir.index, "htf_dir": closed_htf_dir.to_numpy()})

    merged = pd.merge_asof(
        left.sort_values("ts"),
        right.sort_values("ts"),
        on="ts",
        direction="backward",
    )
    aligned = pd.Series(
        merged["htf_dir"].fillna(0).astype(int).to_numpy(),
        index=target_idx,
        name="htf_dir",
    )
    return aligned
