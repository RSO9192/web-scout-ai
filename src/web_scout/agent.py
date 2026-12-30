"""Web researcher deterministic pipeline facade.

Uses pluggable search backends (Serper, and community-contributed backends). A dedicated
content extractor sub-agent (Scrapling / Docling) scrapes and summarises
each URL so the main researcher only sees focused excerpts.

Three input modes — all share a single linear pipeline:

1. **Query-only** — open web search -> triage -> parallel scrape -> synthesis.
2. **Domain + query** — domain-restricted search -> parallel scrape -> optional deep scrape -> synthesis.
3. **Direct URL** — skip search, extract a given URL directly -> hub detection
   -> if list/database page: follow up to N item links + one pagination hop -> synthesis.

Two research depth presets control how aggressively the pipeline searches:

- ``"standard"`` (default) — 2 iterations, up to ~10 sources.
- ``"deep"`` — 3 iterations, more search queries, up to 25 sources (the per-run scrape limit).

Public API
----------
- ``run_web_research(query, models, ...)`` — full pipeline
"""

import asyncio
import logging
from typing import Any, Dict, List, Optional

from agents import Runner

from ._pipeline_flow import (
    _assemble_research_result,
    _rerank_followup_urls,
    _run_direct_url_mode,
    _run_search_mode_impl,
    _select_search_urls,
    _select_search_urls_with_model,
    _synthesise_result,
)
from ._pipeline_flow import (
    _build_query_agents as _build_query_agents_impl,
)
from ._pipeline_flow import (
    _build_search_backend as _build_search_backend_impl,
)
from ._pipeline_flow import (
    _evaluate_search_coverage as _evaluate_search_coverage_impl,
)
from ._pipeline_flow import (
    _search_and_scrape_iteration as _search_and_scrape_iteration_impl,
)
from ._pipeline_rules import (
    _build_citation_slots,
    _build_coverage_prompt,
    _build_exclude_domain_set,
    _build_synth_prompt,
    _diversify_search_urls,
    _extract_links_from_markdown,
    _extract_query_keywords,
    _find_next_page_url,
    _is_promising_followup_url,
    _is_same_domain,
    _looks_like_document_url,
    _looks_like_paginated_index_page,
    _normalize_domain,
    _query_prefers_data_pages,
    _query_prefers_report_pages,
    _rank_followup_candidates,
    _resolve_slot_citations,
    _score_followup_candidate,
)
from ._pipeline_types import (
    DEFAULT_FOLLOWUP_BACKEND,
    DEFAULT_WEB_RESEARCH_MODELS,
    FOLLOWUP_BACKENDS,
    CoverageEvaluation,
    FollowupSelection,
    SearchIterationResult,
    SearchLoopState,
    SearchQueryGeneration,
)
from ._prompts import (
    COVERAGE_EVALUATOR_INSTRUCTIONS,
    QUERY_GENERATOR_INSTRUCTIONS,
    SEARCH_RESULT_SELECTOR_INSTRUCTIONS,
    SYNTHESISER_INSTRUCTIONS,
)
from .models import WebResearchResult
from .tools import ResearchTracker, create_scrape_and_extract_tool

logger = logging.getLogger(__name__)

# Suppress verbose LiteLLM INFO logs (keep WARNING+ only)
logging.getLogger("LiteLLM").setLevel(logging.WARNING)
logging.getLogger("litellm").setLevel(logging.WARNING)


_DEPTH_PRESETS: dict[str, dict[str, Any]] = {
    "standard": {
        "max_iterations": 2,
        "queries_first": 3,
        "queries_followup": 2,
        "urls_first": 6,
        "urls_followup": 4,
        "hub_deepening_cap": 10,
        "evaluator_extra_prompt": None,
    },
    "deep": {
        "max_iterations": 3,
        "queries_first": 5,
        "queries_followup": 4,
        "urls_first": 12,
        "urls_followup": 8,
        "hub_deepening_cap": 15,
        "evaluator_extra_prompt": "Be extremely strict: do not consider the query fully answered unless the extracted data is of high quality, specific, and actionable.",
    },
}


def _build_search_backend(search_backend: str | list[str]):
    """Compatibility wrapper kept on the public module for tests and monkeypatching."""
    return _build_search_backend_impl(search_backend)


def _build_query_agents(
    query_gen_model: Any,
    evaluator_model: Any,
    domain_expertise: Optional[str],
    evaluator_extra_prompt: Optional[str] = None,
):
    """Compatibility wrapper kept on the public module for tests and monkeypatching."""
    return _build_query_agents_impl(
        query_gen_model=query_gen_model,
        evaluator_model=evaluator_model,
        domain_expertise=domain_expertise,
        evaluator_extra_prompt=evaluator_extra_prompt,
    )


