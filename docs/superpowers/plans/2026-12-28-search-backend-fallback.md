# Search Backend Fallback ("auto" mode) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `search_backend="auto"` or a list of backend names builds a chain that moves to the next search backend when the current one fails, and the result records which backend served each query.

**Architecture:** A new `FallbackBackend` implements the existing `SearchBackend` interface and wraps an ordered list of backends, keeping one "current" index that only moves forward. `_build_search_backend` expands `"auto"` or a list into that chain. Each backend stamps its name on the `SearchResponse`, and the name flows through `ResearchTracker.record_search` into `SearchQuery.backend`.

**Tech Stack:** Python 3.13, asyncio, pydantic v2, pytest + pytest-asyncio (`asyncio_mode = "auto"`).

**Spec:** `docs/superpowers/specs/2026-12-28-search-backend-fallback-design.md`

## Global Constraints

- Run everything through the project environment: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout <command>`.
- No dependency installs. No new dependencies.
- No git commands that change the repository (add, commit, branch, stash). The owner commits.
- No cooldowns, timers, failure counters or provider-specific error classification. Any `Exception` moves the chain forward; it never moves back.
- Chain state lives in the `FallbackBackend` instance only. No module-level state.
- Default stays `search_backend="serper"`. A single backend name behaves exactly as before.
- Auto order is exactly: `serper`, `exa`, `keenable` (each only if its key env var is non-empty), then `parallel` always.
- Switch warnings log the exception text, never the raw response body, and never an API key.
- Match existing style; line length 120; touch only what each task lists.
- Unit tests must not hit the network. Run them with `-m "not integration"`.

## Review Focus

Conditions the spec implies that are most likely to bite a user; each has a test in the task named.

1. A backend that returns zero results is not a failure: the chain must not switch (Task 2).
2. Domain filters and locale hints must reach the fallback backend unchanged after a switch (Task 2).
3. A key env var set to an empty string must count as "no key" in auto mode (Task 3).
4. A tuple such as `("exa", "serper")` should work like a list, not raise "unknown backend" (Task 3).
5. When every backend in the chain fails, the run must carry on as it does today for a failed search (query logged, no results), not crash (Task 2, via the raised error; `_execute_searches` already catches it).

## File Structure

- `src/web_scout/search_backends.py` — add `name` to each backend, `backend` to `SearchResponse`, and the new `FallbackBackend`.
- `src/web_scout/models.py` — `SearchQuery.backend`.
- `src/web_scout/tools/tracker.py` — `record_search(..., backend=...)`.
- `src/web_scout/tools/search.py` and `src/web_scout/_pipeline_flow.py` — pass the name to the tracker; `_build_search_backend` selection.
- `src/web_scout/agent.py` — type hints and docstring.
- `tests/test_fallback_backend.py` — all new tests (new file).
- `README.md`, `docs/configuration.md`, `CHANGELOG.md` — documentation.

---

### Task 1: Record which backend served each query

**Files:**
- Modify: `src/web_scout/search_backends.py` (`SearchResponse`, `SearchBackend`, the four backends)
- Modify: `src/web_scout/models.py` (`SearchQuery`)
- Modify: `src/web_scout/tools/tracker.py:88-107` (`record_search`)
- Modify: `src/web_scout/_pipeline_flow.py` (`_execute_searches`, the `tracker.record_search` call)
- Modify: `src/web_scout/tools/search.py` (the `tracker.record_search` call near line 110)
- Test: `tests/test_fallback_backend.py` (create)

**Interfaces:**
- Produces: `SearchResponse.backend: Optional[str] = None`; class attribute `SearchBackend.name: str = ""` overridden as `"serper"`, `"exa"`, `"keenable"`, `"parallel"`; `SearchQuery.backend: Optional[str] = None`; `ResearchTracker.record_search(..., backend: Optional[str] = None)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_fallback_backend.py`

```python
from unittest.mock import AsyncMock

from web_scout import search_backends as sb
from web_scout.models import SearchQuery


async def test_keenable_and_parallel_stamp_name_on_early_return():
    assert (await sb.KeenableBackend("k").search("q", max_results=0)).backend == "keenable"
    assert (await sb.ParallelBackend().search("q", max_results=0)).backend == "parallel"


async def test_serper_and_exa_stamp_name(monkeypatch):
    monkeypatch.setattr(sb, "_post_with_retries", AsyncMock(return_value={"organic": [], "results": []}))
    assert (await sb.SerperBackend("k").search("q")).backend == "serper"
    assert (await sb.ExaBackend("k").search("q")).backend == "exa"


