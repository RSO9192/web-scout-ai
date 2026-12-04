"""Helpers for draining work that must finish before its owner exits."""

import asyncio
from collections.abc import Iterable
from typing import Any


async def finish_cleanup[T](future: asyncio.Future[T]) -> T:
    """Wait for cleanup even if its owner is cancelled again."""
    cancellation = None
    while not future.done():
        try:
            await asyncio.shield(future)
        except asyncio.CancelledError as exc:
            cancellation = exc
        except Exception:
            break
    if cancellation is not None:
        if not future.cancelled():
            future.exception()
        raise cancellation
    return future.result()


async def cancel_and_wait(tasks: Iterable[asyncio.Task[Any]]) -> None:
    """Cancel remaining work once, then wait for its cleanup."""
    tasks = tuple(tasks)
    if not tasks:
        return
    for task in tasks:
        if not task.done() and not task.cancelling():
            task.cancel()
    await finish_cleanup(asyncio.gather(*tasks, return_exceptions=True))
