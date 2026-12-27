"""獨立輕量 yfinance 調整後 OHLCV 資料載入與本機增量快取模組。"""

from datetime import date, datetime, timedelta
import logging
from pathlib import Path
import re
from typing import Optional, Union

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]
OVERLAP_DAYS = 5
ADJUSTMENT_DRIFT_TOL = 1e-4


def _clean_yf_dataframe(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """標準化 yfinance 回傳資料：扁平化 MultiIndex、排序、去重與清除 NaN。"""
    if df is None or df.empty:
        raise ValueError(f"無法自 yfinance 取得 {symbol} 的歷史資料（回傳為空）")

    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = df.columns.get_level_values(0)

    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"標的 {symbol} 缺少必要欄位: {missing}")

    cleaned = df[REQUIRED_COLUMNS].copy()
    cleaned.index = pd.to_datetime(cleaned.index)
    if cleaned.index.tz is not None:
        cleaned.index = cleaned.index.tz_localize(None)
    cleaned.index.name = "Date"
    cleaned = cleaned.sort_index()
    cleaned = cleaned[~cleaned.index.duplicated(keep="last")]
    cleaned = cleaned.dropna(subset=["Open", "High", "Low", "Close"])

    if cleaned.empty:
        raise ValueError(f"標的 {symbol} 清洗 NaN 後無有效 K 線資料")

    return cleaned


def _download_range(
    symbol: str,
    start_str: str,
    yf_end: Optional[str],
) -> pd.DataFrame:
    """呼叫 yfinance.download 並清洗回傳資料。"""
    kwargs = {
        "start": start_str,
        "auto_adjust": True,
        "progress": False,
    }
    if yf_end is not None:
        kwargs["end"] = yf_end

    raw = yf.download(symbol, **kwargs)
    return _clean_yf_dataframe(raw, symbol)


def _cache_path(cache_dir: Union[str, Path], symbol: str) -> Path:
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", symbol.strip().upper())
    return Path(cache_dir) / f"{safe_name}.csv"


def _load_cache(path: Path) -> Optional[pd.DataFrame]:
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path, index_col="Date", parse_dates=True)
        if df.empty or any(col not in df.columns for col in REQUIRED_COLUMNS):
            return None
        df = df[REQUIRED_COLUMNS].sort_index()
        df = df[~df.index.duplicated(keep="last")]
        df.index.name = "Date"
        return df
    except Exception as exc:
        logger.warning("讀取本機快取失敗（將改為重新下載）%s：%s", path, exc)
        return None


def _save_cache(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    to_save = df[REQUIRED_COLUMNS].copy()
    to_save.index.name = "Date"
    to_save.to_csv(path, date_format="%Y-%m-%d", lineterminator="\r\n")


def _has_adjustment_drift(cached: pd.DataFrame, inc: pd.DataFrame) -> bool:
    """比對重疊交易日收盤價是否因配息／拆股溯及調整而偏移。"""
    overlap = cached.index.intersection(inc.index)
    if len(overlap) == 0:
        return False
    old_c = cached.loc[overlap, "Close"].astype(float)
    new_c = inc.loc[overlap, "Close"].astype(float)
    valid = old_c > 0.0
    if not valid.any():
        return False
    rel_diff = ((new_c[valid] - old_c[valid]).abs() / old_c[valid]).max()
    return bool(rel_diff > ADJUSTMENT_DRIFT_TOL)


def fetch_adjusted_ohlcv(
    symbol: str,
    lookback_days: int = 1825,
    end_date: Optional[str] = None,
    cache_dir: Optional[Union[str, Path]] = None,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """透過 yfinance(auto_adjust=True) 取得單一標的還原權息日線資料，支援本機增量 CSV 快取。

    Args:
        symbol: 標的代碼（例如 "QQQ"、"QLD"、"BOXX"）。
        lookback_days: 回溯日曆天數，預設 1825 天（約 5 年）以確保指標暖機穩定。
        end_date: 選填結束日期（含當日，`YYYY-MM-DD`）；省略時抓至最新收盤日。
        cache_dir: 選填本機快取目錄（例如 `data`）；設定時僅增量抓取最新缺少資料，
            並於偵測到配息／拆股溯及調整時自動重抓完整序列以維持還原權息一致性。
        force_refresh: 若為 True，忽略既有快取強制重新下載並覆寫快取。

    Returns:
        升冪 `DatetimeIndex`、欄位為 `Open/High/Low/Close/Volume` 且無 NaN/重複日期的 DataFrame。
    """
    if end_date is not None:
        anchor_date = datetime.strptime(end_date, "%Y-%m-%d").date()
        yf_end = (anchor_date + timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        anchor_date = date.today()
        yf_end = None

    full_start_str = (anchor_date - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    if cache_dir is None:
        return _download_range(symbol, full_start_str, yf_end)

    path = _cache_path(cache_dir, symbol)
    cached = None if force_refresh else _load_cache(path)

    if cached is None:
        full_df = _download_range(symbol, full_start_str, yf_end)
        _save_cache(path, full_df)
        return full_df

    cached_last = pd.Timestamp(cached.index[-1]).date()
    if cached_last >= anchor_date:
        return cached.loc[: pd.Timestamp(anchor_date)] if end_date is not None else cached

    overlap_start = (cached_last - timedelta(days=OVERLAP_DAYS)).strftime("%Y-%m-%d")
    try:
        inc_df = _download_range(symbol, overlap_start, yf_end)
    except ValueError:
        logger.info("標的 %s 增量區間無新 K 線，沿用本機快取（至 %s）", symbol, cached_last)
        return cached

    if _has_adjustment_drift(cached, inc_df):
        logger.info("標的 %s 偵測到除權息／拆股溯及調整，自動重抓完整區間更新快取", symbol)
        full_df = _download_range(symbol, full_start_str, yf_end)
        _save_cache(path, full_df)
        return full_df

    merged = pd.concat([cached, inc_df])
    merged = merged[~merged.index.duplicated(keep="last")].sort_index()
    merged.index.name = "Date"
    _save_cache(path, merged)
    return merged.loc[: pd.Timestamp(anchor_date)] if end_date is not None else merged
