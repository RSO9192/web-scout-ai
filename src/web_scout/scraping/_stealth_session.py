"""Per-host shared stealth browser sessions (private).

Replaces the one-browser-per-fetch pattern: the first fetch for a host
launches an ``AsyncStealthySession`` (patchright Chromium) and passes the
bot wall; subsequent fetches for the same host reuse pooled pages inside
that browser, where the fingerprint/cookies that satisfied Cloudflare live.

Design (see docs/superpowers/specs/2026-08-21-cf-session-reuse-design.md):
- single-flight: a per-loop lock guards session creation and eviction
- a global semaphore caps concurrent browser fetches; it is acquired
  before ``session.fetch`` so queue wait never consumes the page timeout
- at most MAX_SESSIONS idle sessions per event loop (LRU-evicted);
  busy sessions are never evicted, the cap overshoots instead
- sessions are per-event-loop (a Playwright object is unusable from
  another loop); pipelines call ``acquire_stealth_sessions()``/
  ``release_stealth_sessions()`` so sibling pipelines on the same loop
  aren't torn down mid-fetch
"""

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict
from urllib.parse import urlparse
from weakref import WeakKeyDictionary

from web_scout._async import finish_cleanup

logger = logging.getLogger(__name__)

MAX_SESSIONS = 3
# 4+ concurrent same-host fetches pass the semaphore but scrapling's own
# page pool (max_pages=3) queues the excess internally — the semaphore caps
# cross-host browser work, the pool caps per-host pages.
MAX_CONCURRENT_BROWSER_FETCHES = 4
SESSION_MAX_PAGES = 3

# Keys accepted only by the AsyncStealthySession constructor, not by
# session.fetch() (scrapling 0.4.15 StealthSession vs StealthFetchParams).
_SESSION_ONLY_KEYS = frozenset({"headless", "max_pages"})

# retries/retry_delay are constructor-only in scrapling and call sites
# disagree on them; a shared per-host session cannot honor per-call values,
# so they are deliberately ignored and sessions use scrapling's defaults.
_IGNORED_KEYS = frozenset({"retries", "retry_delay"})


def _session_factory(**kwargs):
    """Construct an AsyncStealthySession. Indirection point for tests."""
    from scrapling.fetchers import AsyncStealthySession

    return AsyncStealthySession(**kwargs)


@dataclass
class _Entry:
    session: Any
    last_used: int
    in_flight: int = 0
    broken: bool = False
    touched: float = field(default_factory=time.monotonic)


@dataclass
class _LoopState:
    sessions: Dict[str, _Entry] = field(default_factory=dict)
    semaphore: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(MAX_CONCURRENT_BROWSER_FETCHES))
    counter: Any = field(default_factory=itertools.count)
    active_pipelines: int = 0
    creation_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    idle_handle: asyncio.TimerHandle | None = None
    idle_task: asyncio.Task[None] | None = None
    closed: bool = False


_registry: "WeakKeyDictionary[asyncio.AbstractEventLoop, _LoopState]" = WeakKeyDictionary()


def _loop_state() -> _LoopState:
    loop = asyncio.get_running_loop()
    state = _registry.get(loop)
    if state is None:
        state = _LoopState()
        _registry[loop] = state
    return state


async def _close_entry(host: str, entry: _Entry) -> None:
    try:
        await finish_cleanup(asyncio.ensure_future(entry.session.close()))
    except Exception as exc:  # closing must never mask the original failure
        logger.debug("[stealth-session] close failed for %s: %s", host, exc)


async def _evict_idle_lru(state: _LoopState) -> None:
    idle = [(e.last_used, h) for h, e in state.sessions.items() if e.in_flight == 0]
    if not idle:
        # Every session is mid-fetch: overshoot the cap rather than kill one.
        return
    _, host = min(idle)
    entry = state.sessions.pop(host)
    logger.info("[stealth-session] evicting idle session for %s", host)
    await _close_entry(host, entry)


async def _get_or_create(state: _LoopState, host: str, session_kwargs: dict) -> _Entry:
    async with state.creation_lock:
        if state.closed:
            raise RuntimeError("Browser session pool is shut down")
        entry = state.sessions.get(host)
        if entry is not None and entry.broken:
            raise RuntimeError("Browser session is draining after a failed fetch")
        if entry is None:
            while len(state.sessions) >= MAX_SESSIONS:
                before = len(state.sessions)
                await _evict_idle_lru(state)
                if len(state.sessions) == before:
                    break  # all busy — accept overshoot
            session = _session_factory(max_pages=SESSION_MAX_PAGES, retries=1, **session_kwargs)
            try:
                # The driver is launched before Scrapling has a handle it can close.
                await finish_cleanup(asyncio.ensure_future(session.start()))
            except BaseException:
                # Launch failed: nothing was registered yet, so close the
                # partially-constructed session directly to avoid leaking it.
                await _close_entry(host, _Entry(session=session, last_used=0))
                raise
            entry = _Entry(session=session, last_used=next(state.counter))
            state.sessions[host] = entry
            logger.info("[stealth-session] new browser session for %s", host)
        entry.last_used = next(state.counter)
        entry.in_flight += 1  # reserve while creation/eviction is locked
        return entry


