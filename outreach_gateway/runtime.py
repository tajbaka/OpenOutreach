"""Bounded background work owned by the persistent API process, after its ACK.

The request reserves capacity before acknowledging. No task is retried here;
the existing handlers retain their durable claims and uncertain-send behavior.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
import logging
from threading import BoundedSemaphore

logger = logging.getLogger(__name__)
_batch = ContextVar("gateway_background_batch", default=None)


class BackgroundBusy(RuntimeError):
    pass


class BackgroundPool:
    def __init__(self, capacity=8):
        self.slots = BoundedSemaphore(capacity)
        self.executor = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="gateway-job")

    def close(self):
        self.executor.shutdown(wait=True)


class Batch:
    def __init__(self, pool):
        self.pool = pool
        self.pending = []

    def __enter__(self):
        self.token = _batch.set(self)
        return self

    def __exit__(self, *exc):
        _batch.reset(self.token)
        if exc[0] is not None:
            self.cancel()

    def add(self, work, args):
        if not self.pool.slots.acquire(blocking=False):
            raise BackgroundBusy("Gateway background capacity exhausted")
        self.pending.append((work, args))

    def cancel(self):
        pending, self.pending = self.pending, []
        for _ in pending:
            self.pool.slots.release()

    def start(self):
        pending, self.pending = self.pending, []
        for work, args in pending:
            try:
                self.pool.executor.submit(self._run, work, args)
            except RuntimeError:
                self.pool.slots.release()
                logger.error("Gateway background executor unavailable")

    def _run(self, work, args):
        try:
            work(*args)
        except Exception as exc:
            # Exception messages may contain connection strings or request data.
            logger.error("Gateway background work failed type=%s", type(exc).__name__)
        finally:
            self.pool.slots.release()


def defer(work, *args):
    batch = _batch.get()
    if batch is None:
        return False
    batch.add(work, args)
    return True


def defer_async(factory, *args):
    return defer(lambda: asyncio.run(factory(*args)))
