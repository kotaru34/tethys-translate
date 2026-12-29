"""Bounded asynchronous admission with isolated, persistent native contexts."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

class BusyError(Exception):
    pass

class TranslationPool:
    def __init__(self, engines, queue_size=8):
        if not engines or queue_size < 0:
            raise ValueError("Invalid worker or queue count")
        self.engines = list(engines)
        self.capacity = len(self.engines) + queue_size
        self.available = asyncio.Queue()
        for engine in self.engines:
            self.available.put_nowait(engine)
        self.executor = ThreadPoolExecutor(max_workers=len(self.engines))
        self.inflight = 0
        self.active = 0
        self.accepting = True
        self.cleanup_tasks = set()
        self.calls = set()
        self.counts = {"completed": 0, "failed": 0, "cancelled": 0, "overloaded": 0}

    def snapshot(self):
        return {"workers": len(self.engines), "active": self.active,
                "queued": self.inflight - self.active, "capacity": self.capacity,
                "accepting": self.accepting, **self.counts}

    def _release(self, engine):
        if engine is not None:
            self.active -= 1
            self.available.put_nowait(engine)
        self.inflight -= 1

    async def _drain_cancelled(self, engine, future, stop):
        # Native entry resets its cancellation flag. Reassert cancellation until
        # completion, and never give this context to another request prematurely.
        stop.set()
        try:
            while not future.done():
                engine.cancel()
                await asyncio.wait({future}, timeout=0.025)
            try:
                future.result()
            except Exception:
                pass
        finally:
            self._release(engine)

    async def translate(self, text, source, target):
        if not self.accepting or self.inflight >= self.capacity:
            self.counts["overloaded"] += 1
            raise BusyError()
        self.inflight += 1
        task = asyncio.current_task()
        self.calls.add(task)
        start = monotonic()
        engine = future = None
        stop = Event()
        retained = False
        try:
            engine = await self.available.get()
            self.active += 1
            queue_ms = (monotonic() - start) * 1000
            future = asyncio.get_running_loop().run_in_executor(
                self.executor, engine.translate, text, source, target, stop
            )
            result = await asyncio.shield(future)
            self.counts["completed"] += 1
            return result, queue_ms
        except asyncio.CancelledError:
            self.counts["cancelled"] += 1
            if future is not None:
                retained = True
                cleanup = asyncio.create_task(self._drain_cancelled(engine, future, stop))
                self.cleanup_tasks.add(cleanup)
                cleanup.add_done_callback(self.cleanup_tasks.discard)
            raise
        except Exception:
            self.counts["failed"] += 1
            raise
        finally:
            self.calls.discard(task)
            if not retained:
                self._release(engine)

    async def close(self):
        self.accepting = False
        calls = list(self.calls)
        for task in calls:
            task.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        await asyncio.gather(*list(self.cleanup_tasks))
        self.executor.shutdown(wait=True)
        for engine in self.engines:
            engine.close()
