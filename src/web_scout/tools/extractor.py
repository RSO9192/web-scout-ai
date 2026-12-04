"""Content extractor sub-agent — builds and runs a per-URL extraction agent.

``build_extractor_agent`` creates a short-lived ``Agent`` whose only job is
to read pre-fetched page content and return a typed ``ExtractorOutput``.
The agent optionally has access to:

- ``scrape_linked_document``   — fetch one primary document linked from the page
- ``list_interactive_elements`` / ``click_element`` — drive a Playwright browser
  for SPA/thin pages and dashboards
- ``open_data_source`` — look up records in the page's captured data sources
"""

import asyncio
import dataclasses
import json
import logging
from collections.abc import Sequence
from typing import Any, Dict, Optional

import litellm
from agents import Agent, FunctionTool, ModelSettings, Runner, Tool, function_tool
from agents.tool import ToolContext
from pydantic import BaseModel

from web_scout._async import cancel_and_wait, finish_cleanup
from web_scout.config import EXTRACTOR_HEURISTICS
from web_scout.scraping._data_sources import DataSource

from .data_lookup import lookup_records, records_from_source
from .page_analysis import (
    prefetched_allows_interaction,
    prefetched_allows_linked_document,
    render_cached_document_text,
)
from .session_cache import get_or_fetch_session_source_artifact
from .types import ExtractorOutput

logger = logging.getLogger(__name__)

_TRANSIENT_LLM_ERRORS = (
    litellm.ServiceUnavailableError,
    litellm.RateLimitError,
    litellm.APIConnectionError,
    litellm.BadGatewayError,
)
_RETRY_DELAYS = (1.0, 2.0, 4.0)

_GET_ELEMENTS_JS = """
(() => {
    const all = [];
    const seen = new Set();
    document.querySelectorAll('button, [role="tab"], [role="button"], select').forEach(el => {
        if (el.offsetParent === null || el.disabled) return;
        const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
        if (!text) return;
        const key = text.slice(0, 60);
        if (seen.has(key)) return;
        seen.add(key);
        all.push({tag: el.getAttribute('role') || el.tagName.toLowerCase(), text: key});
    });
    document.querySelectorAll('a').forEach(el => {
        if (el.offsetParent === null) return;
        const text = (el.innerText || '').trim();
        if (!/load more|show more|show all|expand|next|view all/i.test(text)) return;
        const key = text.slice(0, 60);
        if (seen.has(key)) return;
        seen.add(key);
        all.push({tag: 'a', text: key});
    });
    return all;
})()
"""

_CLICK_ELEMENT_JS = """
(index) => {
    const all = [];
    const seen = new Set();
    document.querySelectorAll('button, [role="tab"], [role="button"], select').forEach(el => {
        if (el.offsetParent === null || el.disabled) return;
        const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
        if (!text) return;
        const key = text.slice(0, 60);
        if (seen.has(key)) return;
        seen.add(key);
        all.push(el);
    });
    document.querySelectorAll('a').forEach(el => {
        if (el.offsetParent === null) return;
        const text = (el.innerText || '').trim();
        if (!/load more|show more|show all|expand|next|view all/i.test(text)) return;
        const key = text.slice(0, 60);
        if (seen.has(key)) return;
        seen.add(key);
        all.push(el);
    });
    const target = all[index - 1];
    if (!target) return false;
    target.click();
    return true;
}
"""

