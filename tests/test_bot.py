"""Offline checks, including the actual python-telegram-bot multipart encoder."""
import json
import logging
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from telegram import Bot
from telegram.request import BaseRequest

from main import RedactingFormatter
from xgif import bot, commands, packs
from xgif.store import Store


class TelegramFixture(BaseRequest):
    read_timeout = 5

    def __init__(self):
        self.uploads = []
        self.count = 1

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **kwargs):
        api = url.rsplit("/", 1)[-1]
        fields = request_data.json_parameters
        if api == "getMe":
            result = dict(id=123, first_name="XGIF", username="test_bot", is_bot=True)
        elif api == "getStickerSet":
            sticker = dict(file_id="f", file_unique_id="u", width=512, height=288,
                           type="regular", is_video=True, is_animated=False)
            result = dict(name=fields["name"], title="My Pack", sticker_type="regular",
                          stickers=[sticker] * self.count)
        elif api in ("createNewStickerSet", "addStickerToSet"):
            self.uploads.append((api, fields, request_data.multipart_data))
            result = True
        else:
            raise AssertionError(api)
        return 200, json.dumps({"ok": True, "result": result}).encode()


class BotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.store = Store(self.path, "My Pack")
        self.data = {"store": self.store, "owner_id": None}
        self.ctx = SimpleNamespace(application=SimpleNamespace(bot_data=self.data),
                                   bot=AsyncMock(), args=[])
        self.message = SimpleNamespace(chat=SimpleNamespace(type="private"), reply_text=AsyncMock())
        self.update = SimpleNamespace(effective_message=self.message, effective_user=SimpleNamespace(id=456))

    async def test_binding_and_commands(self):
        old = self.store.issue_ticket()
        ticket = self.store.issue_ticket()
        self.assertFalse(self.store.claim(456, old))
        self.ctx.args = [ticket]
        self.message.chat.type = "group"
        await commands.start(self.update, self.ctx)
        self.assertIsNone(self.store.owner())
        self.message.chat.type = "private"
        await commands.start(self.update, self.ctx)
        self.assertEqual(self.store.owner(), 456)
        self.assertFalse(self.store.claim(457, ticket))
        with self.assertRaises(ValueError):
            self.store.issue_ticket()
        self.ctx.args = []
        await commands.show_pack(self.update, self.ctx)
        await commands.mode_command(self.update, self.ctx)
        await commands.square_mode(self.update, self.ctx)
        self.ctx.args = ["quality"]
        await commands.mode_command(self.update, self.ctx)
        self.ctx.args = ["❤️"]
        await commands.emoji_command(self.update, self.ctx)
        self.ctx.args = ["测试包"]
        await commands.new_pack(self.update, self.ctx)
        self.update.effective_user.id = 457
        await commands.square_mode(self.update, self.ctx)
        reopened = Store(self.path, "My Pack")
        self.assertEqual(reopened.owner(), 456)
        prefs = reopened.get(456)
        self.assertEqual([prefs[k] for k in ("square", "emoji", "mode", "pack_title")],
                         [1, "❤️", "quality", "测试包"])

    def test_expired_ticket(self):
        ticket = self.store.issue_ticket()
        with self.store.connect() as db:
            db.execute("UPDATE binding SET expires_at = unixepoch()-1")
        self.assertFalse(self.store.claim(456, ticket))

    async def test_post_to_sticker(self):
        source = self.path / "sample.mp4"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc2=s=120x60:rate=12:d=4", "-c:v", "libx264", source,
        ], check=True)
        media_url = "https://video.twimg.com/sample.mp4"
        requests = []

        def resolve(request):
            requests.append(str(request.url))
            if request.url == "https://api.fxtwitter.com/status/42":
                media = {"videos": [{"type": "video", "url": media_url}]}
                return httpx.Response(200, json={"tweet": {"id": "42", "media": media}})
            self.assertEqual(request.url, media_url)
            return httpx.Response(200, content=source.read_bytes())

        self.message.text = "https://x.com/i/status/42 twitter.com/u/status/42"
        self.data.update(owner_id=456, ffmpeg="ffmpeg", ffprobe="ffprobe")
        api = TelegramFixture()
        async with (
            Bot("123:test", request=api) as client,
            httpx.AsyncClient(transport=httpx.MockTransport(resolve)) as http,
        ):
            self.ctx.bot = client
            self.data["http"] = http
            await bot.handle_text(self.update, self.ctx)

        self.assertEqual(requests, ["https://api.fxtwitter.com/status/42", media_url])
        self.assertEqual(len(api.uploads), 1)
        method, fields, files = api.uploads[0]
        self.assertEqual(method, "createNewStickerSet")
        self.assertEqual(fields["name"], self.store.get(456)["pack_name"])
        _, content, mime = next(iter(files.values()))
        self.assertEqual(mime, "video/webm")
        self.assertTrue(content.startswith(bytes.fromhex("1a45dfa3")))
        result = self.message.reply_text.return_value.edit_text.await_args.args[0]
        self.assertIn("https://t.me/addstickers/" + fields["name"], result)
        self.assertIn("加速", result)

    async def test_multipart_create_append_and_rollover(self):
        path = self.path / "sticker.webm"
        path.write_bytes(b"sample attachment")
        fixture = TelegramFixture()
        async with Bot("123:test", request=fixture) as client:
            first, created = await packs.add_to_user_pack(client, self.store, 456, path, "✨")
            self.assertTrue(created)
            self.assertRegex(first, r"^xgif_[a-f0-9]{16}_by_test_bot$")
            self.assertEqual((first, False), await packs.add_to_user_pack(client, self.store, 456, path, "✨"))
            fixture.count = 120
            second, created = await packs.add_to_user_pack(client, self.store, 456, path, "✨")
            self.assertTrue(created)
            self.assertNotEqual(first, second)
            self.assertEqual(self.store.get(456)["pack_title"], "My Pack · 2")
        self.assertEqual([m for m, _, _ in fixture.uploads],
                         ["createNewStickerSet", "addStickerToSet", "createNewStickerSet"])
        for _, fields, files in fixture.uploads:
            self.assertEqual(str(fields["user_id"]), "456")
            sticker = json.loads(fields["stickers"])[0] if "stickers" in fields else json.loads(fields["sticker"])
            self.assertEqual(sticker["format"], "video")
            self.assertEqual(sticker["emoji_list"], ["✨"])
            self.assertTrue(sticker["sticker"].startswith("attach://"))
            name = sticker["sticker"].removeprefix("attach://")
            self.assertEqual(files[name], ("sticker.webm", path.read_bytes(), "video/webm"))

    def test_log_redaction(self):
        value = "12345678:" + "a" * 35
        ticket = "bind_" + "x" * 32
        record = logging.LogRecord("test", 20, "", 0, "%s %s", (value, ticket), None)
        self.assertEqual(RedactingFormatter().format(record), "[redacted] [redacted]")