async def _search_and_scrape_iteration(
    *,
    query: str,
    include_domains: Optional[list[str]],
    exclude_domains: Optional[list[str]] = None,
    depth: dict[str, int],
    iteration: int,
    missing_info: str,
    query_gen_agent: Any,
    backend: Any,
    tracker: ResearchTracker,
    scrape_tool: Any,
    selector_model: Any = None,
) -> SearchIterationResult:
    """Compatibility wrapper kept on the public module for tests and monkeypatching."""
    return await _search_and_scrape_iteration_impl(
        query=query,
        include_domains=include_domains,
        exclude_domains=exclude_domains,
        depth=depth,
        iteration=iteration,
        missing_info=missing_info,
        query_gen_agent=query_gen_agent,
        backend=backend,
        tracker=tracker,
        scrape_tool=scrape_tool,
        selector_model=selector_model,
    )


async def _evaluate_search_coverage(
    *,
    query: str,
    include_domains: Optional[list[str]],
    depth: dict[str, int],
    evaluator_agent: Any,
    tracker: ResearchTracker,
    exclude_domains: Optional[frozenset[str]],
    state: SearchLoopState,
) -> bool:
    """Compatibility wrapper kept on the public module for tests and monkeypatching."""
    return await _evaluate_search_coverage_impl(
        query=query,
        include_domains=include_domains,
        depth=depth,
        evaluator_agent=evaluator_agent,
        tracker=tracker,
        exclude_domains=exclude_domains,
        state=state,
    )


async def _run_search_mode(
    *,
    query: str,
    include_domains: Optional[list[str]],
    search_backend: str | list[str],
    domain_expertise: Optional[str],
    depth: dict[str, int],
    query_gen_model: Any,
    evaluator_model: Any,
    followup_model: Any,
    followup_backend: str = DEFAULT_FOLLOWUP_BACKEND,
    search_selector_model: Any = None,
    tracker: ResearchTracker,
    scrape_tool: Any,
    exclude_domains: Optional[frozenset[str]],
    evaluator_extra_prompt: Optional[str] = None,
) -> None:
    """Run the iterative search loop using agent-module symbols for compatibility.

    This wrapper preserves the current monkeypatch surface used by the test suite
    while delegating the actual implementation details to the private flow module.
    """
    await _run_search_mode_impl(
        query=query,
        include_domains=include_domains,
        search_backend=search_backend,
        domain_expertise=domain_expertise,
        depth=depth,
        query_gen_model=query_gen_model,
        evaluator_model=evaluator_model,
        followup_model=followup_model,
        followup_backend=followup_backend,
        search_selector_model=search_selector_model,
        tracker=tracker,
        scrape_tool=scrape_tool,
        exclude_domains=exclude_domains,
        evaluator_extra_prompt=evaluator_extra_prompt,
        build_search_backend=_build_search_backend,
        build_query_agents=_build_query_agents,
        search_and_scrape_iteration=_search_and_scrape_iteration,
        evaluate_search_coverage=_evaluate_search_coverage,
    )


