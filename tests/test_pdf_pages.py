"""Tests for UrlEntry.has_pdf_pages, PdfFetchError, and get_pdf_pages()."""

import pytest

from web_scout import ParsedPdfPages, PdfFetchError, UrlEntry, get_pdf_pages
from web_scout._pipeline_rules import _build_exclude_domain_set
from web_scout.scraping import FetchResult, ParseResult
from web_scout.scraping.types import PdfDocumentLayout, PdfPageSpan, PdfSectionSpan, SourceArtifact
from web_scout.tools import ResearchTracker, create_scrape_and_extract_tool
from web_scout.tools.extractor import ExtractorOutput
from web_scout.tools.session_cache import get_or_fetch_session_source_artifact


def _sample_bannered_pdf_markdown() -> tuple[str, PdfDocumentLayout]:
    markdown = (
        "========== page 1 start ==========\n"
        "# National Soil Assessment\n\n"
        "## 1 Introduction\n\n"
        "Baseline erosion overview for highlands.\n"
        "========== page 1 end ==========\n\n"
        "========== page 2 start ==========\n"
        "### 1.1 Plot Methodology\n\n"
        "| Zone | Rate |\n"
        "| --- | --- |\n"
        "| Steep | 12.0 |\n"
        "========== page 2 end =========="
    )
    layout = PdfDocumentLayout(
        document_title="National Soil Assessment",
        pages=(
            PdfPageSpan(page=1, start_line=1, end_line=7),
            PdfPageSpan(page=2, start_line=9, end_line=15),
        ),
        sections=(
            PdfSectionSpan(
                title="National Soil Assessment",
                level=1,
                start_line=2,
                end_line=15,
                page_start=1,
                page_end=2,
                heading_path=("National Soil Assessment",),
            ),
            PdfSectionSpan(
                title="1 Introduction",
                level=2,
                start_line=4,
                end_line=8,
                page_start=1,
                page_end=1,
                heading_path=("National Soil Assessment", "1 Introduction"),
            ),
            PdfSectionSpan(
                title="1.1 Plot Methodology",
                level=3,
                start_line=10,
                end_line=15,
                page_start=2,
                page_end=2,
                heading_path=("National Soil Assessment", "1 Introduction", "1.1 Plot Methodology"),
            ),
        ),
    )
    return markdown, layout


def test_url_entry_defaults():
    entry = UrlEntry(url="https://example.org/a.pdf")
    assert entry.mime_type == ""
    assert entry.has_pdf_pages is False


@pytest.mark.asyncio
async def test_scrape_document_sets_pdf_mime_type_on_readable_pdf(monkeypatch):
    import web_scout.scraping._document as doc_mod

    markdown, layout = _sample_bannered_pdf_markdown()
    monkeypatch.setattr(doc_mod, "_convert_pdf_to_markdown", lambda *a, **kw: _async_val((markdown, layout)))
    monkeypatch.setattr(doc_mod, "is_low_text", lambda *a, **kw: False)

    artifact, err = await doc_mod.scrape_document(
        "https://example.org/soil.pdf",
        known_content_type="application/pdf",
        prefetched_bytes=b"%PDF-1.7 fake",
    )
    assert err is None
    assert artifact.kind == "text"
    assert artifact.mime_type == "application/pdf"
    assert artifact.layout is layout


async def _async_val(value):
    return value


