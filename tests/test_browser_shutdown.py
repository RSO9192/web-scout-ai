"""Regression tests for research-owned browser tasks."""

import asyncio
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

import pytest
from agents import Runner, function_tool
from agents.tool import ToolContext

from web_scout import agent as research
from web_scout import utils
from web_scout._pipeline_flow import SearchIterationResult, _gather_scrapes, _run_search_mode_impl
from web_scout.scraping import _readiness, _resources, _stealth_session
from web_scout.tools import ResearchTracker, extractor
from web_scout.tools.extractor import build_extractor_agent, run_with_retry


async def test_scrape_failure_drains_sibling_before_raising():
    started = asyncio.Event()
    cleaned = asyncio.Event()
    failure = RuntimeError("scrape failed")

    async def fail():
        await started.wait()
        raise failure

    async def sibling():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.set()

    with pytest.raises(RuntimeError) as caught:
        await _gather_scrapes([fail(), sibling()])
    assert caught.value is failure
    assert cleaned.is_set()


async def test_search_finishes_cancelled_prewarm_before_return(monkeypatch):
    started, cleaned = asyncio.Event(), asyncio.Event()

    async def prewarm(url):
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.set()

    async def search(**kwargs):
        await started.wait()
        return SearchIterationResult([], [])

    monkeypatch.setattr(_stealth_session, "prewarm_host", prewarm)
    await _run_search_mode_impl(
        query="fixture", include_domains=["example.org"], search_backend="stub", domain_expertise=None,
        depth={"max_iterations": 1, "urls_followup": 0}, query_gen_model=None, evaluator_model=None,
        followup_model=None, tracker=ResearchTracker(), scrape_tool=None, exclude_domains=None,
        build_search_backend=lambda _: None, build_query_agents=lambda **kwargs: (None, None),
        search_and_scrape_iteration=search, evaluate_search_coverage=None,
    )
    assert cleaned.is_set()


async def test_extractor_retry_drains_abandoned_tool(monkeypatch):
    class Retryable(Exception):
        pass

    started, cleaned = asyncio.Event(), asyncio.Event()
    attempts = 0

    @function_tool
    async def read_page() -> str:
        """Read a fixture page."""
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.set()
        return "page"

    agent = extractor._ExtractorAgent(name="test", tools=[read_page])
    agent.track_tool(read_page)
    calls = []

    async def run_agent(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            context = ToolContext(context=None, tool_name="read_page", tool_call_id="test", tool_arguments="{}")
            calls.append(asyncio.create_task(read_page.on_invoke_tool(context, "{}")))
            await started.wait()
            raise Retryable
        assert cleaned.is_set() and calls[0].cancelled()
        return "retried"

    monkeypatch.setattr(Runner, "run", run_agent)
    monkeypatch.setattr(extractor, "_TRANSIENT_LLM_ERRORS", (Retryable,))
    monkeypatch.setattr(extractor, "_RETRY_DELAYS", (0,))
    assert await run_with_retry(agent, "fixture") == "retried"


class FixturePage(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<html><body><button>Open report</button></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


async def _run_local_research(url: str, mode: str) -> None:
    browser_started = asyncio.Event()
    tool_calls: list[asyncio.Task] = []
    failure = RuntimeError("research failed")

    async def wait_on_browser(page, **kwargs):
        browser_started.set()
        await page.wait_for_function("() => false", timeout=0)

    async def run_agent(agent, *args, **kwargs):
        tool = next(tool for tool in agent.tools if tool.name == "list_interactive_elements")
        context = ToolContext(context=None, tool_name=tool.name, tool_call_id="test", tool_arguments="{}")
        call = asyncio.create_task(tool.on_invoke_tool(context, "{}"))
        tool_calls.append(call)
        try:
            await asyncio.wait_for(browser_started.wait(), timeout=12)
        except TimeoutError:
            if call.done() and not call.cancelled():
                raise AssertionError(call.result()) from None
            raise
        if mode == "fail":
            raise failure
        if mode == "cancel":
            try:
                await asyncio.Event().wait()
            finally:
                # The SDK can cancel the invocation without waiting for it.
                call.cancel()

    async def run_source(**kwargs):
        agent, cleanup = build_extractor_agent("stub", "fixture", url, None)
        try:
            await run_with_retry(agent, "fixture")
        finally:
            await cleanup()

    with (
        patch.object(utils, "get_model", return_value="stub"),
        patch.object(research, "_run_direct_url_mode", side_effect=run_source),
        patch.object(Runner, "run", side_effect=run_agent),
        patch.object(_readiness, "wait_for_content", side_effect=wait_on_browser),
    ):
        task = asyncio.create_task(research.run_web_research("fixture", direct_url=url, synthesize=False))
        if mode == "cancel":
            await asyncio.wait_for(browser_started.wait(), timeout=12)
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            assert mode == "cancel"
        except RuntimeError as exc:
            assert mode == "fail" and exc is failure
        else:
            assert mode == "return"

    assert len(tool_calls) == 1 and tool_calls[0].cancelled()
    state = _resources.resources()
    assert state.browser is None and state.playwright is None and state.browser_idle_handle is None


@pytest.mark.integration
def test_research_asyncio_run_exits_with_real_browser():
    result = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=45)
    if "Executable doesn't exist" in result.stderr:
        pytest.skip("Playwright Chromium is unavailable")
    assert result.returncode == 0, result.stderr


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), FixturePage) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for mode in ("return", "fail", "cancel"):
                asyncio.run(_run_local_research(f"http://127.0.0.1:{server.server_port}/", mode))
        finally:
            server.shutdown()
            thread.join()
