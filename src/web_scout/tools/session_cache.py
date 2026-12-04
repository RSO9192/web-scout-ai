"""Prefect-backed source artifacts and pre-conversion PDF downloads."""

import asyncio
from typing import Optional, cast
from weakref import WeakValueDictionary

from prefect import task

from web_scout.result_cache import call_cached_task, read_cached_result, refresh_url_cache_enabled
from web_scout.scraping._data_sources import DashboardKind
from web_scout.scraping.types import ParseResult
from web_scout.scraping.utils import explain_request_failure, is_blocked_domain

from .tracker import ResearchTracker
from .types import CachedSourceArtifact


def _dashboard_kind(value: object) -> DashboardKind:
    if isinstance(value, str) and value in ("", "dashboard", "bi"):
        return cast(DashboardKind, value)
    return ""


def cacheable_from_parse_result(url: str, parse_result: object) -> CachedSourceArtifact:
    """Convert a ``ParseResult`` into the cached representation."""
    artifact = getattr(parse_result, "artifact", None)
    title = getattr(parse_result, "title", "") or ""
    raw_html = getattr(parse_result, "raw_html", None) or ""
    dashboard_kind = _dashboard_kind(getattr(parse_result, "dashboard_kind", ""))
    data_sources = getattr(parse_result, "data_sources", ())
    if artifact is None:
        return CachedSourceArtifact(
            url=url,
            title=title,
            artifact_kind="text",
            raw_html=raw_html,
            dashboard_kind=dashboard_kind,
            data_sources=data_sources,
        )
    return CachedSourceArtifact(
        url=url,
        title=title,
        artifact_kind=artifact.kind,
        text_content=artifact.text_content,
        binary_bytes=artifact.binary_bytes,
        mime_type=artifact.mime_type,
        layout=getattr(artifact, "layout", None),
        raw_html=raw_html,
        dashboard_kind=dashboard_kind,
        data_sources=data_sources,
    )


def _request_failure(message: str, fetch_result: object) -> str:
    """Attach the failed request so a raised error names its URL, method, and headers."""
    return explain_request_failure(
        message,
        url=getattr(fetch_result, "url", ""),
        method=getattr(fetch_result, "method", None) or "GET",
        headers=getattr(fetch_result, "request_headers", None),
        response_headers=getattr(fetch_result, "headers", None),
    )


type _PdfDownload = tuple[str, bytes]  # Resolved URL and bytes beginning with the PDF header.
_discovery_locks: WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str, str], asyncio.Lock] = WeakValueDictionary()


@task(name="web-scout-raw-pdf")
async def _store_pdf_download(
    url: str, wait_for_selector: str, download: _PdfDownload | None
) -> _PdfDownload | None:
    return download


async def _read_pdf_download(url: str, wait_for_selector: str) -> _PdfDownload | None:
    return cast(
        "_PdfDownload | None",
        await read_cached_result("pdf-download", url=url, wait_for_selector=wait_for_selector),
    )


async def _write_pdf_download(url: str, wait_for_selector: str, download: _PdfDownload | None) -> None:
    await call_cached_task(
        _store_pdf_download,
        kind="pdf-download",
        refresh=True,
        exclude=("download",),
        url=url,
        wait_for_selector=wait_for_selector,
        download=download,
    )


@task(name="web-scout-url-fetch")
async def _url_fetch_task(
    url: str,
    wait_for_selector: str,
    vision_model: str,
    exclude_domains: tuple[str, ...],
    data_capture_version: int,
) -> CachedSourceArtifact | None:
    """Fetch a source. A None result refers to a PDF in the download cache.

    ``data_capture_version`` only shapes the cache key: bumping it stops reuse of pages
    cached before dashboard data capture existed.
    """
    # Callers with different rendering options can still share a PDF download.
    key = (asyncio.get_running_loop(), url, wait_for_selector)
    lock = _discovery_locks.setdefault(key, asyncio.Lock())
    async with lock:
        return await _fetch_source(url, wait_for_selector, vision_model, exclude_domains)