@pytest.mark.asyncio
async def test_scraper_tracks_has_pdf_pages_for_readable_scanned_and_html(monkeypatch):
    markdown, layout = _sample_bannered_pdf_markdown()
    monkeypatch.setattr(
        "web_scout.scraping._document._convert_pdf_to_markdown",
        lambda *args, **kwargs: _async_val(("", PdfDocumentLayout(document_title="Scanned Gazette"))),
    )

    async def _fake_extract_pdf(**kwargs):
        return "National Soil Assessment", "Erosion rate is 12.0 [p. 2].", (2,)

    async def _fake_run_extractor(*args, **kwargs):
        class _Res:
            def final_output_as(self, cls):
                return ExtractorOutput(
                    title="Page Title",
                    relevant_content="Detailed extracted findings from source with concrete evidence.",
                    has_evidence=True,
                    page_type="content",
                    relevant_links=[],
                )

        return _Res()

    monkeypatch.setattr("web_scout.tools.scraper.extract_pdf_for_query", _fake_extract_pdf)
    monkeypatch.setattr("web_scout.tools.scraper.run_with_retry", _fake_run_extractor)
    monkeypatch.setattr(
        "web_scout.tools.scraper.build_extractor_agent",
        lambda *a, **kw: (object(), lambda: _async_val(None)),
    )
    monkeypatch.setattr(
        "web_scout.scraping._vision.extract_pdf_via_vision",
        lambda **kw: _async_val(("Scanned OCR text with concrete measurements.", None)),
    )

    async def _fake_fetch(url, **kwargs):
        if url.endswith("readable.pdf"):
            art = SourceArtifact(
                kind="text",
                title="National Soil Assessment",
                text_content=markdown,
                mime_type="application/pdf",
                layout=layout,
            )
            return (
                FetchResult(
                    url=url,
                    status=200,
                    content_type="application/pdf",
                    content_disposition="",
                    html_content=None,
                    body=b"%PDF-1.7",
                    headers={},
                    used_browser=False,
                ),
                ParseResult(url=url, title=art.title, text_content=markdown, links=[], artifact=art),
            )
        if url.endswith("scanned.pdf"):
            art = SourceArtifact(
                kind="binary",
                title="Scanned Gazette",
                binary_bytes=b"%PDF-1.7 scanned",
                mime_type="application/pdf",
                layout=None,
            )
            return (
                FetchResult(
                    url=url,
                    status=200,
                    content_type="application/pdf",
                    content_disposition="",
                    html_content=None,
                    body=b"%PDF-1.7 scanned",
                    headers={},
                    used_browser=False,
                ),
                ParseResult(url=url, title=art.title, text_content="", links=[], artifact=art),
            )
        art = SourceArtifact(kind="text", title="HTML Report", text_content="Some HTML body", mime_type="text/html")
        return (
            FetchResult(
                url=url,
                status=200,
                content_type="text/html",
                content_disposition="",
                html_content="<html><body>Some HTML body</body></html>",
                body=None,
                headers={},
                used_browser=False,
            ),
            ParseResult(url=url, title="HTML Report", text_content="Some HTML body", links=[], artifact=art),
        )

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _fake_fetch)

    tracker = ResearchTracker()
    scrape = create_scrape_and_extract_tool(
        extractor_model="dummy",
        tracker=tracker,
        query="soil erosion",
        vision_model="gemini/flash",
        max_pdf_pages=80,
    )

    await scrape("https://example.org/readable.pdf")
    await scrape("https://example.org/scanned.pdf")
    await scrape("https://example.org/page.html")

    by_url = {e.url: e for e in tracker.entries_for_action("scraped")}
    assert by_url["https://example.org/readable.pdf"].mime_type == "application/pdf"
    assert by_url["https://example.org/readable.pdf"].has_pdf_pages is True

    assert by_url["https://example.org/scanned.pdf"].mime_type == "application/pdf"
    assert by_url["https://example.org/scanned.pdf"].has_pdf_pages is False

    assert by_url["https://example.org/page.html"].mime_type == "text/html"
    assert by_url["https://example.org/page.html"].has_pdf_pages is False