async def fetch_via_session(url: str, **kwargs: Any):
    """Fetch *url* through the shared browser session for its host.

    Session-constructor kwargs (headless, retries, ...) apply on first
    creation for the host; per-fetch kwargs are passed to every fetch.
    On fetch failure or cancellation the session is closed and evicted so the next call
    for this host starts fresh; the exception propagates to the caller.
    """
    host = urlparse(url).netloc.lower()
    state = _loop_state()
    kwargs = {k: v for k, v in kwargs.items() if k not in _IGNORED_KEYS}
    session_kwargs = {k: v for k, v in kwargs.items() if k in _SESSION_ONLY_KEYS}
    fetch_kwargs = {k: v for k, v in kwargs.items() if k not in _SESSION_ONLY_KEYS}

    async with state.semaphore:
        entry = await _get_or_create(state, host, session_kwargs)
        try:
            return await entry.session.fetch(url, **fetch_kwargs)
        except (Exception, asyncio.CancelledError):
            # A cancelled render skips Scrapling's own page cleanup, so the pool may hold a mid-navigation page.
            entry.broken = True
            raise
        finally:
            entry.in_flight -= 1
            entry.last_used = next(state.counter)
            entry.touched = time.monotonic()
            if entry.broken and entry.in_flight == 0:
                if state.sessions.get(host) is entry:
                    state.sessions.pop(host, None)
                await _close_entry(host, entry)
            while len(state.sessions) > MAX_SESSIONS:
                before = len(state.sessions)
                await _evict_idle_lru(state)
                if len(state.sessions) == before:
                    break
            _schedule_idle_close(state)


def _cancel_idle_timer(state: _LoopState) -> None:
    if state.idle_handle is not None:
        state.idle_handle.cancel()
        state.idle_handle = None


def _schedule_idle_close(state: _LoopState) -> None:
    _cancel_idle_timer(state)
    if state.active_pipelines or not state.sessions or state.closed:
        return
    loop = asyncio.get_running_loop()

    def start_close() -> None:
        state.idle_handle = None
        state.idle_task = loop.create_task(_close_idle(state))

    state.idle_handle = loop.call_later(120, start_close)


async def _close_idle(state: _LoopState) -> None:
    async with state.creation_lock:
        if state.active_pipelines or state.closed:
            return
        for host, entry in list(state.sessions.items()):
            if not entry.in_flight and time.monotonic() - entry.touched >= 120:
                state.sessions.pop(host, None)
                await _close_entry(host, entry)
    _schedule_idle_close(state)


async def _drain_idle_close(state: _LoopState) -> None:
    _cancel_idle_timer(state)
    if state.idle_task is not None:
        await finish_cleanup(state.idle_task)
    _cancel_idle_timer(state)


async def prewarm_host(url):
    state = _loop_state()
    async with state.semaphore:
        entry = await _get_or_create(state, urlparse(url).netloc.lower(), {"headless": True})
        entry.in_flight -= 1
        entry.touched = time.monotonic()
        _schedule_idle_close(state)


async def close_stealthy_sessions() -> None:
    """Close every stealth session belonging to the current event loop.

    Closes unconditionally — callers with concurrent pipelines on the same
    loop should use acquire/release instead; no fetches may be in flight.
    """
    loop = asyncio.get_running_loop()
    state = _registry.get(loop)
    if state is None:
        return
    await _drain_idle_close(state)
    async with state.creation_lock:
        if state.active_pipelines or any(entry.in_flight for entry in state.sessions.values()):
            raise RuntimeError("Cannot shut down browser sessions with active fetches")
        state.closed = True
        _registry.pop(loop, None)
        entries = list(state.sessions.items())
        state.sessions.clear()
    for host, entry in entries:
        await _close_entry(host, entry)


def acquire_stealth_sessions() -> None:
    """Register a pipeline as a user of this loop's shared sessions.

    Must be paired with ``release_stealth_sessions()``. Overlapping pipelines
    share sessions until the last pipeline exits.
    """
    state = _loop_state()
    state.active_pipelines += 1
    _cancel_idle_timer(state)


async def release_stealth_sessions() -> None:
    """Release one pipeline's claim and close idle sessions at the final exit."""
    state = _registry.get(asyncio.get_running_loop())
    if state is None:
        return
    state.active_pipelines = max(0, state.active_pipelines - 1)
    if state.active_pipelines:
        return
    await _drain_idle_close(state)
    async with state.creation_lock:
        if state.active_pipelines or state.closed:
            return
        for host, entry in tuple(state.sessions.items()):
            if not entry.in_flight:
                state.sessions.pop(host)
                await _close_entry(host, entry)
