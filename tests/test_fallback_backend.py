"""Search backend fallback: backend provenance, the FallbackBackend chain and its selection."""

import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from web_scout import _pipeline_flow as flow
from web_scout import agent
from web_scout import search_backends as sb
from web_scout.models import SearchQuery
from web_scout.tools import ResearchTracker

# --- Backend provenance -----------------------------------------------------


async def test_keenable_and_parallel_stamp_name_on_early_return():
    assert (await sb.KeenableBackend("k").search("q", max_results=0)).backend == "keenable"
    assert (await sb.ParallelBackend().search("q", max_results=0)).backend == "parallel"


async def test_serper_and_exa_stamp_name(monkeypatch):
    monkeypatch.setattr(sb, "_post_with_retries", AsyncMock(return_value={"organic": [], "results": []}))
    assert (await sb.SerperBackend("k").search("q")).backend == "serper"
    assert (await sb.ExaBackend("k").search("q")).backend == "exa"


def test_search_query_backend_defaults_to_none():
    assert SearchQuery(query="q", num_results_returned=0).backend is None


def test_record_search_stores_backend():
    tracker = ResearchTracker()
    tracker.record_search("q", 0, None, [], backend="exa")
    assert tracker._queries[-1].backend == "exa"


def test_direct_query_has_no_backend():
    tracker = ResearchTracker()
    tracker.record_direct_query("q")
    assert tracker._queries[-1].backend is None


async def test_execute_searches_passes_backend_to_tracker():
    fake = AsyncMock()
    fake.search.return_value = sb.SearchResponse(results=[], backend="exa")
    tracker = ResearchTracker()
    await flow._execute_searches(backend=fake, search_queries=["q"], include_domains=None, tracker=tracker)
    assert tracker._queries[-1].backend == "exa"


# --- FallbackBackend --------------------------------------------------------


class FakeBackend(sb.SearchBackend):
    def __init__(self, name, error=None, gate=None):
        self.name, self.error, self.gate, self.calls = name, error, gate, []

    async def search(
        self, query, max_results=5, include_domains=None, exclude_domains=None, country_code=None, language_code=None
    ):
        self.calls.append((query, max_results, include_domains, exclude_domains, country_code, language_code))
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return sb.SearchResponse(results=[], query=query, backend=self.name)


def _switch_warnings(caplog):
    return [r for r in caplog.records if r.name == "web_scout.search_backends" and r.levelno == logging.WARNING]


async def test_first_backend_serves_when_healthy():
    a, b = FakeBackend("a"), FakeBackend("b")
    assert (await sb.FallbackBackend([a, b]).search("q")).backend == "a"
    assert b.calls == []


async def test_empty_results_do_not_switch():
    a, b = FakeBackend("a"), FakeBackend("b")
    chain = sb.FallbackBackend([a, b])
    await chain.search("q1")
    await chain.search("q2")
    assert b.calls == []


async def test_moves_on_and_stays():
    a, b = FakeBackend("a", error=RuntimeError("boom")), FakeBackend("b")
    chain = sb.FallbackBackend([a, b])
    assert (await chain.search("q1")).backend == "b"
    assert (await chain.search("q2")).backend == "b"
    assert len(a.calls) == 1


async def test_hops_twice():
    a, b, c = FakeBackend("a", error=RuntimeError("a")), FakeBackend("b", error=RuntimeError("b")), FakeBackend("c")
    assert (await sb.FallbackBackend([a, b, c]).search("q")).backend == "c"


async def test_last_failure_is_raised():
    a, b = FakeBackend("a", error=RuntimeError("a")), FakeBackend("b", error=RuntimeError("b down"))
    with pytest.raises(RuntimeError, match="b down"):
        await sb.FallbackBackend([a, b]).search("q")


async def test_arguments_forwarded_after_switch():
    a, b = FakeBackend("a", error=RuntimeError("boom")), FakeBackend("b")
    await sb.FallbackBackend([a, b]).search(
        "q",
        max_results=7,
        include_domains=["fao.org"],
        exclude_domains=["x.com"],
        country_code="KE",
        language_code="sw",
    )
    assert a.calls[0] == ("q", 7, ["fao.org"], ["x.com"], "KE", "sw")
    assert b.calls[0] == a.calls[0]


