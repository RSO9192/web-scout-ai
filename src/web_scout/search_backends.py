"""Pluggable search backends for web discovery.

Provides a ``SearchBackend`` ABC with concrete implementations:

- ``SerperBackend`` — Google-quality results via serper.dev
                      (requires ``SERPER_API_KEY`` env var)
- ``ExaBackend``    — neural/auto search via exa.ai
                      (requires ``EXA_API_KEY`` env var)

- ``ParallelBackend`` - keyless search via Parallel MCP
- ``KeenableBackend`` - web search via the Keenable API
                        (requires ``KEENABLE_API_KEY`` env var)
- ``FallbackBackend`` - ordered chain of backends; moves to the next one
                        when a search fails

Adding a new backend
--------------------
1. Subclass ``SearchBackend`` and implement the ``search()`` coroutine.
2. Return a ``SearchResponse`` with normalized ``SearchResult`` items
   (title, url, snippet).
3. Add a branch for ``search_backend="your_name"`` in
   ``_build_search_backend()`` (_pipeline_flow.py).
4. Open a pull request — contributions welcome!
"""

import abc
import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    """Single search result from any backend."""

    title: str
    url: str
    snippet: str


@dataclass
class SearchResponse:
    """Search results from a backend."""

    results: List[SearchResult]
    query: str = ""
    country_name: Optional[str] = None
    country_code: Optional[str] = None
    language_code: Optional[str] = None
    backend: Optional[str] = None


class SearchBackend(abc.ABC):
    """Abstract interface for web search backends.

    To contribute a new backend: subclass this, implement ``search()``,
    and wire it into the backend-selection block in ``agent.py``.

    ``exclude_domains`` is best-effort: backends with native exclusion
    (e.g. Exa) apply it at the API; backends without (e.g. Serper) may
    ignore it.  Callers must always post-filter result URLs.

    ``country_code`` and ``language_code`` are backend-neutral localization
    hints. Backends apply the capabilities they support and otherwise rely on
    the localized query text.

    ``name`` is the backend name recorded on each ``SearchResponse``.
    """

    name: str = ""

    @abc.abstractmethod
    async def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        country_code: Optional[str] = None,
        language_code: Optional[str] = None,
    ) -> SearchResponse: ...


# Transient statuses shared by all HTTP backends: rate-limit + server errors.
_RETRY_STATUSES = (429, 500, 502, 503, 504)
_MAX_RETRIES = 3
_BASE_DELAY = 1.0  # seconds; doubles each retry


