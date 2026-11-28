from __future__ import annotations

import json
import logging
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """Lightweight stdlib Telegram Bot API notifier (safe no-op when disabled/unconfigured)."""

    def __init__(self, enabled: bool = False, bot_token: str = "", chat_id: str = "") -> None:
        self.enabled = bool(enabled and bot_token and chat_id)
        self.bot_token = bot_token.strip()
        self.chat_id = str(chat_id).strip()

    def send_text(self, text: str) -> bool:
        if not self.enabled:
            logger.debug("[Telegram disabled] %s", text)
            return False
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = json.dumps({"chat_id": self.chat_id, "text": text}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            logger.warning("Gửi Telegram thất bại: %s", exc)
            return False

    def send_alert(self, message: str, image_path: Optional[str] = None) -> bool:
        suffix = f"\nẢnh bằng chứng: {image_path}" if image_path else ""
        return self.send_text(f"{message}{suffix}")

    def send_daily_summary(self, device_name: str, account_name: str, summary_lines: list[str]) -> bool:
        body = "\n".join(f"• {ln}" for ln in summary_lines if ln)
        text = f"[Báo cáo ngày] {device_name} ({account_name})\n{body}".strip()
        return self.send_text(text)
