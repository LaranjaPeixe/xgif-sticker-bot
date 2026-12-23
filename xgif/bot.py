"""Wire Telegram updates to the resolver, converter and sticker sets."""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

import httpx
from telegram import Update
from telegram.error import BadRequest, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from . import MediaError, commands
from .converter import MAX_STICKER_BYTES, make_sticker
from .packs import add_to_user_pack
from .resolver import download_video, fetch_post_media, status_ids
from .store import open_store

LOG = logging.getLogger(__name__)
MAX_TELEGRAM_BYTES = 20 * 1024 * 1024
HANDLED_ERRORS = (MediaError, TelegramError, OSError, httpx.HTTPError)


async def convert_and_add(
    context: ContextTypes.DEFAULT_TYPE,
    uid: int,
    source: Path,
) -> tuple[str, dict[str, int | float], bool]:
    data = context.application.bot_data
    prefs = data["store"].get(uid)
    with tempfile.TemporaryDirectory(prefix="xgif-") as temporary:
        destination = Path(temporary) / "sticker.webm"
        details = await make_sticker(
            source=source,
            destination=destination,
            mode=prefs["mode"],
            square=bool(prefs["square"]),
            ffmpeg=data["ffmpeg"],
            ffprobe=data["ffprobe"],
        )
        if destination.stat().st_size > MAX_STICKER_BYTES:
            raise MediaError("转换结果超过 256 KB")
        name, created = await add_to_user_pack(
            context.bot,
            data["store"],
            uid,
            destination,
            prefs["emoji"],
        )
    return name, details, created


def friendly_error(exc: Exception) -> str:
    LOG.warning("Media request failed (%s)", type(exc).__name__)
    if isinstance(exc, MediaError):
        return str(exc)[:160]
    if isinstance(exc, RetryAfter):
        return "Telegram 限流，请稍后重试。"
    if isinstance(exc, BadRequest):
        if "EMOJI" in str(exc).upper():
            return "关联表情无效，请发 /emoji ✨ 后重试。"
        return "Telegram 拒绝了文件或贴纸包，请检查格式、标题和关联表情。"
    if isinstance(exc, TelegramError):
        return "Telegram 请求失败，可先用 /pack 查看是否已添加。"
    if isinstance(exc, httpx.HTTPError):
        return "下载超时或网络出错，请稍后重试。"
    return "临时文件处理失败，请稍后重试。"


async def process_x_link(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    post_id: str,
) -> None:
    uid = commands.user_id(update)
    progress = await update.effective_message.reply_text(f"正在解析 X 帖子 {post_id}…")
    client: httpx.AsyncClient = context.application.bot_data["http"]
    try:
        addresses = await fetch_post_media(client, post_id)
    except HANDLED_ERRORS as exc:
        await progress.edit_text(f"处理失败：{friendly_error(exc)}")
        return
    if len(addresses) > 1:
        await progress.edit_text(f"找到 {len(addresses)} 项，正在转换并加入贴纸包…")
    errors = []
    packs = []
    accelerated = 0
    for index, address in enumerate(addresses, start=1):
        try:
            with tempfile.TemporaryDirectory(prefix="xgif-download-") as temporary:
                source = Path(temporary) / "input.mp4"
                await download_video(client, address, source)
                name, details, _ = await convert_and_add(context, uid, source)
            packs.append(name)
            accelerated += int(details["accelerated"])
        except HANDLED_ERRORS as exc:
            errors.append(f"第 {index} 项：{friendly_error(exc)}")
    lines = [f"已处理 {len(packs)}/{len(addresses)} 项。"]
    lines.extend(f"https://t.me/addstickers/{name}" for name in dict.fromkeys(packs))
    if accelerated:
        lines.append(f"{accelerated} 项超过 3 秒，已整段加速。")
    lines.extend(errors)
    await progress.edit_text("\n".join(lines)[:4000])


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await commands.ensure_private(update, context):
        return
    message = update.effective_message
    ids = status_ids(message.text or "")
    if not ids:
        await message.reply_text("直接粘贴 X 帖子链接，或发送 MP4 / WebM 文件。")
        return
    for post_id in ids:
        await process_x_link(update, context, post_id)


async def handle_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await commands.ensure_private(update, context):
        return
    message = update.effective_message
    media = message.video or message.animation or message.document
    if media is None:
        return
    if media.file_size is not None and media.file_size > MAX_TELEGRAM_BYTES:
        await message.reply_text("Telegram 机器人最多能下载 20 MB 的文件，也可以直接发 X 链接。")
        return
    progress = await message.reply_text("正在下载并转换视频…")
    try:
        telegram_file = await context.bot.get_file(media.file_id)
        suffix = Path(getattr(media, "file_name", "") or "input.mp4").suffix.lower()
        if suffix not in {".mp4", ".m4v", ".mov", ".webm", ".mkv"}:
            suffix = ".mp4"
        with tempfile.TemporaryDirectory(prefix="xgif-upload-") as temporary:
            source = Path(temporary) / f"input{suffix}"
            await telegram_file.download_to_drive(custom_path=source, read_timeout=90)
            name, details, created = await convert_and_add(context, commands.user_id(update), source)
            label = "已创建个人贴纸包" if created else "已加入个人贴纸包"
            extra = "，整段加速到 3 秒内" if details["accelerated"] else ""
            await progress.edit_text(
                f"{label}{extra}。\nhttps://t.me/addstickers/{name}"
            )
    except HANDLED_ERRORS as exc:
        await progress.edit_text(f"处理失败：{friendly_error(exc)}")


async def post_init(application: Application) -> None:
    store = open_store()
    owner_text = os.environ.get("BOT_OWNER_ID", "").strip()
    if owner_text:
        if not owner_text.isdecimal() or int(owner_text) <= 0:
            raise RuntimeError("BOT_OWNER_ID 必须是 Telegram 数字用户 ID")
        store.configure_owner(int(owner_text))
    application.bot_data["owner_id"] = store.owner()
    application.bot_data["store"] = store
    application.bot_data["ffmpeg"] = os.environ.get("FFMPEG", "ffmpeg")
    application.bot_data["ffprobe"] = os.environ.get("FFPROBE", "ffprobe")
    application.bot_data["http"] = httpx.AsyncClient(
        timeout=httpx.Timeout(35, connect=12),
        follow_redirects=False,
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    )
    LOG.info("XGIF ready as @%s, paired=%s", application.bot.username, store.owner() is not None)


async def post_shutdown(application: Application) -> None:
    client = application.bot_data.get("http")
    if client is not None:
        await client.aclose()


async def log_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    LOG.error("Telegram request failed (%s)", type(context.error).__name__)


def build_application(token: str) -> Application:
    app = (
        Application.builder()
        .token(token)
        .connect_timeout(15)
        .read_timeout(25)
        .write_timeout(25)
        .get_updates_connect_timeout(15)
        .get_updates_read_timeout(20)
        .concurrent_updates(False)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.add_error_handler(log_error)
    app.add_handler(CommandHandler("start", commands.start))
    app.add_handler(CommandHandler("id", commands.identify))
    app.add_handler(CommandHandler("help", commands.help_command))
    app.add_handler(CommandHandler("newpack", commands.new_pack))
    app.add_handler(CommandHandler("pack", commands.show_pack))
    app.add_handler(CommandHandler("square", commands.square_mode))
    app.add_handler(CommandHandler("mode", commands.mode_command))
    app.add_handler(CommandHandler("emoji", commands.emoji_command))
    app.add_handler(
        MessageHandler(
            filters.Document.ALL | filters.VIDEO | filters.ANIMATION,
            handle_upload,
        )
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    return app