async def _post_with_retries(
    url: str, headers: Dict[str, str], payload: dict, label: str, client: Any = None, timeout: float = 45
) -> dict:
    """POST ``payload`` to ``url``, retrying transient failures with backoff.

    Retries up to ``_MAX_RETRIES`` times on HTTP 429 or 5xx, raises on any
    other error status, and returns the decoded JSON body.  Uses the shared
    search client unless ``client`` is given; ``timeout`` (seconds) bounds
    the whole retry loop.
    """

    from .scraping._resources import search_client
    from .scraping.utils import annotate_network_error

    started = time.perf_counter()
    client = client or search_client()
    async with asyncio.timeout(timeout):
        for attempt in range(_MAX_RETRIES):
            try:
                resp = await client.post(url, headers=headers, json=payload)
            except Exception as exc:
                raise annotate_network_error(exc, url=url, method="POST", headers=headers)
            if resp.status_code in _RETRY_STATUSES and attempt < _MAX_RETRIES - 1:
                delay = _BASE_DELAY * (2**attempt)
                retry_after = resp.headers.get("retry-after", "")
                if retry_after:
                    try:
                        seconds = float(retry_after)
                    except ValueError:
                        try:
                            seconds = (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
                        except (ValueError, TypeError, OverflowError):
                            seconds = 0
                    delay = max(delay, seconds)
                reason = "rate-limited" if resp.status_code == 429 else f"server error {resp.status_code}"
                logger.warning(
                    "[%s] %s (attempt %d/%d), retrying in %.1fs",
                    label,
                    reason,
                    attempt + 1,
                    _MAX_RETRIES,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            try:
                resp.raise_for_status()
            except Exception as exc:
                raise annotate_network_error(exc, url=url, method="POST", headers=headers)
            from .scraping.utils import log_fetch

            log_fetch(url, status=resp.status_code, via=f"search:{label}", bytes_=len(resp.content))
            logger.debug("[search-timing] backend=%s seconds=%.3f", label, time.perf_counter() - started)
            return resp.json()
    return {}


_RESOLVE_PASSES = 2
_RESOLVE_TIMEOUT = 60.0  # seconds, per pass; /resolve took up to ~25 s per call in live tests
_MAX_RETRY_AFTER = 30.0  # seconds; Serper says links all redirect ~30 s after the search


def _is_goto_link(link: str) -> bool:
    parts = urlparse(link)
    return parts.netloc in ("google.com", "www.google.com") and parts.path == "/goto"


async def _resolve_goto_links(data: dict, headers: Dict[str, str]) -> dict:
    """Return the Serper response ``data`` with Google goto links replaced by real URLs.

    Since 2026-10-30 Google may return ``google.com/goto`` redirect links for
    results after the top ~3.  Serper's free ``/resolve`` endpoint takes the
    search response and returns it with real links; links not ready yet stay
    goto links and the response carries ``retryAfter`` seconds, after which
    a second pass is sent.  Links still unresolved afterwards, or all goto
    links if ``/resolve`` fails, are dropped: a google.com link defeats
    domain filters, dedup and citations.
    """
    from .scraping._resources import resolve_client

    for attempt in range(_RESOLVE_PASSES):
        if not any(_is_goto_link(item.get("link", "")) for item in data.get("organic", [])):
            break
        try:
            if attempt:
                await asyncio.sleep(min(float(data.get("retryAfter") or 0), _MAX_RETRY_AFTER))
            data = await _post_with_retries(
                "https://google.serper.dev/resolve",
                headers=headers,
                payload=data,
                label="Serper resolve",
                client=resolve_client(),
                timeout=_RESOLVE_TIMEOUT,
            )
        except Exception as exc:
            logger.warning("[Serper] /resolve failed: %s", exc)
            break

    organic = data.get("organic", [])
    kept = [item for item in organic if not _is_goto_link(item.get("link", ""))]
    if len(kept) < len(organic):
        logger.warning("[Serper] dropping %d unresolved goto links", len(organic) - len(kept))
    return {**data, "organic": kept}


class SerperBackend(SearchBackend):
    """Google Search via Serper.dev API.

    Requires ``SERPER_API_KEY`` environment variable.  Returns Google-quality
    results with rich snippets.  The ``site:`` operator is natively strict
    in Google, so no post-filtering is needed.  ``exclude_domains`` is
    ignored: Google has no native exclusion filter, and ``-site:`` operators
    would eat into its ~32-term query limit — callers post-filter instead.
    Locale hints map to Serper's ``gl`` and ``hl`` request fields.

    Retries transient failures via ``_post_with_retries``.
    """

    name = "serper"

    def __init__(self, api_key: str):
        self._api_key = api_key

    async def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        country_code: Optional[str] = None,
        language_code: Optional[str] = None,
    ) -> SearchResponse:
        effective_query = query
        if include_domains:
            site_clause = " OR ".join(f"site:{d}" for d in include_domains)
            effective_query = f"({site_clause}) {effective_query}"

        payload: dict = {"q": effective_query, "num": max_results}
        if country_code:
            payload["gl"] = country_code.lower()
        if language_code:
            payload["hl"] = language_code.lower()

        headers = {
            "X-API-KEY": self._api_key,
            "Content-Type": "application/json",
        }
        data = await _post_with_retries(
            "https://google.serper.dev/search",
            headers=headers,
            payload=payload,
            label="Serper",
        )
        data = await _resolve_goto_links(data, headers)

        results = [
            SearchResult(
                title=item.get("title", "Untitled"),
                url=item.get("link", ""),
                snippet=item.get("snippet", ""),
            )
            for item in data.get("organic", [])
            if item.get("link")
        ][:max_results]

        return SearchResponse(
            results=results,
            query=query,
            country_code=country_code,
            language_code=language_code,
            backend=self.name,
        )


class ExaBackend(SearchBackend):
    """Neural web search via the exa.ai ``/search`` API.

    Requires ``EXA_API_KEY`` environment variable.  Uses ``type="auto"``
    (Exa picks the best strategy per query) and requests ``highlights`` —
    query-relevant sentences from each page — to fill the ``snippet`` field,
    since bare Exa results carry no snippet.  Domain filters map to Exa's
    native ``includeDomains``/``excludeDomains``.
    ``country_code`` maps to Exa's ``userLocation``; Exa has no separate
    query-language field, so language targeting comes from the query text.

    Google SERP extras (related searches, People Also Ask, knowledge graph)
    do not exist in Exa and are returned empty.

    Retries transient failures via ``_post_with_retries``.
    """

    name = "exa"

    def __init__(self, api_key: str):
        self._api_key = api_key

    async def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        country_code: Optional[str] = None,
        language_code: Optional[str] = None,
    ) -> SearchResponse:
        payload: dict = {
            "query": query,
            "numResults": max_results,
            "type": "auto",
            # Richer than a Google snippet (feeds the coverage evaluator's
            # unscraped-candidate list) but capped: uncapped highlights were
            # observed at ~8k chars per result, bloating evaluator prompts.
            "contents": {"highlights": {"maxCharacters": 1000}},
        }
        if include_domains:
            payload["includeDomains"] = include_domains
        if exclude_domains:
            payload["excludeDomains"] = exclude_domains
        if country_code:
            payload["userLocation"] = country_code.upper()

        data = await _post_with_retries(
            "https://api.exa.ai/search",
            headers={
                "x-api-key": self._api_key,
                "Content-Type": "application/json",
            },
            payload=payload,
            label="Exa",
        )

        results = [
            SearchResult(
                title=item.get("title") or "Untitled",
                url=item.get("url", ""),
                snippet=" … ".join(h.strip() for h in item.get("highlights", []) if h and h.strip()),
            )
            for item in data.get("results", [])
            if item.get("url")
        ][:max_results]

        return SearchResponse(
            results=results,
            query=query,
            country_code=country_code,
            language_code=language_code,
            backend=self.name,
        )