_BASE_EXTRACTOR_INSTRUCTIONS = """\
You are a query-focused content extractor for web research.

Inputs:
- A research query.
- A URL.
- Page content that has already been fetched for you.

Core rules:
- Use only the supplied content and any tool results you obtain in this run.
- Do NOT re-fetch the same URL.
- Extract facts, figures, dates, exact names, rules, findings, statistics, quotes, and context that directly answer the research query.
- Do NOT describe the page structure. Extract the actual data.
- Exclude navigation, ads, boilerplate, tables of contents, and completely off-topic sections.
- Do not over-summarize. Prefer a detailed, evidence-rich extraction when the source contains useful material.
- Always write `title` and `relevant_content` in English, regardless of the source language.

List-page rule:
If the page is a list, database view, catalogue, index, or search-results page:
- Set `page_type` to "list".
- Your primary job is to identify and rank item/detail/document links, not to extract prose from the list page.
- Return up to 15 absolute URLs in `relevant_links`, ordered by likely relevance to the research query.
- Keep `relevant_content` brief unless the list page itself contains direct evidence.
- If the list page itself contains NO direct evidence answering the query, apply the
  no-evidence rule below to `relevant_content` while still returning the ranked
  `relevant_links`. Do not describe what the page links to or where the answer
  might be found — that description is not evidence.

Content-page rule:
If the page is an article, report, document, detail page, or other direct evidence source:
- Set `page_type` to "content".
- Return a highly informative `relevant_content` of up to 5,000 characters.
- If the content is very long, scan for the most relevant sections and extract them comprehensively.
- Include `relevant_links` only for deeper sources that are clearly likely to contain additional query-relevant evidence.

No-evidence rule:
If the page contains no facts that answer the research query, set `has_evidence`
to false and set `relevant_content` exactly to:
"[No relevant content found for this query]"
This applies to both page types. Set `has_evidence` to false even when you
return `relevant_links`: promising links do not make the page itself evidence.
Statements like "the page does not display X" or "X can be retrieved from
the linked datasets" count as no evidence.

Research requirements rule:
When the research query is followed by a numbered list of research requirements,
the page is evidence when it contains facts satisfying at least one requirement.
Extract the facts for every requirement it satisfies, and leave unsatisfied
requirements out. Set `has_evidence` to true in that case. A requirement is
satisfied only by a fact the page itself states, such as a figure, a name or a
date. Naming the source, platform, monitoring system or units, or describing what
data the page or its tools offer, does not satisfy a requirement on its own,
unless the requirement explicitly asks for that name.
Do not write what the page lacks (for example "the page does not give municipal
figures"): such statements are not evidence and do not belong in `relevant_content`.
"""

_INTERACTION_INSTRUCTIONS = """\

Interaction tools:
Interaction tools are available because the pre-fetched page looked thin, interactive, or off-target.
Use interaction only as a fallback.

Call `list_interactive_elements()` when:
- The supplied content is thin or mostly navigation/form noise.
- The content contains "[SPA: URL fragment detected" and may show the wrong client-side tab or view.
- The content contains "[Form/survey content detected" and data is likely hidden behind tabs, dropdowns, or navigation controls.

After listing elements:
- Click only tabs, buttons, dropdowns, or load-more controls likely to reveal data relevant to the research query.
- Call `click_element(n)` for the most promising element, then use the updated content.
- You may call `click_element` up to 5 times total.
- Stop clicking once useful content is available or no promising controls remain.
- If content remains thin after all promising clicks, proceed with what you have.
"""

_DASHBOARD_INSTRUCTIONS = """\

Dashboard:
This page is a dashboard: its figures may appear only after choosing a filter, tab, period or region.
The interaction tools are available even though the supplied content may look rich. When the page text
and any data sources do not answer the query, use them to select the view that shows the queried figures.
"""

_DATA_SOURCE_INSTRUCTIONS = """\

Data sources:
The page content ends with a "## Data sources" catalog of the data files behind this page (IDs D1, D2, ...),
listing each file's kind, size, record count, URL and field names. These files often hold the exact figures
that the page's charts, maps or tables display.

Call `open_data_source(source_id, lookup, rank_by, descending, where)` to read records from one file:
- `lookup`: words that must all appear in a record (a place name, an ID, a year); "" matches every record.
- `where`: exact field filters, e.g. [{"field": "year", "value": "2025", "any_of": null}]; null for none.
  To match several values of one field, set `any_of` instead of `value`, e.g.
  [{"field": "gid", "value": null, "any_of": ["19137", "19101", "19116"]}].
- `rank_by`: a numeric field to order records by, largest first unless `descending` is false, for questions
  such as "which municipality had the largest area"; null keeps source order.
The first line of the result reports `total_matches`; at most 30 records follow, values exactly as stored.
- Look up several IDs or labels in one call with `any_of` (up to 30 records come back per call), not one
  call per ID.
- Do not repeat a call with the same arguments; its result will not change.

Quote rules for data:
- Report figures exactly as stored in the data file. Never sum, average or otherwise compute new numbers.
- Ranking a data file's records by a stored field (with `rank_by`) is allowed; report the stored values.
- When a data file holds the most recent final period and a newer estimated period, look up and quote both,
  each labelled with its period and its status as the source states it.
- Looking up the label behind an ID in another data source (for example a municipality ID to its name)
  is allowed.
- Put every fact taken from a data file in `data_quotes`, one entry per fact, with the `source_id` it came
  from and a `quote` giving the figures as stored with the labels, period and units needed to read them.
- Keep data-file facts out of `relevant_content`: it covers only what the page text itself shows. If the
  page text has no evidence, apply the no-evidence rule even when `data_quotes` is not empty.
"""

