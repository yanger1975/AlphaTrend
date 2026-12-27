"""AlphaTrend 每日訊號掃描、儀表板產出與 Telegram 推播主入口。"""

import argparse
import logging
import os
from pathlib import Path
import sys
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd

from src.alphatrend.dashboard import write_dashboard_site
from src.alphatrend.data_fetcher import fetch_adjusted_ohlcv
from src.alphatrend.notifier import format_telegram_message, send_telegram_message
from src.alphatrend.portfolio_loader import load_portfolio_settings
from src.alphatrend.scanner import scan_portfolio_signals

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="執行 AlphaTrend 每日多資產訊號掃描，產出靜態儀表板並推播 Telegram 日報。",
    )
    parser.add_argument(
        "--config",
        default=str(REPO_ROOT / "config" / "portfolio.json"),
        help="投資組合 JSON 設定檔路徑（預設：config/portfolio.json）",
    )
    parser.add_argument(
        "--output-dir",
        default=str(REPO_ROOT / "site"),
        help="GitHub Pages 靜態輸出目錄（預設：site）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="僅於終端機預覽 Telegram 日報與產出 HTML，不發送實際 HTTP 推播",
    )
    parser.add_argument(
        "--pages-url",
        default=None,
        help="GitHub Pages 儀表板網址（優先於環境變數 PAGES_URL）",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=1825,
        help="歷史價格回溯日曆天數（預設：1825）",
    )
    parser.add_argument(
        "--cache-dir",
        default=str(REPO_ROOT / "data"),
        help="本機股價 CSV 增量快取目錄（預設：data）",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="停用本機快取，每次皆直接從 yfinance 下載完整歷史資料",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """主執行函式。退出碼：0=成功、1=核心標的抓取失敗、2=Telegram 推播失敗（站台已產出）。"""
    args = build_parser().parse_args(argv)
    settings = load_portfolio_settings(args.config)

    required_symbols = []
    for asset in settings.assets:
        if asset.symbol not in required_symbols:
            required_symbols.append(asset.symbol)
        if asset.signal_symbol and asset.signal_symbol not in required_symbols:
            required_symbols.append(asset.signal_symbol)

    cache_dir = None if args.no_cache else args.cache_dir
    price_map: Dict[str, pd.DataFrame] = {}
    for sym in required_symbols:
        try:
            price_map[sym] = fetch_adjusted_ohlcv(
                sym,
                lookback_days=args.lookback_days,
                cache_dir=cache_dir,
            )
        except Exception as exc:
            logger.error("核心標的 %s 資料抓取失敗：%s", sym, exc)
            return 1

    if settings.cash_symbol and settings.cash_symbol not in price_map:
        try:
            price_map[settings.cash_symbol] = fetch_adjusted_ohlcv(
                settings.cash_symbol,
                lookback_days=args.lookback_days,
                cache_dir=cache_dir,
            )
        except Exception as exc:
            logger.warning("停泊標的 %s 資料抓取失敗，將降級為 N/A：%s", settings.cash_symbol, exc)

    report = scan_portfolio_signals(settings, price_map)
    index_path = write_dashboard_site(report, args.output_dir)
    logger.info("已產出儀表板：%s", index_path)

    pages_url = args.pages_url or os.environ.get("PAGES_URL") or None
    message = format_telegram_message(report, pages_url=pages_url)

    if args.dry_run:
        try:
            print(message)
        except UnicodeEncodeError:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
                print(message)
            else:
                sys.stdout.write(message.encode("utf-8", errors="replace").decode("ascii", errors="replace") + "\n")
        return 0

    sent = send_telegram_message(
        text=message,
        bot_token=os.environ.get("TELEGRAM_BOT_TOKEN"),
        chat_id=os.environ.get("TELEGRAM_CHAT_ID"),
        dry_run=False,
    )
    if not sent:
        logger.error("Telegram 推播失敗（站台已產出），回傳退出碼 2")
        return 2

    logger.info("Telegram 推播完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
