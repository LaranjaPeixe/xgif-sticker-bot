"""Owner binding, private chat commands and preferences."""

from __future__ import annotations

import logging

from telegram import BotCommandScopeChat, Update
from telegram.constants import ChatType
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from .converter import PROFILES

LOG = logging.getLogger(__name__)
MODE_NAMES = {
    "quality": "画质优先",
    "balanced": "均衡",
    "fast": "性能优先",
    "small": "大小优先",
}
COMMANDS = [
    ("pack", "查看当前贴纸包"),
    ("newpack", "下一张贴纸开始新包"),
    ("square", "切换居中裁方形"),
    ("mode", "选择画质、速度或大小"),
    ("emoji", "设置默认关联的 emoji"),
    ("help", "使用说明"),
]


def user_id(update: Update) -> int:
    user = update.effective_user
    if user is None:
        raise ValueError("无法识别 Telegram 用户")
    return user.id


def is_owner(context: ContextTypes.DEFAULT_TYPE, uid: int) -> bool:
    owner = context.application.bot_data["owner_id"]
    return owner is not None and uid == owner


def settings(context: ContextTypes.DEFAULT_TYPE) -> dict:
    data = context.application.bot_data
    return data["store"].get(data["owner_id"])


async def ensure_private(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    message = update.effective_message
    if message is None or message.chat.type != ChatType.PRIVATE or update.effective_user is None:
        return False
    uid = user_id(update)
    if not is_owner(context, uid):
        await message.reply_text("仅限主人使用。")
        return False
    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or update.effective_user is None or message.chat.type != ChatType.PRIVATE:
        return
    uid = update.effective_user.id
    data = context.application.bot_data
    bound = False
    if data["owner_id"] is None:
        ticket = context.args[0] if len(context.args) == 1 else ""
        if not data["store"].claim(uid, ticket):
            await message.reply_text("请通过绑定链接打开机器人。")
            return
        data["owner_id"] = uid
        bound = True
        LOG.info("Owner paired")
    if not await ensure_private(update, context):
        return
    await message.reply_text(
        ("已绑定。" if bound else "")
        + "发 X 链接或视频制作贴纸，/pack 查看贴纸包，/help 查看命令。"
    )
    try:
        await context.bot.set_my_commands(COMMANDS, scope=BotCommandScopeChat(uid))
    except TelegramError as exc:
        LOG.warning("Menu update failed (%s)", type(exc).__name__)


async def identify(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat.type != ChatType.PRIVATE:
        return
    await update.effective_message.reply_text(
        f"你的 Telegram ID：{user_id(update)}"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update, context):
        return
    await update.effective_message.reply_text(
        "/newpack [标题]  下一张贴纸创建一个新的个人贴纸包\n"
        "/pack  查看贴纸包链接\n"
        "/square  切换中心裁剪为 1:1\n"
        "/mode [quality|balanced|fast|small]  转换模式\n"
        "/emoji [emoji]  设置贴纸关联的 emoji\n"
        "一次可发多条 X 链接，也可上传 20 MB 以内的 MP4 / WebM。",
    )


async def new_pack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update, context):
        return
    uid = user_id(update)
    title = " ".join(context.args).strip() or context.application.bot_data["store"].default_title
    title = "".join(c for c in title if c.isprintable()).strip()[:64]
    if not title:
        await update.effective_message.reply_text("标题不能为空。")
        return
    context.application.bot_data["store"].new_pack(uid, title)
    await update.effective_message.reply_text(
        f"下一张贴纸将创建新包「{title}」。"
    )


async def show_pack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update, context):
        return
    prefs = settings(context)
    name = prefs["pack_name"]
    if not name:
        await update.effective_message.reply_text(
            f"当前标题：{prefs['pack_title']}\n发一条 X 链接，我会创建贴纸包。",
        )
        return
    await update.effective_message.reply_text(f"你的贴纸包：\nhttps://t.me/addstickers/{name}")


async def square_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update, context):
        return
    uid = user_id(update)
    prefs = settings(context)
    enabled = not bool(prefs["square"])
    context.application.bot_data["store"].set_option(uid, "square", int(enabled))
    await update.effective_message.reply_text(
        "已开启 1:1 居中裁剪。" if enabled else "已关闭方形裁剪，保留原画面比例。"
    )


async def mode_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update, context):
        return
    uid = user_id(update)
    if not context.args:
        prefs = settings(context)
        modes = "\n".join(f"/mode {key}  {MODE_NAMES[key]}" for key in PROFILES)
        await update.effective_message.reply_text(
            f"当前使用{MODE_NAMES[prefs['mode']]}模式\n{modes}"
        )
        return
    choice = context.args[0].lower()
    if choice not in PROFILES:
        await update.effective_message.reply_text("可选 quality、balanced、fast、small。")
        return
    context.application.bot_data["store"].set_option(uid, "mode", choice)
    await update.effective_message.reply_text(f"转换模式已设为：{MODE_NAMES[choice]}。")


async def emoji_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update, context):
        return
    value = " ".join(context.args).strip() if context.args else "✨"
    if not value or len(value) > 16 or value.isascii() or any(c.isspace() for c in value):
        await update.effective_message.reply_text("发一个 emoji，例如 /emoji ✨")
        return
    context.application.bot_data["store"].set_option(user_id(update), "emoji", value)
    await update.effective_message.reply_text(f"新贴纸默认关联 {value}。")
