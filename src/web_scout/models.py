"""Pydantic output models for the web researcher agent (new)."""

from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class SearchQuery(BaseModel):
    """A search query that was executed."""

    query: str
    num_results_returned: int
    domains_restricted: List[str] = Field(default_factory=list)
    country_code: Optional[str] = Field(default=None, description="Country localization used for this search")
    language_code: Optional[str] = Field(default=None, description="Language of this search query")
    backend: Optional[str] = Field(default=None, description="Search backend that served this query")


class UrlEntry(BaseModel):
    """A single URL with its content.

    The meaning of ``content`` depends on the group it belongs to:

    - **scraped**: comprehensive detailed excerpt extracted by the content extractor sub-agent
    - **snippet_only**: search snippet from the search backend
    """

    url: str
    title: str = ""
    content: str = ""
    reference: str = Field(
        default="",
        description=("Citation label without URL. For PDFs: 'Title, pp. 3–7'. For HTML/JSON: usually just the title."),
    )
    mime_type: str = Field(
        default="",
        description="Normalized MIME type when scraped, e.g. 'application/pdf' or 'text/html'.",
    )
    has_pdf_pages: bool = Field(
        default=False,
        description="True when the scraped source produced readable per-page PDF markdown.",
    )


class ParsedPdfPages(BaseModel):
    """Per-page markdown and section headings for a readable PDF source."""

    url: str
    title: str = ""
    pages: Dict[int, str] = Field(default_factory=dict)
    section_by_page: Dict[int, str] = Field(default_factory=dict)


class WebResearchResultRaw(BaseModel):
    """LLM output type for the main researcher agent.

    Extraction of per-URL content is handled by the ``scrape_and_extract``
    sub-agent tool — the main agent does not need to reproduce it.
    The main agent only produces research notes summarising its process.
    """

    synthesis: str = Field(
        default="",
        description=(
            "An English-language narrative synthesizing the findings to answer the research query. "
            "Highlight key facts, mention data gaps, and note any contradictions or issues "
            "with the search results."
        ),
    )


class WebResearchResult(BaseModel):
    """Final output: URLs grouped by action + query metadata.

    Assembled in post-processing from the ``ResearchTracker`` data
    (populated by tool calls) and the main agent's ``research_notes``.
    """

    scraped: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs scraped. content = comprehensive detailed excerpt from extractor sub-agent.",
    )
    scrape_failed: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs where scraping was attempted but failed. content = error.",
    )
    blocked_by_policy: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs skipped due to the package block policy. content = policy reason.",
    )
    source_http_error: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs that failed due to source-side HTTP/network errors. content = error.",
    )
    scraped_irrelevant: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs that were fetched but did not contain content relevant to the query. content = reason.",
    )
    bot_detected: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs blocked by bot-protection (Akamai, Cloudflare, etc.). content = error.",
    )
    snippet_only: List[UrlEntry] = Field(
        default_factory=list,
        description="URLs from search results, not scraped. content = search snippet.",
    )
    queries: List[SearchQuery] = Field(
        default_factory=list,
        description="All search queries executed during research.",
    )
    synthesis: str = Field(
        default="",
        description="Main agent's English-language synthesized answer and narrative about the research process.",
    )