async def run_web_research(
    query: str,
    models: Optional[Dict[str, str]] = None,
    include_domains: Optional[List[str]] = None,
    direct_url: Optional[str] = None,
    search_backend: str | list[str] = "serper",
    domain_expertise: Optional[str] = None,
    research_depth: str | dict = "standard",
    exclude_domains: Optional[List[str]] = None,
    max_pdf_pages: int = 50,
    max_content_chars: int = 30_000,
    short_pdf_max_chars: int | None = None,
    verify_pdf_claims: bool | None = None,
    cache: bool = False,
    coverage_criteria: Optional[str] = None,
    extractor_guidance: Optional[str] = None,
    cache_storage: Any | None = None,
    refresh_pdf_cache: bool = False,
    refresh_url_cache: bool = False,
    synthesize: bool = True,
) -> WebResearchResult:
    """Run deterministic web research pipeline.

    Classification steps use GPT by default; ``DISABLE_JEV=false`` routes
    all of them to Jev and requires ``TYPESAFE_API_KEY``.

    ``extractor_guidance`` augments only the per-source content extractor.
    The base extraction contract takes precedence over conflicting guidance.

    ``short_pdf_max_chars`` controls short vs long PDF extraction routing
    (default from ``ROUTING_HEURISTICS.short_pdf_max_chars``).
    ``verify_pdf_claims`` enables an optional extra LLM claim-support check
    for PDF extracts (default False).

    Search localization is inferred automatically by the query planner for
    country-specific questions.

    ``search_backend`` is one backend name, ``"auto"`` or a list of names.
    ``"auto"`` uses every backend whose API key is set, in the order Serper,
    Exa, Keenable, then keyless Parallel. With more than one backend, a
    failed search moves the run to the next backend, where it stays for the
    rest of the run. Each ``SearchQuery.backend`` in the result records which
    backend served that query.

    ``cache`` is accepted for existing callers and does not disable caching.
    URL fetches and PDF parses are cached with Prefect. ``cache_storage`` is an
    optional writable block (for example a GCS bucket) used for both caches.
    When it is omitted, results are stored under ``~/.cache/web-scout`` and
    survive a new process. ``refresh_pdf_cache`` and ``refresh_url_cache``
    recompute those caches.

    ``synthesize`` defaults to True. When False, skip the synthesiser model
    call and return ``synthesis=""``. Search, scraping, extraction, coverage
    evaluation, and direct-URL mode still run.
    """
    # Ensure ``web_scout.*`` INFO lines are visible even when the host app
    # never called ``configure_logging()``. Per-URL ``[fetch]`` / ``[extract]``
    # traces stay at DEBUG.
    from web_scout import configure_logging

    configure_logging()

    from web_scout.config import ROUTING_HEURISTICS

    from ._classification import backend as classification_backend
    from ._classification import require_credentials
    from .utils import get_model

    if models is None:
        models = DEFAULT_WEB_RESEARCH_MODELS

    followup_backend = classification_backend()
    if followup_backend == "jev":
        require_credentials()

    if short_pdf_max_chars is None:
        short_pdf_max_chars = ROUTING_HEURISTICS.short_pdf_max_chars
    if verify_pdf_claims is None:
        verify_pdf_claims = ROUTING_HEURISTICS.verify_pdf_claims

    if isinstance(research_depth, str):
        if research_depth not in _DEPTH_PRESETS:
            raise ValueError(f"Unknown research_depth={research_depth!r}. Use 'standard' or 'deep' or a custom dict.")
        depth_config = dict(_DEPTH_PRESETS[research_depth])
    elif isinstance(research_depth, dict):
        depth_config = dict(research_depth)
    else:
        raise ValueError("research_depth must be a string or a dictionary.")

    evaluator_extra_prompt = depth_config.pop("evaluator_extra_prompt", None)

    if coverage_criteria:
        if evaluator_extra_prompt:
            evaluator_extra_prompt += f"\n{coverage_criteria}"
        else:
            evaluator_extra_prompt = coverage_criteria

    depth = depth_config

    if include_domains:
        include_domains = [_normalize_domain(domain) for domain in include_domains]

    _excluded = _build_exclude_domain_set(
        exclude_domains=exclude_domains,
        include_domains=include_domains,
        direct_url=direct_url,
    )

    tracker = ResearchTracker()

    fallback_model = models.get(
        "web_researcher",
        DEFAULT_WEB_RESEARCH_MODELS["web_researcher"],
    )
    query_gen_model = get_model(models.get("query_generator", fallback_model))
    evaluator_model = get_model(models.get("coverage_evaluator", fallback_model))
    synth_model = get_model(models.get("synthesiser", fallback_model))
    search_selector_model = None
    followup_model = None
    if followup_backend == "gpt":
        search_selector_model = get_model(models.get("search_result_selector", fallback_model))
        followup_model = get_model(
            models.get(
                "followup_selector",
                DEFAULT_WEB_RESEARCH_MODELS["followup_selector"],
            )
        )
    extractor_model = get_model(
        models.get(
            "content_extractor",
            DEFAULT_WEB_RESEARCH_MODELS["content_extractor"],
        )
    )
    vision_model = models.get(
        "vision_fallback",
        DEFAULT_WEB_RESEARCH_MODELS["vision_fallback"],
    )

    scrape_tool = create_scrape_and_extract_tool(
        extractor_model=extractor_model,
        tracker=tracker,
        query=query,
        vision_model=vision_model,
        exclude_domains=_excluded,
        max_pdf_pages=max_pdf_pages,
        max_content_chars=max_content_chars,
        short_pdf_max_chars=short_pdf_max_chars,
        verify_pdf_claims=verify_pdf_claims,
        use_session_cache=cache,
        domain_expertise=domain_expertise,
        extractor_guidance=extractor_guidance,
    )

    logger.info(
        "[pipeline] start  query=%r  backend=%s mode=%s depth=%s followup=%s",
        query[:80],
        search_backend,
        "direct" if direct_url else "domain" if include_domains else "open",
        research_depth,
        followup_backend,
    )

    from web_scout._async import finish_cleanup
    from web_scout.result_cache import use_result_cache
    from web_scout.scraping._resources import acquire_interactive_browser, release_interactive_browser
    from web_scout.scraping._stealth_session import (
        acquire_stealth_sessions,
        release_stealth_sessions,
    )

    async def release_browsers() -> None:
        try:
            await release_stealth_sessions()
        finally:
            await release_interactive_browser()

    acquire_stealth_sessions()
    acquire_interactive_browser()
    try:
        with use_result_cache(
            cache_storage,
            refresh_pdf_cache=refresh_pdf_cache,
            refresh_url_cache=refresh_url_cache,
        ):
            if direct_url:
                await _run_direct_url_mode(
                    query=query,
                    direct_url=direct_url,
                    tracker=tracker,
                    scrape_tool=scrape_tool,
                    depth=depth,
                    followup_model=followup_model,
                    followup_backend=followup_backend,
                )
            else:
                await _run_search_mode(
                    query=query,
                    include_domains=include_domains,
                    search_backend=search_backend,
                    domain_expertise=domain_expertise,
                    depth=depth,
                    query_gen_model=query_gen_model,
                    evaluator_model=evaluator_model,
                    followup_model=followup_model,
                    followup_backend=followup_backend,
                    search_selector_model=search_selector_model,
                    tracker=tracker,
                    scrape_tool=scrape_tool,
                    exclude_domains=_excluded,
                    evaluator_extra_prompt=evaluator_extra_prompt,
                )
    finally:
        await finish_cleanup(asyncio.create_task(release_browsers()))

    if not synthesize:
        return _assemble_research_result(tracker, synthesis="")

    return await _synthesise_result(
        query=query,
        tracker=tracker,
        synth_model=synth_model,
        domain_expertise=domain_expertise,
    )


