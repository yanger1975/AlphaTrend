"""獨立輕量 yfinance 調整後 OHLCV 資料載入模組。"""

from datetime import date, datetime, timedelta
from typing import Optional

import pandas as pd
import yfinance as yf

REQUIRED_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def fetch_adjusted_ohlcv(
    symbol: str,
    lookback_days: int = 1825,
    end_date: Optional[str] = None,
) -> pd.DataFrame:
    """透過 yfinance(auto_adjust=True) 取得單一標的還原權息日線資料。

    Args:
        symbol: 標的代碼（例如 "QQQ"、"QLD"、"BOXX"）。
        lookback_days: 回溯日曆天數，預設 1825 天（約 5 年）以確保指標暖機穩定。
        end_date: 選填結束日期（含當日，`YYYY-MM-DD`）；省略時抓至最新收盤日。

    Returns:
        升冪 `DatetimeIndex`、欄位為 `Open/High/Low/Close/Volume` 且無 NaN/重複日期的 DataFrame。
    """
    if end_date is not None:
        anchor_date = datetime.strptime(end_date, "%Y-%m-%d").date()
        yf_end = (anchor_date + timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        anchor_date = date.today()
        yf_end = None

    start_str = (anchor_date - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    kwargs = {
        "start": start_str,
        "auto_adjust": True,
        "progress": False,
    }
    if yf_end is not None:
        kwargs["end"] = yf_end

    df = yf.download(symbol, **kwargs)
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
    cleaned = cleaned.sort_index()
    cleaned = cleaned[~cleaned.index.duplicated(keep="last")]
    cleaned = cleaned.dropna(subset=["Open", "High", "Low", "Close"])

    if cleaned.empty:
        raise ValueError(f"標的 {symbol} 清洗 NaN 後無有效 K 線資料")

    return cleaned
