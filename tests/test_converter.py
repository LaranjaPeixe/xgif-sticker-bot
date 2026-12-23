import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from xgif.converter import make_sticker


class ConverterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    async def test_ffmpeg_real_webm(self):
        src = self.path / "test.mp4"
        out = self.path / "test.webm"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=240x120:rate=16:d=3", "-f", "lavfi", "-i",
                        "sine=duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", src], check=True)
        for square, mode in [(False, "balanced"), (True, "small")]:
            await make_sticker(src, out, mode, square, False)
            stats = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration:stream=codec_name,width,height", "-of", "json", out]))
            self.assertEqual(stats["streams"], [dict(codec_name="vp9", width=512, height=512 if square else 256)])
            self.assertLessEqual(float(stats["format"]["duration"]), 3)
            self.assertLessEqual(out.stat().st_size, 256000)