@pytest.mark.asyncio
async def test_get_pdf_pages_reuses_warm_cache_for_pdf_extensionless_and_direct_url(monkeypatch):
    markdown, layout = _sample_bannered_pdf_markdown()
    calls = {"n": 0}

    async def _fake_fetch(url, **kwargs):
        calls["n"] += 1
        art = SourceArtifact(
            kind="text",
            title="National Soil Assessment",
            text_content=markdown,
            mime_type="application/pdf",
            layout=layout,
        )
        return (
            FetchResult(
                url=url,
                status=200,
                content_type="application/pdf",
                content_disposition="",
                html_content=None,
                body=b"%PDF-1.7",
                headers={},
                used_browser=False,
            ),
            ParseResult(url=url, title=art.title, text_content=markdown, links=[], artifact=art),
        )

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _fake_fetch)

    # 1. Warm cache for standard .pdf URL with exclude_domains + vision_model + max_pdf_pages=80
    exclude_list = ["youtube.com", "faolex.fao.org"]
    excluded_open = _build_exclude_domain_set(exclude_domains=exclude_list, include_domains=None, direct_url=None)
    pdf_url = "https://example.org/docs/soil_assessment.pdf"
    await get_or_fetch_session_source_artifact(
        url=pdf_url,
        wait_for=None,
        vision_model="openai.gpt-6-luna",
        exclude_domains=excluded_open,
        max_pdf_pages=80,
    )
    assert calls["n"] == 1

    parsed = await get_pdf_pages(
        pdf_url,
        max_pdf_pages=80,
        vision_model="openai.gpt-6-luna",
        exclude_domains=exclude_list,
    )
    assert calls["n"] == 1  # 100% cache hit, 0 network calls!
    assert isinstance(parsed, ParsedPdfPages)
    assert parsed.title == "National Soil Assessment"
    assert set(parsed.pages.keys()) == {1, 2}
    assert "========== page" not in parsed.pages[1]
    assert "Baseline erosion overview for highlands." in parsed.pages[1]
    assert "| Steep | 12.0 |" in parsed.pages[2]
    assert parsed.section_by_page[1] == "National Soil Assessment > 1 Introduction"
    assert parsed.section_by_page[2] == "National Soil Assessment > 1 Introduction > 1.1 Plot Methodology"

    # 2. Warm cache for extensionless repository bitstream URL
    bitstream_url = "https://repo.example.org/bitstreams/99a8b7/download"
    await get_or_fetch_session_source_artifact(
        url=bitstream_url,
        wait_for=None,
        vision_model="openai.gpt-6-luna",
        exclude_domains=excluded_open,
        max_pdf_pages=80,
    )
    assert calls["n"] == 2

    parsed_bitstream = await get_pdf_pages(
        bitstream_url,
        max_pdf_pages=80,
        vision_model="openai.gpt-6-luna",
        exclude_domains=exclude_list,
    )
    assert calls["n"] == 2  # Warm cache hit despite no .pdf extension!
    assert parsed_bitstream is not None
    assert set(parsed_bitstream.pages.keys()) == {1, 2}

    # 3. Warm cache for FAOLEX direct_url mode (exclude_domains=None, direct_url=True)
    faolex_pdf = "https://faolex.fao.org/docs/pdf/alg68434.pdf"
    excluded_direct = _build_exclude_domain_set(exclude_domains=None, include_domains=None, direct_url=faolex_pdf)
    await get_or_fetch_session_source_artifact(
        url=faolex_pdf,
        wait_for=None,
        vision_model="gemini/gemini-3.7-flash",
        exclude_domains=excluded_direct,
        max_pdf_pages=80,
    )
    assert calls["n"] == 3

    parsed_faolex = await get_pdf_pages(
        faolex_pdf,
        max_pdf_pages=80,
        vision_model="gemini/gemini-3.7-flash",
        direct_url=True,
    )
    assert calls["n"] == 3  # Warm cache hit!
    assert parsed_faolex is not None
    assert parsed_faolex.pages[2].endswith("| Steep | 12.0 |")


@pytest.mark.asyncio
async def test_get_pdf_pages_distinguishes_permanent_none_from_transient_errors(monkeypatch):
    monkeypatch.setattr(
        "web_scout.scraping._document._convert_pdf_to_markdown",
        lambda *args, **kwargs: _async_val(("", PdfDocumentLayout(document_title="Scanned"))),
    )
    async def _fake_fetch(url, **kwargs):
        if "not-found" in url:
            return (
                FetchResult(
                    url=url,
                    status=404,
                    content_type="text/html",
                    content_disposition="",
                    html_content=None,
                    body=None,
                    headers={},
                    used_browser=False,
                    error="HTTP 404",
                ),
                None,
            )
        if "scanned" in url:
            art = SourceArtifact(
                kind="binary",
                title="Scanned",
                binary_bytes=b"%PDF-1.7",
                mime_type="application/pdf",
                layout=None,
            )
            return (
                FetchResult(
                    url=url,
                    status=200,
                    content_type="application/pdf",
                    content_disposition="",
                    html_content=None,
                    body=b"%PDF-1.7",
                    headers={},
                    used_browser=False,
                ),
                ParseResult(url=url, title="Scanned", text_content="", links=[], artifact=art),
            )
        if "html" in url:
            art = SourceArtifact(kind="text", title="Web", text_content="Hello world", mime_type="text/html")
            return (
                FetchResult(
                    url=url,
                    status=200,
                    content_type="text/html",
                    content_disposition="",
                    html_content="<p>Hello world</p>",
                    body=None,
                    headers={},
                    used_browser=False,
                ),
                ParseResult(url=url, title="Web", text_content="Hello world", links=[], artifact=art),
            )
        return (
            FetchResult(
                url=url,
                status=503,
                content_type="",
                content_disposition="",
                html_content=None,
                body=None,
                headers={},
                used_browser=False,
                error="HTTP 503 Service Unavailable",
            ),
            None,
        )

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _fake_fetch)

    assert await get_pdf_pages("https://example.org/not-found.pdf") is None
    assert await get_pdf_pages("https://example.org/scanned.pdf") is None
    assert await get_pdf_pages("https://example.org/html-page") is None

    with pytest.raises(PdfFetchError, match="503"):
        await get_pdf_pages("https://example.org/transient-503.pdf")
