"""Telegram message to the owner (optional: needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)."""
from __future__ import annotations

import logging
import os

import httpx

log = logging.getLogger(__name__)


def send(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        return
    try:
        httpx.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": chat, "text": text,
                   "disable_web_page_preview": "true"}, timeout=20)
    except httpx.HTTPError as exc:
        log.warning("telegram failed: %s", exc)