async def _fetch_source(
    url: str, wait_for_selector: str, vision_model: str, exclude_domains: tuple[str, ...]
) -> CachedSourceArtifact | None:
    from web_scout.scraping import DefaultParser, fetch_and_parse_url

    refresh = refresh_url_cache_enabled()
    existing_pdf = await _read_pdf_download(url, wait_for_selector)
    if existing_pdf is not None and not refresh:
        return None

    fetch_result, parse_result = await fetch_and_parse_url(
        url,
        wait_for=wait_for_selector or None,
        exclude_domains=frozenset(exclude_domains) or None,
        parser=DefaultParser(vision_model=vision_model or None, _defer_pdf_conversion=True),
    )
    if fetch_result.error == "blocked domain":
        return CachedSourceArtifact(
            url=url,
            title="",
            artifact_kind="text",
            error="skipped: blocked domain",
        )
    if fetch_result.error and fetch_result.error != "__DOWNLOAD_REDIRECT__":
        raise RuntimeError(_request_failure(fetch_result.error, fetch_result))
    if parse_result.error:
        raise RuntimeError(_request_failure(parse_result.error, fetch_result))
    artifact = parse_result.artifact
    if artifact.kind == "binary" and artifact.mime_type == "application/pdf":
        await _write_pdf_download(url, wait_for_selector, (parse_result.url, artifact.binary_bytes))
        return None
    # A dashboard's figures may live only in its data sources, so empty text with sources is still cached.
    if not parse_result.text_content.strip() and parse_result.artifact.kind == "text" and not parse_result.data_sources:
        raise RuntimeError("Extraction returned empty content")
    if existing_pdf is not None:
        # A refreshed URL can now serve HTML. Retire the old PDF entry.
        await _write_pdf_download(url, wait_for_selector, None)
    return cacheable_from_parse_result(url, parse_result)


async def _get_url_artifact(
    url: str, wait_for_selector: str, vision_model: str, exclude_domains: tuple[str, ...], *, refresh: bool
) -> CachedSourceArtifact | None:
    return cast(
        CachedSourceArtifact | None,
        await call_cached_task(
            _url_fetch_task,
            kind="url",
            refresh=refresh,
            url=url,
            wait_for_selector=wait_for_selector,
            vision_model=vision_model,
            exclude_domains=exclude_domains,
            data_capture_version=1,
        ),
    )


async def get_or_fetch_session_source_artifact(
    *,
    url: str,
    wait_for: Optional[str],
    vision_model: Optional[str],
    exclude_domains: Optional[frozenset[str]],
    max_pdf_pages: int,
) -> tuple[Optional[CachedSourceArtifact], Optional[str]]:
    """Load or fetch a query-agnostic source artifact."""
    from web_scout.scraping._document import parse_pdf_artifact
    from web_scout.scraping._resources import pdf_admission

    url = ResearchTracker.normalize_url(url)
    selector = wait_for or ""
    domains = tuple(sorted(exclude_domains or ()))
    if is_blocked_domain(url, domains):
        return None, "skipped: blocked domain"
    refresh = refresh_url_cache_enabled()
    try:
        download = None if refresh else await _read_pdf_download(url, selector)
        if download is None:
            for force in (refresh, True):
                cached = await _get_url_artifact(url, selector, vision_model or "", domains, refresh=force)
                if cached is not None:
                    return (None, cached.error) if cached.error else (cached, None)
                download = await _read_pdf_download(url, selector)
                if download is not None:
                    break
            else:
                raise RuntimeError(f"PDF download cache is missing the bytes for {url}")

        resolved_url, pdf_bytes = download
        async with pdf_admission():
            artifact = await parse_pdf_artifact(pdf_bytes, resolved_url, max_pdf_pages, vision_model=vision_model)
        parsed = ParseResult(
            url=resolved_url, title=artifact.title, text_content=artifact.text_content, links=[], artifact=artifact,
        )
        return cacheable_from_parse_result(url, parsed), None
    except Exception as exc:
        return None, str(exc)
