"""Private, bounded JSON API. One request represents one translation segment."""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import hmac
import os
from pathlib import Path

from aiohttp import web

from .engine import EngineConfig, EngineError, LANGUAGES, VoxNexus
from .pool import BusyError, TranslationPool

POOL = web.AppKey("pool", TranslationPool)
MAX_BYTES = 16384

def error(status, code):
    return web.json_response({"error": code}, status=status)

def create_app(engines, *, queue_size=8, timeout=30.0, token=None):
    @web.middleware
    async def auth(request, handler):
        if token is not None and not hmac.compare_digest(
            request.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()
        ):
            return error(401, "unauthorized")
        return await handler(request)

    async def lifecycle(app):
        app[POOL] = TranslationPool(engines, queue_size)
        yield
        await app[POOL].close()

    async def health(request):
        return web.json_response({"status": "ok"})

    async def ready(request):
        pool = request.app[POOL]
        return web.json_response({"ready": pool.accepting, "languages": list(LANGUAGES)},
                                 status=200 if pool.accepting else 503)

    async def metrics(request):
        return web.json_response(request.app[POOL].snapshot())

    async def translate(request):
        try:
            payload = await request.json()
        except (ValueError, UnicodeError):
            return error(400, "invalid_json")
        if not isinstance(payload, dict) or set(payload) != {"text", "source", "target"}:
            return error(400, "invalid_request")
        text, source, target = (payload[k] for k in ("text", "source", "target"))
        if not all(isinstance(v, str) for v in (text, source, target)):
            return error(400, "invalid_request")
        if source not in LANGUAGES or target not in LANGUAGES:
            return error(422, "unsupported_language")
        try:
            valid = 0 < len(text.encode("utf-8")) <= MAX_BYTES
        except UnicodeError:
            valid = False
        if not valid or not text.strip() or "\0" in text:
            return error(400, "invalid_text")
        # A caller must segment multiline content; native inference flattens it.
        if "\r" in text or "\n" in text:
            return error(422, "multiline_requires_segmentation")
        try:
            async with asyncio.timeout(timeout):
                result, queue_ms = await request.app[POOL].translate(text, source, target)
        except BusyError:
            return error(429, "queue_full")
        except TimeoutError:
            return error(504, "translation_timeout")
        except EngineError as exc:
            status, code = {
                1: (400, "invalid_text"), 4: (422, "unsupported_language"),
                5: (422, "input_too_long"), 6: (503, "inference_failed"),
                7: (503, "translation_cancelled"), 8: (422, "output_too_long"),
            }.get(exc.code, (503, "engine_failed"))
            return error(status, code)
        except Exception:
            return error(503, "engine_failed")
        return web.json_response({"source": source, "target": target,
                                  **asdict(result), "queue_ms": queue_ms})

    app = web.Application(middlewares=[auth], client_max_size=128 * 1024)
    app.cleanup_ctx.append(lifecycle)
    app.add_routes([web.get("/health", health), web.get("/ready", ready),
                    web.get("/metrics", metrics), web.post("/v1/translate", translate)])
    return app

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--batch-threads", type=int, default=2)
    parser.add_argument("--gpu-layers", type=int, default=0)
    parser.add_argument("--queue-size", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    token = os.environ.get("TETHYS_TRANSLATE_TOKEN") or None
    if args.host not in ("127.0.0.1", "::1", "localhost") and not token:
        parser.error("Non-loopback binding requires TETHYS_TRANSLATE_TOKEN")
    if min(args.workers, args.threads, args.batch_threads) < 1 or args.queue_size < 0 or args.timeout <= 0 or args.gpu_layers < -1:
        parser.error("Invalid resource limits")
    config = EngineConfig(args.library, args.model, args.threads, args.batch_threads, args.gpu_layers)
    engines = []
    try:
        # Initialize sequentially: backend setup and resource consumption are measurable.
        for _ in range(args.workers):
            engines.append(VoxNexus(config))
        app = create_app(engines, queue_size=args.queue_size, timeout=args.timeout, token=token)
    except BaseException:
        for engine in engines:
            engine.close()
        raise
    web.run_app(app, host=args.host, port=args.port, access_log=None, handler_cancellation=True)

if __name__ == "__main__":
    main()