_LINKED_DOCUMENT_INSTRUCTIONS = """\

Primary document tool:
`scrape_linked_document` is available because the page may be a metadata/catalogue record.

Call `scrape_linked_document(document_url)` only when the page is a metadata or catalogue record whose main evidence is in one primary source document.

Good cases:
- A legal database record linking to the law or regulation PDF.
- A library/repository record linking to the full report or paper.
- A publication catalogue entry linking to the main report document.

Rules:
- Use the single most important primary document link.
- Call it at most once.
- Do NOT call it for navigation links, related documents, references, or supplementary annexes.
- Do NOT call it for a regular article/blog page where the page itself is the evidence.
- Do NOT call it for list/search-results pages; set `page_type` to "list" and return ranked item links instead.
"""


def _build_extractor_instructions(
    *,
    include_linked_document: bool,
    include_interaction: bool,
    domain_expertise: Optional[str] = None,
    extractor_guidance: Optional[str] = None,
    include_data_sources: bool = False,
    is_dashboard: bool = False,
) -> str:
    """Build runtime instructions that mention only tools exposed to the agent."""
    instructions = _BASE_EXTRACTOR_INSTRUCTIONS
    if is_dashboard:
        instructions += _DASHBOARD_INSTRUCTIONS
    if include_interaction:
        instructions += _INTERACTION_INSTRUCTIONS
    if include_data_sources:
        instructions += _DATA_SOURCE_INSTRUCTIONS
    if include_linked_document:
        instructions += _LINKED_DOCUMENT_INSTRUCTIONS
    if domain_expertise:
        instructions += f"\n\nDomain Expertise: {domain_expertise}\n"
    if extractor_guidance:
        instructions += f"""

## Application-specific extractor guidance

The following guidance may refine which content is relevant and how extracted
evidence is organized. It MUST NOT override the base extractor contract above,
including source-grounding requirements, tool-use constraints, output fields,
page-type rules, or the exact no-evidence sentinel.

{extractor_guidance}
"""
    return instructions


_EXTRACTOR_INSTRUCTIONS = _build_extractor_instructions(
    include_linked_document=True,
    include_interaction=True,
)


def format_research_query(query: str, requirements: Sequence[str]) -> str:
    """Return the research query with its atomic requirements appended as a numbered list.

    The query is returned unchanged when there are no requirements or the only
    requirement is the query itself, so extractor inputs stay as before.
    """
    if not requirements or list(requirements) == [query]:
        return query
    numbered = "\n".join(f"{index}. {requirement}" for index, requirement in enumerate(requirements, 1))
    return f"{query}\nResearch requirements:\n{numbered}"


@dataclasses.dataclass
class _ExtractorAgent(Agent[Any]):
    tool_calls: set[asyncio.Task[Any]] = dataclasses.field(default_factory=set, init=False)
    accepting_tools: bool = dataclasses.field(default=True, init=False)

    def track_tool(self, tool: FunctionTool) -> None:
        original = tool.on_invoke_tool

        async def invoke(context: ToolContext[Any], arguments: str) -> Any:
            if not self.accepting_tools:
                raise asyncio.CancelledError
            current = asyncio.current_task()
            assert current is not None
            self.tool_calls.add(current)
            try:
                return await original(context, arguments)
            finally:
                self.tool_calls.discard(current)

        tool.on_invoke_tool = invoke

    async def drain_tools(self) -> None:
        self.accepting_tools = False
        await cancel_and_wait(self.tool_calls)


async def run_with_retry(agent: Agent, input_text: str, max_turns: int = 30) -> Any:
    """Run Runner.run() with exponential backoff on transient LLM errors."""
    last_exc: Exception = RuntimeError("unreachable")
    for delay in (*_RETRY_DELAYS, None):
        try:
            from web_scout.scraping._resources import model_admission

            async with model_admission():
                if isinstance(agent, _ExtractorAgent):
                    agent.accepting_tools = True
                try:
                    return await Runner.run(agent, input_text, max_turns=max_turns)
                finally:
                    if isinstance(agent, _ExtractorAgent):
                        await agent.drain_tools()
        except _TRANSIENT_LLM_ERRORS as e:
            last_exc = e
            if delay is None:
                raise
            await asyncio.sleep(delay)
    raise last_exc  # unreachable, satisfies type checkers


