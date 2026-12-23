"""Resolve public X post links and download their media."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import MediaError

STATUS_LINK = re.compile(
    r"(?i)(?<![a-z0-9_./-])(?:https?://)?(?:(?:www|mobile|m)\.)?"
    r"(?:x|twitter)\.com/(?:i/web|[a-z0-9_]{1,30})/status(?:es)?/(\d{1,20})(?!\d)"
)
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024


def status_ids(text: str) -> list[str]:
    """Return unique post IDs in order of appearance."""
    return list(dict.fromkeys(m.group(1) for m in STATUS_LINK.finditer(text)))


def validate_media_url(address: str) -> None:
    try:
        parsed = urlsplit(address)
    except (ValueError, TypeError) as exc:
        raise MediaError("帖子返回了无效的视频地址") from exc
    if parsed.scheme != "https" or parsed.netloc.lower() not in {"video.twimg.com", "video.twimg.com:443"}:
        raise MediaError("帖子返回了无效的视频地址")


async def fetch_post_media(client: httpx.AsyncClient, post_id: str) -> list[str]:
    """Prefer animations, falling back to videos when there are no animations."""
    if not re.fullmatch(r"[0-9]{1,20}", post_id):
        raise MediaError("无效的帖子 ID")
    response = await client.get(
        f"https://api.fxtwitter.com/status/{post_id}",
        headers={"Accept": "application/json", "User-Agent": "XGIF-StickerBot/1.0"},
        follow_redirects=False,
    )
    if response.status_code == 429:
        raise MediaError("X 解析服务请求过多，请稍后重试")
    if response.status_code != 200:
        raise MediaError(f"X 解析服务返回 HTTP {response.status_code}")
    try:
        payload = response.json()
        tweet = payload["tweet"]
        media = tweet.get("media") or {}
        entries = media.get("all") or media.get("videos") or []
        gifs = [item for item in entries if item.get("type") in {"gif", "animated_gif"}]
        candidates = gifs or [item for item in entries if item.get("type") == "video"]
        addresses = list(dict.fromkeys(item["url"] for item in candidates if isinstance(item.get("url"), str)))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise MediaError("解析服务没有返回可用的媒体") from exc
    if str(tweet.get("id", "")) != post_id:
        raise MediaError("解析服务返回的帖子 ID 不一致")
    if not addresses:
        raise MediaError("这个帖子没有可转换的动图或视频")
    for address in addresses:
        validate_media_url(address)
    return addresses


async def download_video(client: httpx.AsyncClient, address: str, target: Path) -> None:
    validate_media_url(address)
    total = 0
    async with client.stream(
        "GET",
        address,
        headers={"Accept": "video/mp4,*/*", "Accept-Encoding": "identity"},
        follow_redirects=False,
        timeout=60,
    ) as response:
        if response.status_code != 200:
            raise MediaError(f"视频服务器返回 HTTP {response.status_code}")
        length = response.headers.get("content-length")
        if length and not length.isdecimal():
            raise MediaError("视频长度无效")
        if length and int(length) > MAX_DOWNLOAD_BYTES:
            raise MediaError("单个视频超过 64 MiB")
        with target.open("wb") as output:
            async for chunk in response.aiter_bytes(128 * 1024):
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise MediaError("单个视频超过 64 MiB")
                output.write(chunk)
    if total == 0:
        raise MediaError("下载到的文件为空")
