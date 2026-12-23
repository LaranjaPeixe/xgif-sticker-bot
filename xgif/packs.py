"""Create, append to and roll over personal Telegram sticker sets."""

from __future__ import annotations

import re
import secrets
from pathlib import Path

from telegram import Bot, InputFile, InputSticker
from telegram.error import BadRequest

from . import MediaError
from .store import Store

MAX_SET_SIZE = 120


def make_pack_name(bot_username: str) -> str:
    return f"xgif_{secrets.token_hex(8)}_by_{bot_username.lower()}"


def video_sticker(file: Path, emoji: str) -> InputSticker:
    # InputSticker(Path) serializes as file://. The hosted Bot API needs an attachment.
    upload = InputFile(file.read_bytes(), filename="sticker.webm", attach=True)
    return InputSticker(sticker=upload, emoji_list=[emoji], format="video")


def next_title(title: str) -> str:
    match = re.fullmatch(r"(.*) · (\d{1,5})", title)
    base, number = (match[1], int(match[2]) + 1) if match else (title, 2)
    suffix = f" · {number}"
    return base[:64 - len(suffix)] + suffix


async def _create_pack(
    bot: Bot,
    store: Store,
    uid: int,
    title: str,
    sticker: InputSticker,
) -> str:
    for _ in range(5):
        name = make_pack_name(bot.username)
        try:
            await bot.create_new_sticker_set(
                user_id=uid,
                name=name,
                title=title,
                stickers=[sticker],
                sticker_type="regular",
            )
            store.save_pack(uid, name, title)
            return name
        except BadRequest as exc:
            if not any(s in str(exc).upper() for s in ("STICKERSET_NAME_OCCUPIED", "NAME IS ALREADY OCCUPIED")):
                raise
    raise MediaError("无法生成唯一的贴纸包名称，请再试一次")


async def add_to_user_pack(
    bot: Bot,
    store: Store,
    uid: int,
    file: Path,
    emoji: str,
) -> tuple[str, bool]:
    prefs = store.get(uid)
    name = prefs["pack_name"]
    title = prefs["pack_title"]
    sticker = video_sticker(file, emoji)
    if name:
        try:
            pack = await bot.get_sticker_set(name)
            if len(pack.stickers) < MAX_SET_SIZE:
                await bot.add_sticker_to_set(user_id=uid, name=name, sticker=sticker)
                return name, False
            title = next_title(title)
        except BadRequest as exc:
            reason = str(exc).upper()
            if "STICKERSET_FULL" in reason or "STICKER SET IS FULL" in reason:
                title = next_title(title)
            elif not any(s in reason for s in ("STICKERSET_INVALID", "STICKER SET NOT FOUND", "STICKER SET IS INVALID")):
                raise
    return await _create_pack(bot, store, uid, title, sticker), True
