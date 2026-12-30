# Search backend fallback ("auto" mode) — design

Date: 2026-12-28. Status: approved; reviewed by Gemini Neon, clarifications folded in.

## Intent

Let users run web-scout on free search credits without managing them. A user
sets keys for the providers they have; the library uses one backend and moves
to the next when it stops working (free credits gone, key rejected), ending on
keyless Parallel. Users should not have to pay or to switch backends by hand.

## Goals

- `search_backend="auto"`: a chain built from the keys present in the environment.
- `search_backend=["exa", "serper"]`: the same chain in a caller-chosen order.
- When a backend fails, the run moves to the next one and stays there.
- Logs say which backend failed and which one is now in use.
- The result says which backend served each query.
- README and `docs/configuration.md` explain auto mode, where to get each key, and the free tiers.

## Non-goals

- Cooldowns, timers or failure counters.
- Recognising each provider's "out of credits" response. Any failure moves on.
- Remembering a failed backend across runs, in memory or on disk.
- Several keys or accounts for one provider.
- Changing the default (`"serper"` stays; the README numbers are measured on it).
- Accepting a `SearchBackend` object in `search_backend`.
- An MCP server (dropped for now).
- Moving Parallel off `search.parallel.ai`, which Parallel now calls its legacy endpoint (separate change).

## Approaches considered

1. **Chain backend that moves forward on failure (chosen).** A
   `FallbackBackend` that implements the existing `SearchBackend` interface
   and wraps an ordered list. The search loop itself is unchanged; the
   touched places are listed under "Code touched". Trade-off: one run can mix backends, and one
   transient error retires a backend for the rest of that run.
2. **Chain with typed errors and an expiring cooldown.** Recognises each
   provider's exhaustion response and retires a backend for an hour across
   runs. Rejected by the user as more machinery than the feature needs; it
   also depends on exhaustion responses we cannot test.
3. **Pick one backend per run by checking balances first.** Serper exposes no
   documented balance endpoint and credits can still run out mid-run.
4. **Spread queries across all backends.** Every run mixes result styles for
   no gain over using them in sequence.

## Design

### Selecting the chain

- `search_backend` accepts a string or a list of backend names.
- `"auto"` expands to the backends whose key is set, in the order Serper, Exa,
  Keenable, followed always by Parallel. With no keys set it is Parallel only.
- A list is used in the order given. A named backend whose key is missing
  raises `ValueError`, as a single backend does today.
- A single name behaves exactly as today. A one-item list is the same as that name.
- An empty list, an unknown name, or `"auto"` inside a list raises `ValueError`.
  Check for `str` before treating the value as a list.
- `direct_url` mode uses no search backend, so the setting is not validated
  there and `SearchQuery.backend` stays `None`.

The auto order puts the default and best-measured backend first. The free
tiers differ: Serper's 2,500 queries appear to be one-time, while Exa and
Keenable renew monthly. A user who prefers to spend renewing credits first
passes a list.

### Fallback rule

The chain keeps one "current" backend, starting with the first.

- A search goes to the current backend.
- If it fails, for any reason, the chain moves to the next backend, logs the
  switch, and retries the same query there. It does not go back.
- If the last backend fails, the error is raised and `_execute_searches`
  handles it as it does today (logs it, returns no results for that query).
- The chain is built once per run (`_run_search_mode_impl`), so the next run
  starts again from the first backend. A dead backend costs one failed call
  per run.
- Searches in a batch run concurrently (`asyncio.gather` in
  `_execute_searches`), so several may fail on the same backend at once. Each
  search notes which backend it is about to use; after a failure it advances
  and logs only if that backend is still the current one, and otherwise just
  retries on whatever is current. The chain therefore moves one step and logs
  once, not once per query.
- Only `Exception` triggers a switch. A caller's `asyncio.CancelledError`
  propagates untouched; `ParallelBackend` already turns a transport-side
  cancellation into a `RuntimeError`, which is an ordinary failure here.
- Existing retries are unchanged: `_post_with_retries` still retries 429 and
  5xx before a search counts as failed.

### Visibility

- One warning per switch, naming the backend that failed, the error, and the
  backend now in use. Log the exception text (request headers are already
  redacted by `annotate_network_error`), not the raw response body, so a
  provider that echoes a key cannot leak it.
- `SearchResponse` and `SearchQuery` gain an optional `backend` field naming
  the backend that served the query, filled for every run including
  single-backend runs.

### Code touched

- `search_backends.py`: the new `FallbackBackend`; each backend's
  `SearchResponse` carries its name, including the early returns for
  `max_results <= 0`.
- `_pipeline_flow.py`: `_build_search_backend` (auto, list, validation) and
  `_execute_searches` (passes the name on).
- `models.py` and `tools/tracker.py`: the `backend` field and
  `record_search`; `tools/search.py` records searches too and needs the same.
- Type hints for `search_backend` in `agent.py` and `_pipeline_flow.py`
  (`str | list[str]`). No cache key uses `search_backend`.

### Documentation

- README: quick start mentions auto mode; the `search_backend` option row
  lists `"auto"` and the list form.
- `docs/configuration.md`: an auto-mode section and a table of providers:

| Provider | Env var | Free tier | Get a key |
|---|---|---|---|
| Serper | `SERPER_API_KEY` | 2,500 queries, no card | serper.dev/signup |
| Exa | `EXA_API_KEY` | $10 of credits, renews monthly | dashboard.exa.ai/api-keys |
| Keenable | `KEENABLE_API_KEY` | 100,000 requests a month | app.keenable.ai/signup |
| Parallel | none | keyless, rate-limited | nothing to do |

  Free-tier figures are as published on 2026-12-28 and are stated in the docs
  as subject to change, with a link to each provider's pricing page.
- CHANGELOG entry.

## Testing

- **Chain behaviour**, with fake backends and no network: moves on after a
  failure, stays on the new backend, hops twice when two backends fail,
  raises when the last one fails, advances one step and logs one switch under
  concurrent failures, lets a caller's cancellation through without
  switching, keeps API keys out of the switch warning.
- **Result:** `backend` is recorded for chain runs and single-backend runs,
  and is `None` in `direct_url` mode.
- **Selection:** `"auto"` with different sets of keys, list order, missing
  key, empty list, unknown name, `"auto"` inside a list.
- **Free live check:** one integration test runs the explicit chain
  `["serper", "parallel"]` with a deliberately wrong Serper key and asserts
  the query is served by Parallel. It must not use `"auto"`, which would
  spend Exa or Keenable credits if those keys are set. This exercises a real
  rejection without spending credits.

Because any failure moves on, the feature does not depend on how a provider
reports exhausted credits, and that response does not need to be reproduced.

## Reference: what providers return (researched 2026-12-28, not used by the code)

| Provider | Out of credits | Rejected key | Source |
|---|---|---|---|
| Serper | HTTP 400, "Not enough credits" | HTTP 403 | User-pasted errors; no official error reference |
| Exa | HTTP 402 | HTTP 401 | exa.ai/docs/admin/error-codes |
| Keenable | HTTP 402 | HTTP 401, HTTP 403 | docs.keenable.ai/errors.md |
| Parallel (keyless) | HTTP 429, no credits to exhaust | n/a | Status documented; body unknown |

## Left to the builder

- How the `backend` name reaches `ResearchTracker.record_search`.
- Wording of the switch warning.