def test_search_query_backend_defaults_to_none():
    assert SearchQuery(query="q", num_results_returned=0).backend is None
```

Add two tracker tests, constructing `ResearchTracker` the way `tests/test_pipeline.py` does:
- `test_record_search_stores_backend`: `record_search("q", 0, None, [], backend="exa")` then the last recorded `SearchQuery.backend == "exa"`.
- `test_direct_query_has_no_backend`: after `record_direct_query("q")` the recorded `SearchQuery.backend is None`.

Add `test_execute_searches_passes_backend_to_tracker`: a fake backend whose `search` returns `sb.SearchResponse(results=[], backend="exa")`; call `flow._execute_searches(backend=fake, search_queries=["q"], include_domains=None, tracker=tracker)`; the recorded `SearchQuery.backend == "exa"`.

- [ ] **Step 2: Run to verify they fail**

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout pytest tests/test_fallback_backend.py -m "not integration" -q`
Expected: FAIL (`SearchResponse` has no `backend`, `record_search` rejects `backend`).

- [ ] **Step 3: Implement**

- `SearchResponse`: add `backend: Optional[str] = None` as the last field.
- `SearchBackend`: add `name: str = ""` with a one-line note in the class docstring that it is the name recorded in results. Set `name` on each of the four backends.
- Every `SearchResponse(...)` returned by the four backends, including the `max_results <= 0` early returns in `KeenableBackend` and `ParallelBackend`, passes `backend=self.name`.
- `SearchQuery`: `backend: Optional[str] = Field(default=None, description="Search backend that served this query")`.
- `record_search`: new keyword `backend: Optional[str] = None`, stored on the `SearchQuery`.
- Both `tracker.record_search(...)` call sites pass `backend=response.backend`.

- [ ] **Step 4: Run to verify they pass**, then the existing backend and pipeline tests

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout pytest tests/test_fallback_backend.py tests/test_search_backends.py tests/test_keenable_backend.py tests/test_parallel_backend.py tests/test_pipeline.py -m "not integration" -q`
Expected: PASS.

---

### Task 2: `FallbackBackend`

**Files:**
- Modify: `src/web_scout/search_backends.py` (new class at the end; module docstring gains one bullet for it)
- Test: `tests/test_fallback_backend.py`

**Interfaces:**
- Consumes: `SearchBackend`, `SearchResponse`, `SearchBackend.name` from Task 1.
- Produces: `FallbackBackend(backends: List[SearchBackend])`, a `SearchBackend` with `name = "fallback"`; raises `ValueError("FallbackBackend needs at least one backend")` on an empty list.

- [ ] **Step 1: Write the failing tests**

Use one helper in the test file:

```python
class FakeBackend(sb.SearchBackend):
    def __init__(self, name, error=None, gate=None):
        self.name, self.error, self.gate, self.calls = name, error, gate, []

    async def search(self, query, max_results=5, include_domains=None, exclude_domains=None,
                     country_code=None, language_code=None):
        self.calls.append((query, max_results, include_domains, exclude_domains, country_code, language_code))
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return sb.SearchResponse(results=[], query=query, backend=self.name)
```

Tests, each asserting exactly this:
- `test_first_backend_serves_when_healthy`: chain `[a, b]`; response `.backend == "a"`; `b.calls == []`.
- `test_empty_results_do_not_switch`: `a` returns no results; two searches; `b.calls == []`.
- `test_moves_on_and_stays`: `a` raises `RuntimeError("boom")`; first search returns `.backend == "b"`; a second search adds no call to `a` (`len(a.calls) == 1`).
- `test_hops_twice`: `a` and `b` raise; response `.backend == "c"`.
- `test_last_failure_is_raised`: `a` and `b` raise; `pytest.raises(RuntimeError)`.
- `test_arguments_forwarded_after_switch`: `a` raises; search with `max_results=7, include_domains=["fao.org"], exclude_domains=["x.com"], country_code="KE", language_code="sw"`; `b.calls[0] == a.calls[0]`.
- `test_concurrent_failures_advance_one_step_and_log_once(caplog)`: `a` raises and waits on an `asyncio.Event` gate; chain `[a, b, c]`; start five searches with `asyncio.gather`, yield once with `await asyncio.sleep(0)`, set the gate; all five return `.backend == "b"`; `c.calls == []`; exactly one WARNING record from logger `web_scout.search_backends`.
- `test_caller_cancellation_does_not_switch`: `a` waits on a gate that is never set; create a task for the search, yield, cancel it; `pytest.raises(asyncio.CancelledError)`; `b.calls == []`.
- `test_switch_warning_names_both_backends_without_key(caplog)`: `a` raises `RuntimeError("401 unauthorized")`; the one WARNING message contains `"a"` and `"b"` and `"401 unauthorized"`.
- `test_empty_chain_rejected`: `pytest.raises(ValueError)` for `sb.FallbackBackend([])`.

- [ ] **Step 2: Run to verify they fail**

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout pytest tests/test_fallback_backend.py -m "not integration" -q`
Expected: FAIL with `AttributeError: ... has no attribute 'FallbackBackend'`.

