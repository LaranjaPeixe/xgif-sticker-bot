from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
from pathlib import Path

from telegram import Bot

from xgif.bot import build_application
from xgif.store import open_store


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        return re.sub(r"\d{5,}:[A-Za-z0-9_-]{20,}|bind_[A-Za-z0-9_-]{32}", "[redacted]", line)


def read_token() -> str:
    path = os.environ.get("BOT_TOKEN_FILE")
    token = Path(path).read_text().strip() if path else os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("请设置 BOT_TOKEN_FILE 或 BOT_TOKEN")
    return token


async def pair(token: str) -> None:
    store = open_store()
    if os.environ.get("BOT_OWNER_ID", "").strip() or store.owner() is not None:
        raise SystemExit("已设置主人，无需绑定。")
    async with Bot(token) as bot:
        print(f"https://t.me/{bot.username}?start={store.issue_ticket()}")


def main() -> None:
    os.umask(0o077)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(handlers=[handler], level=logging.INFO)
    for name in ("httpx", "httpcore", "telegram"):
        logging.getLogger(name).setLevel(logging.WARNING)
    token = read_token()
    if sys.argv[1:] == ["pair"]:
        asyncio.run(pair(token))
        return
    app = build_application(token)
    app.run_polling(
        allowed_updates=("message",),
        drop_pending_updates=False,
        bootstrap_retries=3,
        timeout=25,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.critical("Startup failed (%s)", type(exc).__name__)
        sys.exit(1)
