import unittest

import httpx

from xgif import MediaError, resolver


class ResolverTests(unittest.IsolatedAsyncioTestCase):
    async def test_x_lookup(self):
        self.assertEqual(resolver.status_ids("https://x.com/i/status/12?s=1 twitter.com/a/status/12 x.com/a/status/13"), ["12", "13"])
        url = "https://video.twimg.com/a.mp4"
        items = [{"type": "video", "url": "https://video.twimg.com/b.mp4"},
                 {"type": "gif", "url": url}, {"type": "gif", "url": url}]
        payload = {"tweet": {"id": "12", "media": {"all": items}}}
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
        async with httpx.AsyncClient(transport=transport) as client:
            self.assertEqual(await resolver.fetch_post_media(client, "12"), [url])
            with self.assertRaises(MediaError):
                await resolver.fetch_post_media(client, "13")
            items[1]["url"] = "https://example.com/a.mp4"
            with self.assertRaises(MediaError):
                await resolver.fetch_post_media(client, "12")
