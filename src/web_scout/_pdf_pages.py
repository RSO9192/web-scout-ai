"""Public reader for per-page PDF markdown backed by the session and PDF caches."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, Optional

from pdf_extractor_ai import split_pages

from ._pipeline_rules import _build_exclude_domain_set
from .config import ROUTING_HEURISTICS
from .models import ParsedPdfPages
from .result_cache import use_result_cache
from .scraping.types import PdfDocumentLayout
from .tools.session_cache import get_or_fetch_session_source_artifact


class PdfFetchError(RuntimeError):
    """Raised when fetching or parsing a PDF fails with a transient error."""


_PERMANENT_ERROR_PATTERNS = re.compile(
    r"(?:"
    r"skipped:\s*blocked domain"
    r"|Skipped:\s*"
    r"|soft 404"
    r"|\bHTTP\s+(?:400|401|404|405|410|451)\b"
    r"|Extraction returned empty content"
    r"|unsupported content"
    r")",
    re.IGNORECASE,
)


def _is_permanent_non_pdf_error(error: str) -> bool:
    return bool(_PERMANENT_ERROR_PATTERNS.search(error or ""))


def _build_section_by_page(layout: PdfDocumentLayout) -> dict[int, str]:
    """Map each 1-based physical page to the deepest section heading covering it."""
    section_by_page: dict[int, tuple[int, str]] = {}
    for section in layout.sections:
        if section.page_start is None or section.page_end is None:
            continue
        label = " > ".join(part.strip() for part in section.heading_path if part and part.strip())
        if not label:
            label = (section.title or "").strip()
        if not label:
            continue
        for page_num in range(section.page_start, section.page_end + 1):
            prev = section_by_page.get(page_num)
            # Deeper or later heading on the same page wins so sub-headings take precedence over document title.
            if prev is None or section.level >= prev[0]:
                section_by_page[page_num] = (section.level, label)
    return {page_num: label for page_num, (_level, label) in section_by_page.items()}


async def get_pdf_pages(
    url: str,
    *,
    max_pdf_pages: int = ROUTING_HEURISTICS.pdf_max_pages_default,
    vision_model: Optional[str] = None,
    exclude_domains: Optional[Iterable[str]] = None,
    direct_url: bool = False,
    wait_for: Optional[str] = None,
    cache_storage: Any = None,
    refresh_url_cache: bool = False,
    refresh_pdf_cache: bool = False,
) -> Optional[ParsedPdfPages]:
    """Return per-page clean markdown and section headings for a readable PDF URL.

    Reuses ``~/.cache/web-scout`` (PDF downloads and conversions) when
    already populated by ``run_web_research``, and fetches + converts via the
    shared single-worker ``PdfExtractor`` on cache miss.

    Returns ``None`` when the URL serves non-PDF content, a scanned image-only
    PDF without a readable text layer, a blocked domain, or a permanent 404/410.
    Raises ``PdfFetchError`` on transient network, timeout, rate-limit, or 5xx
    errors so callers can preserve retry state.
    """
    excluded = _build_exclude_domain_set(
        exclude_domains=list(exclude_domains) if exclude_domains is not None else None,
        include_domains=None,
        direct_url=url if direct_url else None,
    )

    with use_result_cache(
        cache_storage,
        refresh_pdf_cache=refresh_pdf_cache,
        refresh_url_cache=refresh_url_cache,
    ):
        cached, error = await get_or_fetch_session_source_artifact(
            url=url,
            wait_for=wait_for,
            vision_model=vision_model,
            exclude_domains=excluded,
            max_pdf_pages=max_pdf_pages,
        )

    if error or cached is None:
        msg = error or f"Failed to fetch {url}"
        if _is_permanent_non_pdf_error(msg):
            return None
        raise PdfFetchError(msg)

    if cached.artifact_kind != "text" or cached.layout is None:
        return None

    pages = split_pages(cached.text_content)
    if not pages:
        return None

    title = cached.title or cached.layout.document_title or ""
    return ParsedPdfPages(
        url=url,
        title=title,
        pages=pages,
        section_by_page=_build_section_by_page(cached.layout),
    )