- [ ] **Step 3: Implement `FallbackBackend`**

The advance rule is the part the tests do not fully determine, so it is fixed here:

```python
async def search(self, query, max_results=5, include_domains=None, exclude_domains=None,
                 country_code=None, language_code=None) -> SearchResponse:
    while True:
        index = self._current
        backend = self._backends[index]
        try:
            return await backend.search(
                query,
                max_results=max_results,
                include_domains=include_domains,
                exclude_domains=exclude_domains,
                country_code=country_code,
                language_code=language_code,
            )
        except Exception as exc:
            if index == len(self._backends) - 1:
                raise
            # Concurrent searches can fail on the same backend; only the first one advances and logs.
            if self._current == index:
                self._current = index + 1
                logger.warning(
                    "[search] backend %s failed (%s); switching to %s",
                    backend.name, exc, self._backends[index + 1].name,
                )
```

Class docstring states the contract: ordered chain, moves forward on any `Exception`, never back, state lasts for the life of the instance (one research run).

- [ ] **Step 4: Run to verify they pass**

Run: same command as Step 2.
Expected: PASS.

---

### Task 3: Select the chain with `"auto"` or a list

**Files:**
- Modify: `src/web_scout/_pipeline_flow.py:289-317` (`_build_search_backend`) and the `search_backend: str` hint at `:1236`
- Modify: `src/web_scout/agent.py` (hints at `:119`, `:195`, `:240`; `run_web_research` docstring)
- Test: `tests/test_fallback_backend.py`

**Interfaces:**
- Consumes: `FallbackBackend` from Task 2.
- Produces: `_build_search_backend(search_backend: str | Sequence[str])` returning a single backend or a `FallbackBackend`; `run_web_research(search_backend: str | list[str] = "serper")`.

- [ ] **Step 1: Write the failing tests**

Each test first clears `SERPER_API_KEY`, `EXA_API_KEY`, `KEENABLE_API_KEY` with `monkeypatch.delenv(..., raising=False)`, then sets what it needs. `names(b)` is a test helper returning `[x.name for x in b._backends]`.

- `test_auto_uses_present_keys_in_order`: Serper and Keenable keys set; `flow._build_search_backend("auto")` is a `FallbackBackend` with names `["serper", "keenable", "parallel"]`.
- `test_auto_all_keys`: all three set; names `["serper", "exa", "keenable", "parallel"]`.
- `test_auto_without_keys_is_parallel_only`: result is a `ParallelBackend`, not a `FallbackBackend`.
- `test_auto_ignores_empty_key`: `SERPER_API_KEY=""`, Exa key set; names `["exa", "parallel"]`.
- `test_list_keeps_given_order`: Serper and Exa keys set; `["exa", "serper"]` gives names `["exa", "serper"]`.
- `test_tuple_accepted`: `("exa", "serper")` gives the same.
- `test_one_item_list_is_single_backend`: `["parallel"]` returns a `ParallelBackend`.
- `test_list_with_missing_key_raises`: `["serper", "parallel"]` with no Serper key raises `ValueError` matching `SERPER_API_KEY`.
- `test_invalid_selections_raise` (parametrized over `[]`, `["auto"]`, `["serper", "bogus"]`, `"bogus"`): `ValueError`.
- `test_single_name_unchanged`: Serper key set; `"serper"` returns a `SerperBackend`.
- `test_agent_wrapper_accepts_list`: `agent._build_search_backend(["parallel"])` returns a `ParallelBackend`.

Live check, same file:

```python
@pytest.mark.integration
async def test_live_wrong_serper_key_falls_back_to_parallel(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "invalid-key-for-fallback-test")
    # Explicit chain, never "auto": auto would spend Exa or Keenable credits when those keys are set.
    backend = flow._build_search_backend(["serper", "parallel"])
    response = await backend.search("FAO food price index", max_results=3)
    assert response.backend == "parallel"
    assert response.results
```