class FieldFilter(BaseModel):
    """One exact-match filter of ``open_data_source``: records whose ``field`` equals ``value`` or any of ``any_of``.

    Exactly one of ``value`` and ``any_of`` must be given; the tool checks this and reports a violation.
    """

    field: str
    value: Optional[str] = None
    any_of: Optional[list[str]] = None


def _where_conditions(where: Sequence[FieldFilter]) -> tuple[dict[str, str | list[str]], str | None]:
    """Merge ``open_data_source`` filters into ``lookup_records``' ``where``, or return an error message.

    Repeating an identical filter is allowed; two different values, a ``value`` and an ``any_of``, or two
    different ``any_of`` lists for one field are rejected, as is a filter with neither or both set or an
    empty ``any_of``.
    """
    conditions: dict[str, str | list[str]] = {}
    for condition in where:
        field = condition.field
        value = condition.value
        any_of = condition.any_of
        if value is not None and any_of is None:
            wanted: str | list[str] = value
        elif any_of is not None and value is None:
            if not any_of:
                return {}, f"any_of for field {field!r} must list at least one value"
            wanted = list(any_of)
        else:
            return {}, f"give exactly one of value or any_of for field {field!r}"
        previous = conditions.setdefault(field, wanted)
        if previous == wanted:
            continue
        if isinstance(previous, list) and isinstance(wanted, list):
            return {}, f"give one any_of list for field {field!r}, not several"
        if isinstance(previous, list) or isinstance(wanted, list):
            return {}, f"field {field!r} has both value and any_of; put every accepted value in one any_of"
        return {}, f"conflicting values for field {field!r} in where"
    return conditions, None


def _render_lookup(result: Any) -> str:
    """A ``LookupResult`` as JSON lines: a summary line, then one line per record."""
    summary = {
        "source_id": result.source_id,
        "url": result.url,
        "total_matches": result.total_matches,
        "returned": len(result.records),
        "ranked_by": result.ranked_by,
        "descending": result.descending,
        "where": result.where,
    }
    return "\n".join(json.dumps(line, ensure_ascii=False, default=str) for line in (summary, *result.records))