class KeenableBackend(SearchBackend):
    """Web search via the Keenable ``/v1/search`` API.

    Requires ``KEENABLE_API_KEY`` environment variable (sent as
    ``X-API-Key``).  One include domain maps to the native ``site`` field;
    several become ``site:`` terms joined with ``OR`` in the query, which
    Keenable treats as a hard filter.  ``exclude_domains`` maps to the
    native ``exclude_domains`` field.  Keenable has no country or language
    fields, so localization comes from the query text.  Snippets are capped
    at 1,000 characters to keep evaluator prompts small.

    Retries transient failures via ``_post_with_retries``.
    """

    name = "keenable"
    API_URL = "https://api.keenable.ai/v1/search"

    def __init__(self, api_key: str):
        self._api_key = api_key

    async def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        country_code: Optional[str] = None,
        language_code: Optional[str] = None,
    ) -> SearchResponse:
        if max_results <= 0:
            return SearchResponse(
                results=[],
                query=query,
                country_code=country_code,
                language_code=language_code,
                backend=self.name,
            )

        payload: dict = {
            "query": query,
            # Keenable accepts 1-50 results per request.
            "max_results": min(max_results, 50),
            "snippet_max_length": 1000,
        }
        if include_domains and len(include_domains) == 1:
            payload["site"] = include_domains[0]
        elif include_domains:
            site_clause = " OR ".join(f"site:{d}" for d in include_domains)
            payload["query"] = f"({site_clause}) {query}"
        if exclude_domains:
            payload["exclude_domains"] = list(exclude_domains)

        data = await _post_with_retries(
            self.API_URL,
            headers={
                "X-API-Key": self._api_key,
                "Content-Type": "application/json",
            },
            payload=payload,
            label="Keenable",
        )

        results = [
            SearchResult(
                title=item.get("title") or "Untitled",
                url=item.get("url", ""),
                snippet=(item.get("snippet") or "").strip(),
            )
            for item in data.get("results", [])
            if item.get("url")
        ][:max_results]

        return SearchResponse(
            results=results,
            query=query,
            country_code=country_code,
            language_code=language_code,
            backend=self.name,
        )