- [ ] **Step 2: Run to verify they fail**

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout pytest tests/test_fallback_backend.py -m "not integration" -q`
Expected: the new selection tests FAIL (`"auto"` and lists raise "Unknown search_backend").

- [ ] **Step 3: Implement**

- Keep the existing per-name branches as the single-backend path. On top of it:
  - a `str` equal to `"auto"` becomes the name list from Global Constraints (key present means `os.getenv(...)` is truthy);
  - any other `str` is the single-backend path, unchanged;
  - a `list` or `tuple` must be non-empty and must not contain `"auto"`, else `ValueError`;
  - one resolved name returns that backend directly; two or more return `FallbackBackend([...])`.
- Check `isinstance(value, str)` before treating the value as a sequence.
- The unknown-name message lists `'auto'` alongside the four names.
- Update the four type hints to `str | list[str]`.
- `run_web_research` docstring gains one paragraph: `search_backend` takes a name, `"auto"` (keys present, in the order Serper, Exa, Keenable, then keyless Parallel) or a list; on a failed search the run moves to the next backend and stays there; each `SearchQuery.backend` records which one served it.

- [ ] **Step 4: Run to verify they pass**, with the full unit suite, lint and types

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout pytest -m "not integration" -q`
Expected: PASS, no new failures.

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout ruff check src tests` and `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout mypy`
Expected: no new findings.

- [ ] **Step 5: Run the free live check**

Run: `conda run -p /Users/riccardo/.local/share/mamba/envs/web-scout pytest tests/test_fallback_backend.py -m integration -q`
Expected: PASS, with one warning in the log naming `serper` as failed and `parallel` as the new backend. A failure caused by Parallel's anonymous rate limit is reported as such, not treated as a code defect.

---

### Task 4: Documentation

**Files:**
- Modify: `README.md` (Quick start paragraph near line 114; `search_backend` row near line 242; the `SearchQuery` example under "The return value is an audit trail" if it lists the fields)
- Modify: `docs/configuration.md` ("Search backends" section; the `search_backend=` comment near line 143)
- Modify: `CHANGELOG.md`

**Interfaces:**
- Consumes: the behaviour from Tasks 1–3.

- [ ] **Step 1: README**

- After the three `export` lines, one short paragraph: setting any of `SERPER_API_KEY`, `EXA_API_KEY`, `KEENABLE_API_KEY` and passing `search_backend="auto"` uses them in turn and ends on keyless Parallel, so a run keeps going when a free tier runs out; link to the Configuration section.
- Option row becomes: `"exa"`, `"keenable"`, `"parallel"` (keyless), `"auto"` (use every key that is set, falling back in turn) or a list such as `["exa", "serper"]`.

- [ ] **Step 2: `docs/configuration.md`**

Add a subsection "Automatic fallback (`search_backend="auto"`)" to "Search backends" containing:
- a usage example for `"auto"` and one for a list;
- the rule in plain words: order Serper, Exa, Keenable, then Parallel; a failed search moves the run to the next backend for the rest of that run; the next run starts from the first again; each switch is logged as a warning; `result.queries[i].backend` shows which backend served each query;
- this table, followed by the sentence "Free tiers as published on 2026-12-28; check each provider's pricing page for current terms.":

| Provider | Env var | Free tier | Get a key |
|---|---|---|---|
| [Serper](https://serper.dev) | `SERPER_API_KEY` | 2,500 queries, no card | https://serper.dev/signup |
| [Exa](https://exa.ai/pricing) | `EXA_API_KEY` | $10 of credits, renews monthly | https://dashboard.exa.ai/api-keys |
| [Keenable](https://docs.keenable.ai/credits.md) | `KEENABLE_API_KEY` | 100,000 requests a month | https://app.keenable.ai/signup |
| [Parallel](https://parallel.ai/pricing) | none | keyless, rate-limited | nothing to do |

- a note that Serper's free queries do not appear to renew while Exa's and Keenable's do, so a list such as `["keenable", "exa", "serper"]` spends renewing credits first.

Update the `search_backend=` comment near line 143 to mention `"auto"` and the list form.

- [ ] **Step 3: CHANGELOG**

Add an `## [Unreleased]` section above `## [1.15.2]` with an `### Added` entry covering: `search_backend="auto"` and list form; move-forward-on-failure rule; `SearchQuery.backend`. Do not change the version in `pyproject.toml`; the owner picks the release number.

- [ ] **Step 4: Verify**

Run: `grep -n '"auto"' README.md docs/configuration.md CHANGELOG.md`
Expected: at least one hit in each file. Read the rendered table once for broken links or columns.
