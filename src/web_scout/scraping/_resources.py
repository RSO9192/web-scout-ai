"""Event-loop-owned transport resources and independent admission limits."""

import asyncio
import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from weakref import WeakKeyDictionary

from playwright.async_api import async_playwright

from web_scout._async import finish_cleanup

logger = logging.getLogger(__name__)


@dataclass
class _Resources:
    http_limit: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(12))
    pdf_limit: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(2))
    model_limit: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(6))
    http_session: object = None
    http_manager: object = None
    http_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    search_client: object = None
    resolve_client: object = None
    binary_session: object = None
    browser: object = None
    playwright: object = None
    browser_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    interactive_limit: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(3))
    interactive_active: int = 0
    active_pipelines: int = 0
    browser_idle_handle: asyncio.TimerHandle | None = None
    browser_idle_task: asyncio.Task[None] | None = None


_resources: WeakKeyDictionary[asyncio.AbstractEventLoop, _Resources] = WeakKeyDictionary()
_pdf_admitted = ContextVar("web_scout_pdf_admitted", default=False)
_model_admitted = ContextVar("web_scout_model_admitted", default=False)


def resources():
    loop = asyncio.get_running_loop()
    if loop not in _resources:
        _resources[loop] = _Resources()
    return _resources[loop]


async def http_get(url, **kwargs):
    from scrapling.fetchers import FetcherSession

    from .utils import log_fetch

    state = resources()
    async with state.http_limit:
        async with state.http_lock:
            if state.http_session is None:
                session = FetcherSession(retries=1)
                state.http_session = await session.__aenter__()
                state.http_manager = session
        try:
            response = await state.http_session.get(url, **kwargs)
            from ._akamai import follow_akamai_interstitial

            next_url = await follow_akamai_interstitial(state.http_session, url, getattr(response, "body", b"") or b"")
            if next_url:
                response = await state.http_session.get(next_url, **kwargs)
        except Exception as exc:
            from .utils import annotate_network_error

            log_fetch(url, status="error", via="http", error=f"{type(exc).__name__}: {exc}")
            raise annotate_network_error(exc, url=url, method="GET", headers=kwargs.get("headers"))
        status = getattr(response, "status", None) or getattr(response, "status_code", "?")
        body = getattr(response, "body", None)
        html = getattr(response, "html_content", None) or ""
        size = len(body) if isinstance(body, (bytes, bytearray)) else len(html)
        log_fetch(url, status=status, via="http", bytes_=size)
        return response


def search_client():
    import httpx

    state = resources()
    if state.search_client is None:
        state.search_client = httpx.AsyncClient(
            timeout=15, limits=httpx.Limits(max_connections=12, max_keepalive_connections=6)
        )
    return state.search_client


def resolve_client():
    """Client for Serper's /resolve, which can wait ~25 s on Google per call.

    Kept apart from ``search_client`` so slow resolves from parallel runs never
    hold the search pool's connections.
    """
    import httpx

    state = resources()
    if state.resolve_client is None:
        state.resolve_client = httpx.AsyncClient(timeout=60)
    return state.resolve_client


@asynccontextmanager
async def interactive_context(**kwargs):
    state = resources()
    async with state.interactive_limit:
        async with state.browser_lock:
            _cancel_browser_idle_timer(state)
            if state.browser is None or not state.browser.is_connected():
                await _stop_interactive_browser(state)
                try:
                    await finish_cleanup(asyncio.create_task(_start_interactive_browser(state)))
                except BaseException:
                    await finish_cleanup(asyncio.create_task(_stop_interactive_browser(state)))
                    raise
            state.interactive_active += 1
        try:
            context = await state.browser.new_context(**kwargs)
            try:
                yield context
            finally:
                await finish_cleanup(asyncio.create_task(context.close()))
        finally:
            async with state.browser_lock:
                state.interactive_active -= 1
                if not state.interactive_active and not state.active_pipelines:
                    _schedule_browser_idle_close(state)


async def _start_interactive_browser(state) -> None:
    state.playwright = async_playwright()
    playwright = await state.playwright.__aenter__()
    state.browser = await playwright.chromium.launch(headless=True)


async def _stop_interactive_browser(state) -> None:
    browser, state.browser = state.browser, None
    manager, state.playwright = state.playwright, None
    try:
        if browser is not None:
            await browser.close()
    except Exception as exc:
        logger.debug("Interactive browser close failed: %s", exc)
    finally:
        if manager is not None:
            try:
                await manager.__aexit__(None, None, None)
            except Exception as exc:
                logger.debug("Interactive driver close failed: %s", exc)


def _cancel_browser_idle_timer(state: _Resources) -> None:
    if state.browser_idle_handle is not None:
        state.browser_idle_handle.cancel()
        state.browser_idle_handle = None


def _schedule_browser_idle_close(state: _Resources) -> None:
    _cancel_browser_idle_timer(state)
    loop = asyncio.get_running_loop()

    def start_close() -> None:
        state.browser_idle_handle = None
        state.browser_idle_task = loop.create_task(_close_idle_browser(state))

    state.browser_idle_handle = loop.call_later(120, start_close)


async def _close_idle_browser(state: _Resources) -> None:
    async with state.browser_lock:
        if state.interactive_active or state.active_pipelines:
            return
        _cancel_browser_idle_timer(state)
        await _stop_interactive_browser(state)


def acquire_interactive_browser() -> None:
    state = resources()
    state.active_pipelines += 1
    _cancel_browser_idle_timer(state)


async def release_interactive_browser() -> None:
    state = resources()
    state.active_pipelines -= 1
    if state.active_pipelines:
        return
    await _drain_browser_idle_close(state)
    await _close_idle_browser(state)


async def _drain_browser_idle_close(state: _Resources) -> None:
    _cancel_browser_idle_timer(state)
    if state.browser_idle_task is not None:
        await finish_cleanup(state.browser_idle_task)


async def close_resources():
    """Close this loop's resources after its requests have finished."""
    state = _resources.get(asyncio.get_running_loop())
    if state is not None and (state.interactive_active or state.active_pipelines):
        raise RuntimeError("Cannot shut down an active interactive browser")
    from web_scout._classification import close_classification_clients

    from ._stealth_session import close_stealthy_sessions

    await close_stealthy_sessions()
    await close_classification_clients()
    if state is None:
        return
    _resources.pop(asyncio.get_running_loop(), None)
    await _drain_browser_idle_close(state)
    await _close_idle_browser(state)
    if state.http_session is not None:
        await state.http_manager.__aexit__(None, None, None)
    if state.search_client is not None:
        await state.search_client.aclose()
    if state.resolve_client is not None:
        await state.resolve_client.aclose()
    if state.binary_session is not None:
        await state.binary_session.close()


@asynccontextmanager
async def pdf_admission():
    if _pdf_admitted.get():
        yield
        return
    async with resources().pdf_limit:
        token = _pdf_admitted.set(True)
        try:
            yield
        finally:
            _pdf_admitted.reset(token)


def binary_session():
    from curl_cffi.requests import AsyncSession

    state = resources()
    if state.binary_session is None:
        state.binary_session = AsyncSession(max_clients=4)
    return state.binary_session


@asynccontextmanager
async def model_admission():
    # Agent tools may invoke another model while the parent agent owns a slot.
    if _model_admitted.get():
        yield
        return
    async with resources().model_limit:
        token = _model_admitted.set(True)
        try:
            yield
        finally:
            _model_admitted.reset(token)