async def test_concurrent_failures_advance_one_step_and_log_once(caplog):
    gate = asyncio.Event()
    a, b, c = FakeBackend("a", error=RuntimeError("boom"), gate=gate), FakeBackend("b"), FakeBackend("c")
    chain = sb.FallbackBackend([a, b, c])
    with caplog.at_level(logging.WARNING, logger="web_scout.search_backends"):
        searches = asyncio.gather(*(chain.search(f"q{i}") for i in range(5)))
        await asyncio.sleep(0)
        gate.set()
        responses = await searches
    assert [r.backend for r in responses] == ["b"] * 5
    assert len(a.calls) == 5
    assert c.calls == []
    assert len(_switch_warnings(caplog)) == 1


async def test_caller_cancellation_does_not_switch():
    a, b = FakeBackend("a", gate=asyncio.Event()), FakeBackend("b")
    task = asyncio.create_task(sb.FallbackBackend([a, b]).search("q"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert b.calls == []


async def test_switch_warning_names_both_backends(caplog):
    a, b = FakeBackend("a", error=RuntimeError("401 unauthorized")), FakeBackend("b")
    with caplog.at_level(logging.WARNING, logger="web_scout.search_backends"):
        await sb.FallbackBackend([a, b]).search("q")
    (record,) = _switch_warnings(caplog)
    assert record.getMessage() == "[search] backend a failed (401 unauthorized); switching to b"


def test_empty_chain_rejected():
    with pytest.raises(ValueError):
        sb.FallbackBackend([])


# --- Selection: "auto" and lists ---------------------------------------------

_KEY_VARS = ("SERPER_API_KEY", "EXA_API_KEY", "KEENABLE_API_KEY")


@pytest.fixture
def keys(monkeypatch):
    """Clear every search key, then set the ones a test asks for."""
    for var in _KEY_VARS:
        monkeypatch.delenv(var, raising=False)

    def set_keys(**values):
        for var, value in values.items():
            monkeypatch.setenv(var, value)

    return set_keys


def _names(backend):
    assert isinstance(backend, sb.FallbackBackend)
    return [b.name for b in backend._backends]


def test_auto_uses_present_keys_in_order(keys):
    keys(SERPER_API_KEY="s", KEENABLE_API_KEY="k")
    assert _names(flow._build_search_backend("auto")) == ["serper", "keenable", "parallel"]


def test_auto_all_keys(keys):
    keys(SERPER_API_KEY="s", EXA_API_KEY="e", KEENABLE_API_KEY="k")
    assert _names(flow._build_search_backend("auto")) == ["serper", "exa", "keenable", "parallel"]


def test_auto_without_keys_is_parallel_only(keys):
    assert isinstance(flow._build_search_backend("auto"), sb.ParallelBackend)


def test_auto_ignores_empty_key(keys):
    keys(SERPER_API_KEY="", EXA_API_KEY="e")
    assert _names(flow._build_search_backend("auto")) == ["exa", "parallel"]


def test_list_keeps_given_order(keys):
    keys(SERPER_API_KEY="s", EXA_API_KEY="e")
    assert _names(flow._build_search_backend(["exa", "serper"])) == ["exa", "serper"]


def test_tuple_accepted(keys):
    keys(SERPER_API_KEY="s", EXA_API_KEY="e")
    assert _names(flow._build_search_backend(("exa", "serper"))) == ["exa", "serper"]


def test_one_item_list_is_single_backend(keys):
    assert isinstance(flow._build_search_backend(["parallel"]), sb.ParallelBackend)


def test_list_with_missing_key_raises(keys):
    with pytest.raises(ValueError, match="SERPER_API_KEY"):
        flow._build_search_backend(["serper", "parallel"])


@pytest.mark.parametrize("selection", [[], ["auto"], ["serper", "bogus"], "bogus"])
def test_invalid_selections_raise(keys, selection):
    keys(SERPER_API_KEY="s")
    with pytest.raises(ValueError):
        flow._build_search_backend(selection)


def test_single_name_unchanged(keys):
    keys(SERPER_API_KEY="s")
    assert isinstance(flow._build_search_backend("serper"), sb.SerperBackend)


def test_agent_wrapper_accepts_list(keys):
    assert isinstance(agent._build_search_backend(["parallel"]), sb.ParallelBackend)


@pytest.mark.integration
async def test_live_wrong_serper_key_falls_back_to_parallel(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "invalid-key-for-fallback-test")
    # Explicit chain, never "auto": auto would spend Exa or Keenable credits when those keys are set.
    backend = flow._build_search_backend(["serper", "parallel"])
    response = await backend.search("FAO food price index", max_results=3)
    assert response.backend == "parallel"
    assert response.results