__all__ = [
    "COVERAGE_EVALUATOR_INSTRUCTIONS",
    "DEFAULT_FOLLOWUP_BACKEND",
    "DEFAULT_WEB_RESEARCH_MODELS",
    "FOLLOWUP_BACKENDS",
    "CoverageEvaluation",
    "FollowupSelection",
    "QUERY_GENERATOR_INSTRUCTIONS",
    "SEARCH_RESULT_SELECTOR_INSTRUCTIONS",
    "Runner",
    "SYNTHESISER_INSTRUCTIONS",
    "SearchIterationResult",
    "SearchLoopState",
    "SearchQueryGeneration",
    "_build_citation_slots",
    "_build_exclude_domain_set",
    "_build_coverage_prompt",
    "_build_query_agents",
    "_build_search_backend",
    "_build_synth_prompt",
    "_diversify_search_urls",
    "_evaluate_search_coverage",
    "_extract_links_from_markdown",
    "_extract_query_keywords",
    "_find_next_page_url",
    "_is_promising_followup_url",
    "_is_same_domain",
    "_looks_like_document_url",
    "_looks_like_paginated_index_page",
    "_normalize_domain",
    "_query_prefers_data_pages",
    "_query_prefers_report_pages",
    "_rank_followup_candidates",
    "_rerank_followup_urls",
    "_resolve_slot_citations",
    "_run_search_mode",
    "_score_followup_candidate",
    "_search_and_scrape_iteration",
    "_select_search_urls",
    "_select_search_urls_with_model",
    "run_web_research",
]


if __name__ == "__main__":
    import logging
    from pathlib import Path

    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parent.parent.parent / ".env")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    QUERY = "What are the main threats to coral reefs in Australia?"
    MODELS = DEFAULT_WEB_RESEARCH_MODELS

    async def _main():
        result = await run_web_research(
            query=QUERY,
            models=MODELS,
            search_backend="serper",
        )

        print("\n" + "=" * 60)
        print("SYNTHESIS")
        print("=" * 60)
        print(result.synthesis)

        print("\n" + "=" * 60)
        print(f"SOURCES ({len(result.scraped)} scraped)")
        print("=" * 60)
        for source in result.scraped:
            print(f"  - {source.title or source.url}")
            print(f"    {source.url}")

        if result.scrape_failed:
            print(f"\nFailed to scrape {len(result.scrape_failed)} URL(s).")

        print("\n" + "=" * 60)
        print(f"QUERIES ({len(result.queries)} executed)")
        print("=" * 60)
        for query_entry in result.queries:
            print(f"  - {query_entry.query}")

    import asyncio

    asyncio.run(_main())
