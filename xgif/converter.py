"""Encode silent VP9 WebM stickers using FFprobe and FFmpeg."""

from __future__ import annotations

import asyncio
import json
import math
from fractions import Fraction
from pathlib import Path

from . import MediaError

PROFILES = {
    "quality": {"fps": 30, "bitrate": 500_000, "cpu": 3},
    "balanced": {"fps": 24, "bitrate": 320_000, "cpu": 5},
    "fast": {"fps": 18, "bitrate": 220_000, "cpu": 7},
    "small": {"fps": 12, "bitrate": 130_000, "cpu": 8},
}
MAX_STICKER_BYTES = 256_000
MAX_SOURCE_SECONDS = 600


async def _run(*command: str, timeout: int = 180) -> tuple[int, bytes, bytes]:
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                process.kill()
            await process.communicate()
            raise
        return process.returncode, stdout, stderr
    except FileNotFoundError as exc:
        raise MediaError("服务器上找不到 FFmpeg，请检查容器镜像") from exc
    except asyncio.TimeoutError as exc:
        raise MediaError("视频转换超时，请试试大小优先") from exc


async def _probe(source: Path, ffprobe: str) -> tuple[float, Fraction]:
    code, stdout, _ = await _run(
        ffprobe,
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "mov,matroska,webm,gif",
        "-select_streams",
        "v:0",
        "-show_entries",
        "format=duration:stream=avg_frame_rate,r_frame_rate,width,height,duration",
        "-of",
        "json",
        str(source),
        timeout=30,
    )
    if code:
        raise MediaError("无法读取视频，请上传 MP4 或 WebM 文件。")
    try:
        data = json.loads(stdout)
        stream = data["streams"][0]
        if stream["width"] * stream["height"] > 4096 * 2160:
            raise MediaError("视频分辨率过大，请先缩小到 4K 以内。")
        duration = float(stream.get("duration") or data.get("format", {}).get("duration") or 0)
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError
        rate = Fraction(24)
        for key in ("avg_frame_rate", "r_frame_rate"):
            if stream.get(key) not in (None, "0/0", "0/1"):
                rate = Fraction(stream[key])
                break
        return duration, rate
    except (ValueError, KeyError, IndexError, ZeroDivisionError) as exc:
        raise MediaError("无法读取视频时长或帧率") from exc


def _filter(speed: float, fps: int, square: bool, emoji: bool) -> str:
    filters = ["settb=AVTB", f"setpts=(PTS-STARTPTS)*{speed:.10f}", f"fps={fps}"]
    if square:
        filters.append(
            r"crop=min(iw\,ih):min(iw\,ih):(iw-ow)/2:(ih-oh)/2"
        )
    if emoji:
        filters.extend(
            [
                "scale=100:100:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "pad=100:100:(ow-iw)/2:(oh-ih)/2:color=black",
            ]
        )
    else:
        filters.append(
            "scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2"
        )
    filters.append("setsar=1")
    return ",".join(filters)


async def make_sticker(
    source: Path,
    destination: Path,
    mode: str = "balanced",
    square: bool = False,
    emoji: bool = False,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
) -> dict[str, int | float]:
    if mode not in PROFILES:
        raise MediaError("未知转换模式")
    duration, source_rate = await _probe(source, ffprobe)
    if duration > MAX_SOURCE_SECONDS:
        raise MediaError("视频超过 10 分钟")
    profile = PROFILES[mode]
    try:
        input_fps = max(1, int(source_rate))
    except (ValueError, OverflowError):
        input_fps = profile["fps"]
    first_fps = max(6, min(profile["fps"], round(input_fps * max(1, duration / 3))))
    base_rate = profile["bitrate"]
    for attempt in range(7):
        fps = max(6, round(first_fps * 0.8 ** max(0, attempt - 1)))
        bitrate = max(24_000, int(base_rate * (0.68**attempt)))
        # Matroska rounds timestamps and the last frame duration separately to ms.
        # At 16 fps, 48 frames can be reported as 3.001 seconds.
        frames = 3 * fps - int(2 * (1000 % fps) == fps)
        speed = min(1.0, frames / (duration * fps))
        filters = _filter(speed, fps, square, emoji)
        code, _, _ = await _run(
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,matroska,webm,gif",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-map_metadata",
            "-1",
            "-vf",
            filters,
            "-frames:v",
            str(frames),
            "-c:v",
            "libvpx-vp9",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-deadline",
            "good",
            "-cpu-used",
            str(profile["cpu"]),
            "-row-mt",
            "1",
            "-lag-in-frames",
            "0",
            "-auto-alt-ref",
            "0",
            "-b:v",
            str(bitrate),
            "-maxrate",
            str(bitrate),
            "-bufsize",
            str(max(bitrate, bitrate * 2)),
            "-f",
            "webm",
            str(destination),
            timeout=180,
        )
        if code or not destination.is_file() or not destination.stat().st_size:
            destination.unlink(missing_ok=True)
            raise MediaError("转换失败，请检查源视频或换一个文件。")
        if destination.stat().st_size <= MAX_STICKER_BYTES:
            return {
                "bytes": destination.stat().st_size,
                "duration": min(frames / fps, duration),
                "fps": fps,
                "accelerated": duration > 3,
            }
        destination.unlink(missing_ok=True)
    raise MediaError("压缩后仍超过 Telegram 的 256 KB 限制，试试大小优先或强制 1:1")
