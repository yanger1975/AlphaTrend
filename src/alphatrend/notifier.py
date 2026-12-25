"""Telegram 日報格式化與推播模組。"""

import html
import logging
from typing import List, Optional

import requests

from src.alphatrend.scanner import AssetSignalStatus, DailyScanReport

logger = logging.getLogger(__name__)

MAX_TELEGRAM_LENGTH = 4096
TRUNCATION_MARKER = "…（已截斷）"


def _format_asset_lines(st: AssetSignalStatus) -> List[str]:
    """將單一標的狀態格式化為安全 HTML 行列（每行標籤成對閉合）。"""
    label = html.escape(st.label)
    weight_pct = st.weight * 100.0
    display_action = "CLOSED LONG" if st.action_today == "SELL" else st.action_today
    action_badge = f" [{html.escape(display_action)}]" if st.action_today in ("BUY", "SELL") else ""

    lines: List[str] = []
    if st.is_holding:
        lines.append(f"🟢 持倉中 <b>{label}</b>（{weight_pct:.0f}%）{action_badge}")
        entry_date_str = st.entry_date.isoformat() if st.entry_date else "N/A"
        entry_price_str = f"{st.entry_price:.2f}" if st.entry_price is not None else "N/A"
        pnl_str = f"{st.unrealized_pnl_pct * 100.0:+.2f}%" if st.unrealized_pnl_pct is not None else "N/A"
        lines.append(
            f"  收盤 {st.latest_close:.2f}｜開倉日 {entry_date_str}｜開倉價 {entry_price_str}｜損益 {pnl_str}"
        )
        if st.reference_note:
            lines.append(f"  出場參考：{html.escape(st.reference_note)}")
    else:
        cash_sym = html.escape(st.parked_symbol)
        cash_str = f"{cash_sym} {st.parked_close:.2f}" if st.parked_close is not None else f"{cash_sym} N/A"
        exit_str = st.last_exit_date.isoformat() if st.last_exit_date else "N/A"
        lines.append(f"🅿️ 停泊 <b>{cash_str}</b> ← <b>{label}</b>（{weight_pct:.0f}%）{action_badge}")
        lines.append(f"  標的收盤 {st.latest_close:.2f}｜上次平倉日 {exit_str}")
        if st.reference_note:
            lines.append(f"  進場參考：{html.escape(st.reference_note)}")
    return lines


def format_telegram_message(report: DailyScanReport, pages_url: Optional[str] = None) -> str:
    """產出 Telegram HTML 格式每日訊號日報，並以逐行截斷確保不超過 4096 字元且標籤完整。"""
    body_lines: List[str] = []

    rebal_label = (
        "每年再平衡提醒（本年首交易日）"
        if (report.rebalance_freq or "").upper() == "Y"
        else "每季再平衡提醒（本季首交易日）"
    )
    if report.has_action_today:
        body_lines.append("🚨 <b>AlphaTrend 今日訊號切換</b>")
        if report.is_rebalance_day:
            body_lines.append(f"⚖️ <b>{rebal_label}</b>")
    elif report.is_rebalance_day:
        body_lines.append(f"⚖️ <b>{rebal_label}</b>")
    else:
        body_lines.append("📊 <b>AlphaTrend 每日訊號日報</b>")

    body_lines.append(
        f"組合：{html.escape(report.portfolio_name)}｜基準日：{report.as_of_date.isoformat()}"
    )

    if report.is_stale:
        body_lines.append(f"⚠️ 資料可能過舊（as_of={report.as_of_date.isoformat()}）")

    cash_sym = html.escape(report.cash_symbol)
    cash_info = f"{cash_sym} {report.cash_close:.2f}" if report.cash_close is not None else f"{cash_sym} N/A"
    body_lines.append(f"停泊標的：{cash_info}")
    body_lines.append("")

    for st in report.statuses:
        body_lines.extend(_format_asset_lines(st))
        body_lines.append("")

    footer_lines: List[str] = []
    if pages_url:
        safe_url = html.escape(pages_url.strip())
        footer_lines.append(f'🌐 完整儀表板：<a href="{safe_url}">{safe_url}</a>')

    full_lines = body_lines + footer_lines
    full_text = "\n".join(full_lines).strip()
    if len(full_text) <= MAX_TELEGRAM_LENGTH:
        return full_text

    footer_block = ("\n" + "\n".join(footer_lines)) if footer_lines else ""
    reserve = len(TRUNCATION_MARKER) + 1 + len(footer_block)
    budget = MAX_TELEGRAM_LENGTH - reserve

    kept: List[str] = []
    current_len = 0
    for line in body_lines:
        extra = len(line) + (1 if kept else 0)
        if current_len + extra > budget:
            break
        kept.append(line)
        current_len += extra

    kept.append(TRUNCATION_MARKER)
    result = "\n".join(kept) + footer_block
    return result[:MAX_TELEGRAM_LENGTH]


def send_telegram_message(
    text: str,
    bot_token: Optional[str],
    chat_id: Optional[str],
    dry_run: bool = False,
    timeout: int = 15,
) -> bool:
    """發送 HTML 格式訊息至 Telegram Bot API；dry_run 模式不發送 HTTP。"""
    if dry_run:
        return True

    if not bot_token or not chat_id:
        logger.error("缺少 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，取消發送 Telegram 推播")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        response = requests.post(url, json=payload, timeout=timeout)
        response.raise_for_status()
        return True
    except requests.RequestException as exc:
        logger.error("Telegram 推播失敗: %s", type(exc).__name__)
        return False
