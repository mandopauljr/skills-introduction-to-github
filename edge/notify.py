"""Send alerts to your phone: Discord webhook and/or Telegram bot."""
from __future__ import annotations

import os

from .common import HTTP, log


def _chunks(lines: list[str], limit: int) -> list[str]:
    out, cur = [], ""
    for line in lines:
        line = line[: limit - 10]
        if len(cur) + len(line) + 2 > limit:
            out.append(cur)
            cur = ""
        cur += line + "\n\n"
    if cur:
        out.append(cur)
    return out


def send(title: str, lines: list[str]) -> None:
    if not lines:
        return
    msgs = _chunks([f"**{title}**"] + lines, 1900)
    hook = os.environ.get("DISCORD_WEBHOOK_URL")
    if hook:
        for m in msgs:
            try:
                HTTP.post(hook, json={"content": m}, timeout=15).raise_for_status()
            except Exception as e:
                log.warning("discord failed: %s", e)
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        for m in msgs:
            try:
                HTTP.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": m.replace("**", ""),
                                "disable_web_page_preview": True}, timeout=15).raise_for_status()
            except Exception as e:
                log.warning("telegram failed: %s", e)
    if not hook and not (token and chat):
        log.info("no alert channel set; alerts only in report")