class ParallelBackend(SearchBackend):
    """Anonymous web search via Parallel MCP (Fast mode).

    Uses the Streamable HTTP client already provided by openai-agents. Domain
    and locale hints guide the search; domain constraints are also enforced
    locally because anonymous MCP connections do not support native filters.
    Source reading remains with the existing scraping pipeline.
    """

    name = "parallel"
    API_URL = "https://mcp.parallel.ai/mcp"

    def __init__(self):
        import uuid

        # Reuse the same identity across related searches, including failures.
        self._session_id = uuid.uuid4().hex

    async def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        country_code: Optional[str] = None,
        language_code: Optional[str] = None,
    ) -> SearchResponse:
        import json
        from urllib.parse import urlparse

        from agents.mcp import MCPServerStreamableHttp

        if max_results <= 0:
            return SearchResponse(
                results=[],
                query=query,
                country_code=country_code,
                language_code=language_code,
                backend=self.name,
            )

        objective = query
        if include_domains:
            objective += "\nFind sources within these domains: " + ", ".join(include_domains)
        if exclude_domains:
            objective += "\nAvoid these domains: " + ", ".join(exclude_domains)
        if country_code:
            objective += f"\nPrefer sources relevant to country code {country_code}."
        if language_code:
            objective += f"\nPrefer sources in language code {language_code}."

        async def call_search():
            async with MCPServerStreamableHttp(
                params={
                    "url": self.API_URL,
                    "headers": {"User-Agent": "web-scout-ai (+https://github.com/RSO9192/web-scout-ai)"},
                    "timeout": 15,
                    "sse_read_timeout": 45,
                },
                client_session_timeout_seconds=45,
            ) as server:
                return await server.call_tool(
                    "web_search",
                    {"objective": objective, "search_queries": [query], "session_id": self._session_id},
                )

        # The MCP transport can cancel its owning task on an HTTP failure.
        # Isolate that cancellation while preserving cancellation by our caller.
        try:
            result = await asyncio.create_task(call_search())
        except asyncio.CancelledError as exc:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise
            from .scraping.utils import with_request_context

            raise RuntimeError(
                with_request_context(
                    "Parallel MCP transport cancelled the search",
                    url=self.API_URL,
                    method="POST",
                    headers={"User-Agent": "web-scout-ai (+https://github.com/RSO9192/web-scout-ai)"},
                )
            ) from exc

        text = "\n".join(block.text for block in result.content if block.type == "text")
        if result.is_error:
            from .scraping.utils import with_request_context

            raise RuntimeError(
                with_request_context(
                    f"Parallel search failed: {text}",
                    url=self.API_URL,
                    method="POST",
                    headers={"User-Agent": "web-scout-ai (+https://github.com/RSO9192/web-scout-ai)"},
                )
            )
        data = result.structured_content
        if data is None:
            data = json.loads(text)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise ValueError("Parallel search returned an invalid results payload")
        if data.get("errors"):
            from .scraping.utils import with_request_context

            raise RuntimeError(
                with_request_context(
                    f"Parallel search failed: {data['errors']}",
                    url=self.API_URL,
                    method="POST",
                    headers={"User-Agent": "web-scout-ai (+https://github.com/RSO9192/web-scout-ai)"},
                )
            )

        def matches(host: str, domain: str) -> bool:
            domain = domain.strip().lower().strip(".").removeprefix("www.")
            return bool(domain) and (host == domain or host.endswith("." + domain))

        results = []
        for item in data["results"]:
            url = item.get("url") or ""
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower().rstrip(".")
            if parsed.scheme not in {"http", "https"} or not host:
                continue
            if include_domains and not any(matches(host, d) for d in include_domains):
                continue
            if exclude_domains and any(matches(host, d) for d in exclude_domains):
                continue
            results.append(
                SearchResult(
                    title=item.get("title") or "Untitled",
                    url=url,
                    snippet=" … ".join(excerpt.strip() for excerpt in item.get("excerpts", []) if excerpt.strip()),
                )
            )
            if len(results) >= max_results:
                break

        return SearchResponse(
            results=results,
            query=query,
            country_code=country_code,
            language_code=language_code,
            backend=self.name,
        )


class FallbackBackend(SearchBackend):
    """Ordered chain of backends that moves to the next one when a search fails.

    Searches go to the current backend, starting with the first.  Any
    ``Exception`` from it moves the chain one step forward and the same query
    is retried there; the chain never moves back.  When the last backend
    fails, its error is raised.  The position lasts for the life of the
    instance, which the pipeline builds once per research run.
    """

    # Only a label for the chain itself: responses carry the name of the inner backend that served them.
    name = "fallback"

    def __init__(self, backends: List[SearchBackend]):
        if not backends:
            raise ValueError("FallbackBackend needs at least one backend")
        self._backends = list(backends)
        self._current = 0

    async def search(
        self,
        query: str,
        max_results: int = 5,
        include_domains: Optional[List[str]] = None,
        exclude_domains: Optional[List[str]] = None,
        country_code: Optional[str] = None,
        language_code: Optional[str] = None,
    ) -> SearchResponse:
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
                        backend.name,
                        exc,
                        self._backends[index + 1].name,
                    )
