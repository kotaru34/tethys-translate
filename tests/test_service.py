import asyncio
import ctypes
from pathlib import Path
import subprocess
import tempfile
import unittest

from aiohttp.test_utils import TestClient, TestServer

from tethys_translate.engine import EngineConfig, VoxNexus
from tethys_translate.server import create_app

class ServiceTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        path = Path(cls.tmp.name)
        cls.library = path / "libfake.so"
        subprocess.run(["cc", "-shared", "-fPIC", "-std=c11", "-D_POSIX_C_SOURCE=200809L",
                        str(Path(__file__).with_name("fake_voxnexus.c")), "-o", str(cls.library)],
                       check=True)
        cls.native = ctypes.CDLL(str(cls.library))
        cls.config = EngineConfig(cls.library, path / "fake.gguf")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    async def start(self, workers=2, queue=1, timeout=1.5, token=None):
        self.native.fake_reset_peak()
        engines = [VoxNexus(self.config) for _ in range(workers)]
        self.client = TestClient(TestServer(create_app(
            engines, queue_size=queue, timeout=timeout, token=token)))
        await self.client.start_server()
        self.addAsyncCleanup(self.cleanup)

    async def cleanup(self):
        await self.client.close()
        self.assertEqual(self.native.fake_loaded(), 0)

    async def post(self, text="Hello", source="en", target="uk", **kwargs):
        return await self.client.post("/v1/translate",
                                      json=dict(text=text, source=source, target=target), **kwargs)

    async def test_native_abi_and_unicode(self):
        await self.start()
        self.assertEqual(self.native.fake_loaded(), 2)
        result = await self.post("学校 — українська")
        self.assertEqual(result.status, 200)
        data = await result.json()
        self.assertEqual(data["text"], "学校 — українська")
        self.assertEqual(data["input_tokens"], 13)
        self.assertEqual(data["output_tokens"], 9)
        self.assertEqual(data["first_token_ms"], 10)

    async def test_two_native_calls_overlap_and_isolate(self):
        await self.start()
        a, b = await asyncio.gather(self.post("one"), self.post("two", "ja", "de"))
        self.assertEqual(self.native.fake_peak(), 2)
        self.assertEqual((await a.json())["text"], "one")
        self.assertEqual((await b.json())["text"], "two")
        self.assertEqual(self.native.fake_loaded(), 2)

    async def test_bounded_admission(self):
        await self.start(workers=1, queue=0)
        first = asyncio.create_task(self.post("slow"))
        for _ in range(100):
            metrics = await (await self.client.get("/metrics")).json()
            if metrics["active"]:
                break
            await asyncio.sleep(.005)
        second = await self.post("another")
        self.assertEqual(second.status, 429)
        self.assertEqual((await first).status, 200)

    async def test_timeout_does_not_reuse_active_context(self):
        await self.start(workers=1, timeout=.25)
        slow = await self.post("slow")
        self.assertEqual(slow.status, 504)
        normal = await self.post("after cancellation")
        self.assertEqual(normal.status, 200)
        self.assertEqual(self.native.fake_peak(), 1)
        self.assertEqual((await normal.json())["text"], "after cancellation")

    async def test_validation(self):
        await self.start()
        for text, src, tgt, status in (
            ("abc", "xx", "de", 422), ("", "en", "de", 400),
            ("a\nb", "en", "de", 422), ("a\0b", "en", "de", 400),
            ("\ud800", "en", "de", 400), ("a" * 17000, "en", "de", 400),
            ("too long", "en", "de", 422), ("truncated", "en", "de", 422),
            ("native error", "en", "de", 503),
        ):
            with self.subTest(text=text[:15]):
                r = await self.post(text, src, tgt)
                self.assertEqual(r.status, status)
        r = await self.post("exact", "de", "de")
        self.assertEqual((await r.json())["text"], "exact")
        self.assertEqual((await self.client.post("/v1/translate", data="{")).status, 400)
        self.assertEqual((await self.client.post("/v1/translate", json=["bad"])).status, 400)

    async def test_auth_and_health(self):
        await self.start(token="secret")
        self.assertEqual((await self.client.get("/ready")).status, 401)
        self.assertEqual((await self.post(headers={"Authorization": "Bearer wrong"})).status, 401)
        headers = {"Authorization": "Bearer secret"}
        self.assertEqual((await self.client.get("/health", headers=headers)).status, 200)
        ready = await (await self.client.get("/ready", headers=headers)).json()
        self.assertTrue(ready["ready"])
        self.assertEqual((await self.post(headers=headers)).status, 200)

    async def test_queue_timeout_without_leak(self):
        await self.start(workers=1, queue=1, timeout=.20)
        a = asyncio.create_task(self.post("slow"))
        await asyncio.sleep(.03)
        b = asyncio.create_task(self.post("slow"))
        self.assertEqual((await a).status, 504)
        self.assertEqual((await b).status, 504)
        await asyncio.sleep(.07)
        self.assertEqual((await self.post("ok")).status, 200)
        metrics = await (await self.client.get("/metrics")).json()
        self.assertEqual(metrics["active"], 0)
        self.assertEqual(metrics["queued"], 0)

    async def test_disconnect_cancels_native_work(self):
        await self.start(workers=1, timeout=1.5)
        url = self.client.make_url("/")
        _, writer = await asyncio.open_connection(url.host, url.port)
        body = b'{"source":"en","target":"de","text":"slow"}'
        writer.write(b"POST /v1/translate HTTP/1.1\r\nHost: localhost\r\n"
                     b"Content-Type: application/json\r\nContent-Length: " +
                     str(len(body)).encode() + b"\r\n\r\n" + body)
        await writer.drain()
        try:
            for _ in range(100):
                stats = await (await self.client.get("/metrics")).json()
                if stats["active"]:
                    break
                await asyncio.sleep(.005)
            self.assertEqual(stats["active"], 1)
        finally:
            writer.close()
            await writer.wait_closed()
        for _ in range(100):
            stats = await (await self.client.get("/metrics")).json()
            if stats["cancelled"] and not stats["active"]:
                break
            await asyncio.sleep(.005)
        self.assertEqual(stats["cancelled"], 1)
        self.assertEqual(stats["active"], 0)
        self.assertEqual((await self.post("after disconnect")).status, 200)