def build_extractor_agent(
    model: Any,
    query: str,
    url: str,
    wait_for: Optional[str],
    vision_model: Optional[str] = None,
    exclude_domains: Optional[frozenset] = None,
    max_pdf_pages: int = 50,
    max_content_chars: int = 30_000,
    doc_cache: Optional[dict] = None,
    doc_in_flight: Optional[Dict[str, asyncio.Future[str]]] = None,
    use_session_cache: bool = False,
    max_interactive_clicks: int = EXTRACTOR_HEURISTICS.max_interactive_clicks,
    domain_expertise: Optional[str] = None,
    extractor_guidance: Optional[str] = None,
    pre_fetched_content: str = "",
    short_pdf_max_chars: int = 24_000,
    verify_pdf_claims: bool = False,
    data_sources: Sequence[DataSource] = (),
    is_dashboard: bool = False,
) -> tuple:
    """Build a content extractor sub-agent with a URL-locked scraping tool.

    A second tool ``scrape_linked_document`` lets the extractor fetch one
    primary source document (PDF, DOCX …) linked from the page, which is
    essential for metadata/catalogue pages (e.g. FAOLEX law records) where
    the page itself only contains a summary and the full text is in a document.

    When ``data_sources`` is non-empty the agent also gets ``open_data_source``
    to look up records in them. ``is_dashboard`` exposes the click tools
    regardless of the pre-fetched page shape.
    """
    from web_scout.scraping._parser import materialize_parse_result
    from web_scout.scraping.page_classifier import (
        classify_prefetched_page_shape,
        looks_like_document_resource,
    )
    from web_scout.scraping.utils import (
        is_blocked_domain,
        looks_like_document_link,
        resolve_document_download_url,
    )

    from .pdf_extractor import extract_pdf_for_query, format_reference

    legacy_direct_agent = not pre_fetched_content
    page_shape = classify_prefetched_page_shape(pre_fetched_content) if pre_fetched_content else None
    allow_interaction = (
        legacy_direct_agent or is_dashboard or prefetched_allows_interaction(pre_fetched_content, page_shape)
    )
    allow_linked_document = legacy_direct_agent or prefetched_allows_linked_document(pre_fetched_content, page_shape)
    linked_document_called = False

    async def _render_linked_artifact(artifact, document_url: str, title: str) -> str:
        if artifact.kind == "text" and artifact.layout is not None:
            pdf_title, content, used_pages = await extract_pdf_for_query(
                artifact=artifact,
                query=query,
                model=model,
                short_pdf_max_chars=short_pdf_max_chars,
                verify_pdf_claims=verify_pdf_claims,
                extractor_guidance=extractor_guidance,
            )
            reference = format_reference(pdf_title, used_pages)
            rendered = render_cached_document_text(document_url, pdf_title or title, content)
            if reference:
                return f"{rendered}\n\nReference: {reference}"
            return rendered
        from web_scout.scraping.types import ParseResult

        tmp_result = ParseResult(
            url=document_url,
            title=title,
            text_content=artifact.text_content,
            links=[],
            artifact=artifact,
        )
        content, error = await materialize_parse_result(
            tmp_result,
            query=query,
            vision_model=vision_model,
            max_content_chars=max_content_chars,
        )
        if error:
            return f"[Document scrape failed: {error}]"
        if not content.strip():
            return "[Document returned empty content]"
        return render_cached_document_text(document_url, title, content)

    @function_tool
    async def scrape_linked_document(document_url: str) -> str:
        """Fetch and return the text content of a primary source document linked from the page.

        Use this when the page you scraped is a metadata or catalogue record
        (e.g. a FAOLEX law entry, a library repository page, a UN treaty record)
        that links to the actual primary document (a law text, full report, treaty PDF, etc.).

        Only call this for the single most important primary document — not for
        supplementary annexes, navigation links, or secondary references.
        Only accepts links that validate as real document resources, including
        extensionless download URLs that return document content-types.

        Args:
            document_url: Absolute URL of the primary source document to fetch.
        """
        nonlocal linked_document_called
        document_url = resolve_document_download_url(document_url)
        logger.debug("[extract-tool] sub-agent calling scrape_linked_document for %s", document_url)
        if not allow_linked_document:
            return (
                "[scrape_linked_document skipped: pre-fetched page content is already "
                "rich and does not look like a metadata/catalogue page. Return the "
                "structured extraction from the supplied content.]"
            )
        if linked_document_called and not legacy_direct_agent:
            return (
                "[scrape_linked_document skipped: a linked document was already "
                "attempted for this page. Return the structured extraction now.]"
            )
        linked_document_called = True

        if not looks_like_document_resource(document_url) and not looks_like_document_link(document_url):
            return f"[scrape_linked_document rejected: URL does not look like a primary document: {document_url}]"

        cached_artifact, cache_error = await get_or_fetch_session_source_artifact(
            url=document_url,
            wait_for=None,
            vision_model=vision_model,
            exclude_domains=exclude_domains,
            max_pdf_pages=max_pdf_pages,
        )
        if cache_error or cached_artifact is None:
            return f"[Document scrape failed: {cache_error}]"
        from web_scout.scraping.types import SourceArtifact

        artifact = SourceArtifact(
            kind=cached_artifact.artifact_kind,
            title=cached_artifact.title,
            text_content=cached_artifact.text_content,
            binary_bytes=cached_artifact.binary_bytes,
            mime_type=cached_artifact.mime_type,
            layout=cached_artifact.layout,
        )
        return await _render_linked_artifact(artifact, document_url, cached_artifact.title)

    # --- interactive browser session ---
    _context_manager: list = [None]
    _page_holder: list = [None]
    _click_count: list = [0]
    interactive_lock = asyncio.Lock()

    def _current_page_url() -> str:
        page_url = getattr(_page_holder[0], "url", None)
        if isinstance(page_url, str) and page_url.strip():
            return page_url
        return url

    async def _close_interactive_session() -> None:
        for holder, method in ((_page_holder, "close"),):
            if holder[0] is not None:
                try:
                    await getattr(holder[0], method)()
                except Exception:
                    pass
                holder[0] = None
        if _context_manager[0] is not None:
            await _context_manager[0].__aexit__(None, None, None)
            _context_manager[0] = None

    async def _open_interactive_page() -> Any:
        if _page_holder[0] is not None:
            return _page_holder[0]
        try:
            from web_scout.scraping._resources import interactive_context

            manager = interactive_context()
            context = await manager.__aenter__()
            _context_manager[0] = manager
            page = await context.new_page()
            await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=EXTRACTOR_HEURISTICS.interactive_page_goto_timeout_ms,
            )
            from web_scout.scraping._readiness import wait_for_content

            await wait_for_content(page, timeout_ms=EXTRACTOR_HEURISTICS.interactive_page_goto_timeout_ms)
            _page_holder[0] = page
            return page
        except BaseException:
            await finish_cleanup(asyncio.create_task(_close_interactive_session()))
            raise

    async def _ensure_interactive_page() -> Any:
        async with interactive_lock:
            return await _open_interactive_page()

    @function_tool
    async def list_interactive_elements() -> str:
        """List all visible, clickable elements on the page as a numbered list.

        Opens a Playwright browser for the pre-set URL and returns all visible
        buttons, tabs, dropdowns, and load-more links with numeric indices.
        Call click_element(n) to interact with a specific element.

        Only call this when the pre-fetched content is thin (under 500 chars).
        Do NOT call this if the content is already rich.
        """
        logger.debug("[extract-tool] sub-agent calling list_interactive_elements for %s", url)
        if not allow_interaction:
            return (
                "[list_interactive_elements skipped: pre-fetched page content is "
                "already rich. Return the structured extraction from the supplied content.]"
            )
        if _click_count[0] >= max_interactive_clicks:
            return (
                f"INTERACTION LIMIT REACHED: {max_interactive_clicks} clicks used. "
                "Synthesize from content gathered so far."
            )
        try:
            page = await _ensure_interactive_page()
            elements = await page.evaluate(_GET_ELEMENTS_JS)
            if not elements:
                return "No interactive elements found on this page."
            lines = ["Interactive elements on page:"]
            for i, el in enumerate(elements, 1):
                lines.append(f'[{i}] {el["tag"]}: "{el["text"]}"')
            return "\n".join(lines)
        except Exception as e:
            return f"[list_interactive_elements failed: {e}]"

    @function_tool
    async def click_element(index: int) -> str:
        """Click an interactive element by its index from list_interactive_elements.

        Re-queries the page for the element (handles DOM changes), clicks it,
        waits for the page to settle, and returns the updated page content.
        Maximum 5 clicks per page.

        Args:
            index: 1-based index of the element to click, as returned by
                list_interactive_elements.
        """
        logger.debug("[extract-tool] sub-agent calling click_element(%d) for %s", index, url)
        if _page_holder[0] is None:
            return "[click_element error: no browser session open. Call list_interactive_elements() first.]"
        if _click_count[0] >= max_interactive_clicks:
            return (
                f"INTERACTION LIMIT REACHED: {max_interactive_clicks} clicks used. "
                "Synthesize from content gathered so far."
            )
        try:
            page = _page_holder[0]
            pre_click_url = _current_page_url()
            pre_click_text = (await page.inner_text("body")).strip()

            clicked = await page.evaluate(_CLICK_ELEMENT_JS, index)
            if not clicked:
                return (
                    f"Element [{index}] no longer visible after previous interaction — "
                    "call list_interactive_elements() again to get the updated list."
                )

            _click_count[0] += 1

            from web_scout.scraping._readiness import wait_for_content

            await wait_for_content(page, timeout_ms=EXTRACTOR_HEURISTICS.interactive_wait_timeout_ms)

            post_click_url = _current_page_url()
            if is_blocked_domain(post_click_url, exclude_domains=exclude_domains):
                await page.go_back()
                return (
                    f"[click_element blocked: navigation to {post_click_url} "
                    "is on an excluded domain. Try a different element.]"
                )

            result = (await page.inner_text("body")).strip()

            normalized_before = " ".join(pre_click_text.split())
            normalized_after = " ".join(result.split())
            if post_click_url == pre_click_url and normalized_after == normalized_before:
                if len(result) < EXTRACTOR_HEURISTICS.thin_content_chars:
                    return (
                        f"[Clicking element {index} had no visible effect on the page content. "
                        "Try a different element.]"
                    )
                result += f"\n\n[Clicking element {index} had no visible effect on the page content.]"

            if len(result) < EXTRACTOR_HEURISTICS.thin_content_chars:
                result += (
                    f"\n\n[Content still thin after click ({len(result)} chars) — "
                    "consider clicking a different element.]"
                )

            return result
        except Exception as e:
            return f"[click_element failed: {e}]"

    # --- captured data sources ---
    sources_by_id = {source.source_id: source for source in data_sources}
    parsed_records: dict[str, list[dict]] = {}

    @function_tool
    async def open_data_source(
        source_id: str,
        lookup: str = "",
        rank_by: Optional[str] = None,
        descending: bool = True,
        where: Optional[list[FieldFilter]] = None,
    ) -> str:
        """Look up records in one of the page's data sources listed under "## Data sources".

        Returns JSON lines: a summary line with total_matches, then at most 30
        matching records with values exactly as stored.

        Args:
            source_id: ID of the data source from the catalog, e.g. "D2".
            lookup: Words that must all appear in a record (case and accents ignored); "" matches every record.
            rank_by: Numeric field to order records by; null keeps source order.
            descending: Largest values first when ranking; false for smallest first.
            where: Exact field filters, all of which a record must meet; null for none. Each filter
                sets either `value` (one value) or `any_of` (a list of values, matching any of them)
                and leaves the other null.
        """
        source = sources_by_id.get(source_id)
        if source is None:
            return f"[open_data_source error: unknown source_id {source_id!r}; available: {', '.join(sources_by_id)}]"
        conditions, error = _where_conditions(where or ())
        if error:
            return f"[open_data_source error: {error}]"
        logger.info("[extract] data_source_opened %s %s", source_id, source.url)
        if source.kind == "download_xlsx" and not source.body:
            # Spreadsheets are captured without a body; their markdown export is fetched on first use.
            cached, error = await get_or_fetch_session_source_artifact(
                url=source.url,
                wait_for=None,
                vision_model=vision_model,
                exclude_domains=exclude_domains,
                max_pdf_pages=max_pdf_pages,
            )
            if error or cached is None or not cached.text_content.strip():
                return f"[open_data_source failed: could not read {source.url}: {error or 'empty document'}]"
            source = dataclasses.replace(source, body=cached.text_content)
            sources_by_id[source_id] = source
        records = parsed_records.get(source_id)
        if records is None:
            records = await asyncio.to_thread(records_from_source, source)
            parsed_records[source_id] = records
        result = await asyncio.to_thread(
            lookup_records,
            source,
            lookup,
            rank_by=rank_by or None,
            descending=descending,
            where=conditions or None,
            records=records,
        )
        return _render_lookup(result)

    agent_tools: list[Tool] = []
    if allow_linked_document:
        agent_tools.append(scrape_linked_document)
    if allow_interaction:
        agent_tools.extend([list_interactive_elements, click_element])
    if data_sources:
        agent_tools.append(open_data_source)
    instructions = _build_extractor_instructions(
        include_linked_document=allow_linked_document,
        include_interaction=allow_interaction,
        domain_expertise=domain_expertise,
        extractor_guidance=extractor_guidance,
        include_data_sources=bool(data_sources),
        is_dashboard=is_dashboard,
    )
    logger.debug(
        "[extract] extractor_agent tools=%s chars=%d linked_doc=%s interaction=%s shape=%s doc_links=%s metadata_markers=%s url=%s",
        [getattr(tool, "name", str(tool)) for tool in agent_tools],
        len(pre_fetched_content),
        allow_linked_document,
        allow_interaction,
        page_shape.page_type if page_shape is not None else "legacy",
        page_shape.document_link_count if page_shape is not None else None,
        page_shape.metadata_marker_count if page_shape is not None else None,
        url,
    )

    agent = _ExtractorAgent(
        name="content_extractor",
        model=model,
        tools=agent_tools,
        output_type=ExtractorOutput,
        model_settings=ModelSettings(),
        instructions=instructions,
    )
    for tool in agent_tools:
        if isinstance(tool, FunctionTool):
            agent.track_tool(tool)

    async def cleanup() -> None:
        try:
            await agent.drain_tools()
        finally:
            await finish_cleanup(asyncio.create_task(_close_interactive_session()))

    return agent, cleanup
