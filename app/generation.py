"""Process-local generation admission, deadlines, and safe stage events."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from functools import wraps
from threading import BoundedSemaphore
from time import monotonic

logger = logging.getLogger("uvicorn.error.draftflow")
correlation_id = ContextVar("correlation_id", default=None)
deadline = ContextVar("generation_deadline", default=None)
stage_observer = ContextVar("stage_observer", default=None)


class GenerationCapacityError(RuntimeError):
    pass


class GenerationDeadlineError(RuntimeError):
    pass


def remaining_time() -> float | None:
    limit = deadline.get()
    if limit is None:
        return None
    remaining = limit - monotonic()
    if remaining <= 0:
        raise GenerationDeadlineError
    return remaining


def log_event(event: str, *, stage="generation", level=logging.INFO, **metadata):
    fields = {"event": event, "stage": stage, "correlation_id": correlation_id.get(), **metadata}
    logger.log(level, "%s", json.dumps(fields), extra=fields)


def tracked_stage(name):
    def decorate(function):
        @wraps(function)
        def run(*args, **kwargs):
            observer = stage_observer.get()
            if observer:
                observer(name, "running", None)
            log_event("started", stage=name)
            try:
                remaining_time()
                result = function(*args, **kwargs)
                remaining_time()
            except Exception:
                if observer:
                    observer(name, "failed", None)
                log_event("failed", stage=name, level=logging.WARNING)
                raise
            if observer:
                observer(name, "completed", result)
            log_event("completed", stage=name)
            return result
        return run
    return decorate


class GenerationRunner:
    def __init__(self, capacity: int, timeout: float):
        self.timeout = timeout
        self.slots = BoundedSemaphore(capacity)
        self.executor = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="generation")

    async def run(self, work):
        return await self.start(work)

    def start(self, work):
        if not self.slots.acquire(blocking=False):
            raise GenerationCapacityError

        request_id = correlation_id.get()
        expires = monotonic() + self.timeout

        def worker():
            correlation_id.set(request_id)
            deadline.set(expires)
            try:
                remaining_time()
                result = work()
                remaining_time()
                return result
            finally:
                deadline.set(None)
                correlation_id.set(None)

        try:
            future = self.executor.submit(worker)
        except BaseException:
            self.slots.release()
            raise
        future.add_done_callback(lambda _: self.slots.release())
        pending = asyncio.wrap_future(future)
        # Consume failures from work that outlives the HTTP request as well.
        pending.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        async def wait_for_result():
            finished, _ = await asyncio.wait({pending}, timeout=max(0, expires - monotonic()))
            if not finished or monotonic() >= expires:
                raise GenerationDeadlineError
            return pending.result()

        return wait_for_result()
