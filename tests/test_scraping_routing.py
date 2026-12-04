"""Unit tests for URL routing and content-type detection.

Tests have been updated to target ``_classify_fetch_result`` (the new routing
function in ``_parser.py``) and ``FetchResult`` instead of the removed
``plan._validate_url`` / ``ScrapeStrategy`` API.
"""

import base64
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from web_scout.scraping import DefaultParser, FetchResult, ScraplingFetcher, SourceArtifact, URLContext
from web_scout.scraping._download import download_pdf
from web_scout.scraping._fetcher import _is_download_navigation_error
from web_scout.scraping._markdown import append_links
from web_scout.scraping._parser import _classify_fetch_result
from web_scout.scraping.constants import RECOMMENDED_EXCLUDE_DOMAINS
from web_scout.scraping.page_classifier import looks_like_document_resource
from web_scout.scraping.utils import trim_json_value

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_result(url: str, **kwargs: Any) -> FetchResult:
    defaults: dict[str, Any] = dict(
        status=200,
        content_type="text/html",
        content_disposition="",
        html_content="<html><body>hello</body></html>",
        body=None,
        headers={},
        used_browser=False,
    )
    defaults.update(kwargs)
    return FetchResult(url=url, **defaults)


# ---------------------------------------------------------------------------
# looks_like_document_resource
# ---------------------------------------------------------------------------


def test_looks_like_document_resource_uses_content_disposition():
    assert (
        looks_like_document_resource(
            "https://example.org/download?id=123",
            "application/octet-stream",
            'attachment; filename="report.pdf"',
        )
        is True
    )


# ---------------------------------------------------------------------------
# _classify_fetch_result — routing heuristics
# ---------------------------------------------------------------------------


def test_classify_html():
    assert _classify_fetch_result(_make_result("https://example.org/page")) == "html"


def test_classify_json_by_content_type():
    r = _make_result(
        "https://api.example.org/data",
        content_type="application/json",
        html_content='{"key": "value"}',
    )
    assert _classify_fetch_result(r) == "json"


def test_classify_pdf_by_url_extension():
    r = _make_result("https://example.org/report.pdf", html_content=None, body=None)
    assert _classify_fetch_result(r) == "document"


def test_classify_pdf_by_content_disposition():
    r = _make_result(
        "https://example.org/download?id=123",
        content_type="application/octet-stream",
        content_disposition='attachment; filename="report.pdf"',
        html_content=None,
        body=None,
    )
    assert _classify_fetch_result(r) == "document"


def test_classify_http_404_is_skip():
    r = _make_result("https://example.org/gone", status=404, html_content=None, body=None)
    assert _classify_fetch_result(r) == "skip"


def test_classify_http_410_is_skip():
    r = _make_result("https://example.org/removed", status=410, html_content=None, body=None)
    assert _classify_fetch_result(r) == "skip"


def test_classify_image_by_content_type():
    r = _make_result("https://example.org/chart.png", content_type="image/png", html_content=None)
    assert _classify_fetch_result(r) == "image"


def test_classify_blocked_domain_error_is_skip():
    r = _make_result("https://www.youtube.com/watch?v=abc", status=403, error="blocked domain")
    assert _classify_fetch_result(r) == "skip"


@pytest.mark.asyncio
async def test_parser_preserves_fetch_error_when_status_is_zero():
    error = "source_http_error: browser fetch failed: net::ERR_CONNECTION_TIMED_OUT"
    result = _make_result(
        "https://example.org/report",
        status=0,
        html_content=None,
        error=error,
    )

    parsed = await DefaultParser().dispatch(
        result,
        URLContext(url=result.url, depth=0),
    )

    assert parsed.error.startswith(error)
    assert "GET https://example.org/report" in parsed.error
    assert "headers:" in parsed.error


@pytest.mark.asyncio
async def test_http_status_error_includes_method_url_and_headers():
    result = _make_result(
        "https://example.org/secret",
        status=403,
        html_content=None,
        body=None,
        method="GET",
        request_headers={"User-Agent": "web-scout", "Authorization": "secret-token"},
        headers={"server": "cloudflare", "cf-ray": "abc"},
    )

    parsed = await DefaultParser().dispatch(result, URLContext(url=result.url, depth=0))

    assert parsed.error.startswith("HTTP 403 | GET https://example.org/secret | headers: ")
    assert "User-Agent: web-scout" in parsed.error
    assert "Authorization: <redacted>" in parsed.error
    assert "secret-token" not in parsed.error
    assert "response headers:" in parsed.error
    assert "cf-ray: abc" in parsed.error


def test_classify_legacy_doc_extension_is_skip():
    """Unsupported legacy formats (.doc, .xls) must be skipped."""
    r = _make_result("https://example.org/report.doc", html_content=None, body=None)
    assert _classify_fetch_result(r) == "skip"


def test_classify_json_content_type_with_html_payload_returns_html():
    """application/json served with HTML body should route to html."""
    html = "<html><head><title>Report</title></head><body>" + ("prose " * 100) + "</body></html>"
    r = _make_result(
        "https://example.org/download?id=123",
        content_type="application/json",
        html_content=html,
    )
    assert _classify_fetch_result(r) == "html"


def test_classify_json_content_type_with_pdf_magic_bytes():
    """application/json served with PDF magic bytes should route to document."""
    r = _make_result(
        "https://example.org/download?id=123",
        content_type="application/json",
        content_disposition='attachment; filename="report.pdf"',
        html_content=None,
        body=b"%PDF-1.7 mock data",
    )
    assert _classify_fetch_result(r) == "document"


# ---------------------------------------------------------------------------
# trim_json_value utility
# ---------------------------------------------------------------------------


def test_trim_json_value_limits_large_collections():
    data = {
        "items": list(range(30)),
        "nested": {"a": {"b": {"c": {"d": {"e": 1}}}}},
    }
    trimmed = trim_json_value(data, max_items=5, max_depth=3)
    assert len(trimmed["items"]) == 6
    assert trimmed["items"][-1] == "... 25 more items omitted"
    assert "truncated" in trimmed["nested"]["a"]["b"]


# ---------------------------------------------------------------------------
# append_links
# ---------------------------------------------------------------------------


def test_append_links_keeps_icon_only_external_document_links():
    content = "Repository record content"
    result = SimpleNamespace(
        css=lambda _: [
            SimpleNamespace(
                attrib={"href": "https://cdn.example.org/laws/kenya-forestry-law.pdf"},
                get_all_text=lambda: "",
            )
        ]
    )

    enriched = append_links(content, result)

    assert "### Links on Page:" in enriched
    assert "https://cdn.example.org/laws/kenya-forestry-law.pdf" in enriched


def test_append_links_surfaces_citation_pdf_url_meta():
    content = "Repository abstract only"
    html = """
    <html><head>
      <meta name="citation_pdf_url"
            content="http://openknowledge.fao.org/bitstreams/c1caede2-ea98-46b0-b663-4cae429e05d3/download">
    </head><body><p>Abstract</p></body></html>
    """

    enriched = append_links(content, None, html=html)

    assert "### Links on Page:" in enriched
    assert (
        "[Download PDF](https://openknowledge.fao.org/server/api/core/bitstreams/"
        "c1caede2-ea98-46b0-b663-4cae429e05d3/content)"
    ) in enriched


def test_resolve_document_download_url_rewrites_dspace_frontend_route():
    from web_scout.scraping.utils import resolve_document_download_url

    frontend = "https://openknowledge.fao.org/bitstreams/c1caede2-ea98-46b0-b663-4cae429e05d3/download"
    assert resolve_document_download_url(frontend) == (
        "https://openknowledge.fao.org/server/api/core/bitstreams/c1caede2-ea98-46b0-b663-4cae429e05d3/content"
    )
    assert resolve_document_download_url("https://example.org/report.pdf") == ("https://example.org/report.pdf")


def test_primary_pdf_url_from_dspace_item_payload_prefers_original_pdf():
    from web_scout.scraping.utils import primary_pdf_url_from_dspace_item_payload

    payload = {
        "_embedded": {
            "bundles": {
                "_embedded": {
                    "bundles": [
                        {
                            "name": "THUMBNAIL",
                            "_embedded": {
                                "bitstreams": {
                                    "_embedded": {
                                        "bitstreams": [
                                            {
                                                "name": "thumb.jpg",
                                                "_links": {
                                                    "content": {
                                                        "href": "https://openknowledge.fao.org/server/api/core/bitstreams/thumb/content"
                                                    }
                                                },
                                            }
                                        ]
                                    }
                                }
                            },
                        },
                        {
                            "name": "ORIGINAL",
                            "_embedded": {
                                "bitstreams": {
                                    "_embedded": {
                                        "bitstreams": [
                                            {
                                                "name": "ce0220en.pdf",
                                                "_links": {
                                                    "content": {
                                                        "href": "https://openknowledge.fao.org/server/api/core/bitstreams/c1caede2-ea98-46b0-b663-4cae429e05d3/content"
                                                    }
                                                },
                                            }
                                        ]
                                    }
                                }
                            },
                        },
                    ]
                }
            }
        }
    }

    assert primary_pdf_url_from_dspace_item_payload(payload) == (
        "https://openknowledge.fao.org/server/api/core/bitstreams/c1caede2-ea98-46b0-b663-4cae429e05d3/content"
    )


# ---------------------------------------------------------------------------
# download_pdf fallback chain
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_download_pdf_falls_back_to_urllib(monkeypatch):
    """When Scrapling fetch fails, the Chain-of-Responsibility falls through to urllib."""
    from web_scout.scraping import _download as dl

    async def _scrapling_fails(self, url):
        return None  # simulate Scrapling returning nothing

    async def _urllib_succeeds(self, url):
        return b"%PDF-1.7 mock data"

    async def _browser_unexpected(self, url):
        raise AssertionError("browser fallback should not be needed")

    monkeypatch.setattr(dl._ScraplingFetcher, "_attempt", _scrapling_fails)
    monkeypatch.setattr(dl._UrllibDownloader, "_attempt", _urllib_succeeds)
    monkeypatch.setattr(dl._StealthyBrowser, "_attempt", _browser_unexpected)

    pdf_bytes, error = await download_pdf("https://example.org/report.pdf")

    assert error is None
    assert pdf_bytes == b"%PDF-1.7 mock data"


@pytest.mark.asyncio
async def test_browser_preferred_pdf_download_retains_http_fallbacks(monkeypatch):
    """A failed browser-first attempt must continue through the HTTP chain."""
    from web_scout.scraping import _download as dl

    async def _browser_fails(self, url):
        return None

    async def _scrapling_succeeds(self, url):
        return b"%PDF-1.7 mock data"

    async def _urllib_unexpected(self, url):
        raise AssertionError("urllib should not be needed")

    monkeypatch.setattr(dl._StealthyBrowser, "_attempt", _browser_fails)
    monkeypatch.setattr(dl._ScraplingFetcher, "_attempt", _scrapling_succeeds)
    monkeypatch.setattr(dl._UrllibDownloader, "_attempt", _urllib_unexpected)

    pdf_bytes, error = await download_pdf("https://example.org/report.pdf", needs_browser=True)

    assert error is None
    assert pdf_bytes == b"%PDF-1.7 mock data"


@pytest.mark.parametrize("prefix", [b"\t\n", b"\xef\xbb\xbf", b"\xbfW\x03\x00" * 2, b"x" * 12, b"x" * 13])
async def test_download_handlers_share_pdf_header_window(monkeypatch, prefix):
    from web_scout.scraping import _akamai, _resources
    from web_scout.scraping import _download as dl

    pdf = b"%PDF-1.7 mock data"
    payload = prefix + pdf
    expected = pdf if len(prefix) <= 12 else None
    url = "https://example.org/report.pdf"
    interstitial = AsyncMock(return_value=None)
    monkeypatch.setattr(_akamai, "follow_akamai_interstitial", interstitial)
    monkeypatch.setattr(_resources, "binary_session", object)
    monkeypatch.setattr(dl._ScraplingFetcher, "_read", AsyncMock(return_value=payload))
    monkeypatch.setattr(dl, "_urllib_download_sync", lambda url: (payload, "application/pdf"))

    async def browser_fetch(url, **kwargs):
        page = SimpleNamespace(url=url, evaluate=AsyncMock(return_value=base64.b64encode(payload)))
        await kwargs["page_action"](page)

    monkeypatch.setattr(dl, "stealthy_fetch", browser_fetch)
    assert await dl._ScraplingFetcher()._attempt(url) == expected
    assert await dl._UrllibDownloader()._attempt(url) == expected
    assert await dl._StealthyBrowser()._attempt(url) == expected
    if expected is not None:
        interstitial.assert_not_awaited()
    else:
        interstitial.assert_awaited_once()


class _FakePdfViewerPage:
    """Page left on Chromium's PDF viewer after a redirect to the final PDF URL."""

    def __init__(self, url, result):
        self.url = url
        self.result = result
        self.calls = []

    async def evaluate(self, script, arg):
        self.calls.append(arg)
        return self.result


@pytest.mark.asyncio
async def test_browser_pdf_download_fetches_final_url_inside_page(monkeypatch):
    """The browser fallback reads PDF bytes in-page, not from the viewer HTML body."""
    import base64

    from web_scout.scraping import _download as dl

    page = _FakePdfViewerPage(
        "https://cdn.example.org/final.pdf",
        base64.b64encode(b"%PDF-1.7 browser bytes").decode(),
    )

    async def fake_stealthy_fetch(url, **kwargs):
        assert kwargs["wait_ready"] is False
        await kwargs["page_action"](page)
        return SimpleNamespace(status=200, body=b"<!doctype html><iframe></iframe>")

    monkeypatch.setattr(dl, "stealthy_fetch", fake_stealthy_fetch)

    data = await dl._StealthyBrowser()._attempt("https://example.org/report.pdf")

    assert data == b"%PDF-1.7 browser bytes"
    assert page.calls[0][0] == "https://cdn.example.org/final.pdf"


@pytest.mark.asyncio
async def test_browser_pdf_download_rejects_non_pdf_or_oversized(monkeypatch):
    """No bytes (HTTP error / over budget) or non-PDF bytes fall through to the next handler."""
    import base64

    from web_scout.scraping import _download as dl

    monkeypatch.setenv("WEB_SCOUT_MAX_PDF_BYTES", "1234")
    for result in (None, base64.b64encode(b"<html>blocked</html>").decode()):
        page = _FakePdfViewerPage("https://example.org/report.pdf", result)

        async def fake_stealthy_fetch(url, **kwargs):
            await kwargs["page_action"](page)
            return SimpleNamespace(status=200, body=b"")

        monkeypatch.setattr(dl, "stealthy_fetch", fake_stealthy_fetch)
        assert await dl._StealthyBrowser()._attempt("https://example.org/report.pdf") is None
        assert page.calls[0][1] == 1234


@pytest.mark.asyncio
async def test_pdf_download_streams_from_pooled_session(monkeypatch):
    from contextlib import asynccontextmanager

    from web_scout.scraping import _download as dl

    class Response:
        status_code = 200

        async def aiter_content(self):
            yield b"%PDF-1.7 "
            yield b"mock data"

    class Session:
        @asynccontextmanager
        async def stream(self, method, url, **kwargs):
            assert method == "GET"
            assert kwargs["impersonate"] == "chrome"
            yield Response()

    monkeypatch.setattr("web_scout.scraping._resources.binary_session", lambda: Session())
    assert await dl._ScraplingFetcher()._attempt("https://example.org/report.pdf") == b"%PDF-1.7 mock data"


# ---------------------------------------------------------------------------
# ScraplingFetcher: URL screening and browser error handling
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetcher_rejects_non_absolute_url_before_network():
    malformed = "[https://example.org/report.pdf](https://example.org/report.pdf)"

    result = await ScraplingFetcher().fetch(malformed, URLContext(url=malformed, depth=0))

    assert result.status == 0
    assert result.error == "invalid URL: URL must use http or https"


@pytest.mark.asyncio
async def test_fetcher_routes_known_pdf_through_binary_download_chain(monkeypatch):
    from scrapling.fetchers import AsyncFetcher

    from web_scout.scraping import _download as dl

    url = "https://example.org/report.pdf"
    pdf_bytes = b"%PDF-1.7 mock data"

    async def _fake_download(requested_url, **kwargs):
        assert requested_url == url
        return pdf_bytes, None

    async def _generic_fetch_unexpected(*args, **kwargs):
        raise AssertionError("known PDFs must not use the generic fetch path")

    monkeypatch.setattr(dl, "download_pdf", _fake_download)
    monkeypatch.setattr(AsyncFetcher, "get", _generic_fetch_unexpected)

    result = await ScraplingFetcher().fetch(url, URLContext(url=url, depth=0))

    assert result.status == 200
    assert result.content_type == "application/pdf"
    assert result.body == pdf_bytes
    assert result.error is None


@pytest.mark.asyncio
async def test_fetcher_reports_pdf_when_content_type_header_is_missing(monkeypatch):
    """A %PDF body is application/pdf even when the server omits Content-Type."""
    url = "https://publisher.example/article/1816/pdf"
    pdf = b"%PDF-1.7 paper"

    class _Response:
        status = 200
        body = pdf
        html_content = ""
        headers = {"content-disposition": 'attachment; filename="paper.pdf"'}

    async def _get(requested, **kwargs):
        assert requested == url
        return _Response()

    monkeypatch.setattr("web_scout.scraping._resources.http_get", _get)

    result = await ScraplingFetcher().fetch(url, URLContext(url=url, depth=0))

    assert result.error is None
    assert result.content_type == "application/pdf"
    assert result.headers["content-type"] == "application/pdf"
    assert result.body == pdf


@pytest.mark.asyncio
async def test_fetcher_reports_pdf_when_content_type_is_octet_stream(monkeypatch):
    """A %PDF body sent as octet-stream is application/pdf."""
    url = "https://publisher.example/article/1816/pdf"
    pdf = b"%PDF-1.7 paper"

    class _Response:
        status = 200
        body = pdf
        html_content = ""
        headers = {
            "content-type": "application/octet-stream",
            "content-disposition": 'attachment; filename="paper.pdf"',
        }

    async def _get(requested, **kwargs):
        return _Response()

    monkeypatch.setattr("web_scout.scraping._resources.http_get", _get)

    result = await ScraplingFetcher().fetch(url, URLContext(url=url, depth=0))

    assert result.content_type == "application/pdf"
    assert result.headers["content-type"] == "application/pdf"
    assert result.body == pdf


@pytest.mark.asyncio
async def test_fetcher_403_records_the_request(monkeypatch):
    """A non-challenge 403 keeps the method and request headers for the error traceback."""
    url = "https://example.org/denied"

    class _Response:
        status = 403
        body = b""
        html_content = "<html>forbidden</html>"
        headers = {"server": "example", "www-authenticate": "Bearer"}
        method = "GET"
        request_headers = {"User-Agent": "web-scout", "Accept": "text/html"}

    async def _get(requested, **kwargs):
        return _Response()

    monkeypatch.setattr("web_scout.scraping._resources.http_get", _get)

    result = await ScraplingFetcher().fetch(url, URLContext(url=url, depth=0))
    parsed = await DefaultParser().dispatch(result, URLContext(url=url, depth=0))

    assert result.method == "GET"
    assert result.request_headers["User-Agent"] == "web-scout"
    assert parsed.error is not None
    assert parsed.error.startswith("HTTP 403 | GET https://example.org/denied | headers: ")
    assert "User-Agent: web-scout" in parsed.error
    assert "Accept: text/html" in parsed.error
    assert "www-authenticate: Bearer" in parsed.error


@pytest.mark.asyncio
async def test_files_url_timeout_is_not_misclassified_as_download(monkeypatch):

    from web_scout.scraping import _scrapling

    url = "https://example.org/files/report?id=123"

    async def _fast_timeout(*args, **kwargs):
        raise TimeoutError("request timed out")

    async def _browser_timeout(*args, **kwargs):
        raise RuntimeError(f"Page.goto: net::ERR_CONNECTION_TIMED_OUT at {url}")

    monkeypatch.setattr("web_scout.scraping._resources.http_get", _fast_timeout)
    monkeypatch.setattr(_scrapling, "stealthy_fetch", _browser_timeout)

    result = await ScraplingFetcher().fetch(url, URLContext(url=url, depth=0))

    assert result.error.startswith("source_http_error: HTTP fetch failed:")
    assert result.error != "__DOWNLOAD_REDIRECT__"
    assert "GET https://example.org/files/report?id=123" in result.error
    assert "headers:" in result.error


def test_download_navigation_detection_requires_explicit_playwright_signal():
    assert _is_download_navigation_error("Page.goto: Download is starting") is True
    assert _is_download_navigation_error("Timeout at https://example.org/files/report") is False


# ---------------------------------------------------------------------------
# ScraplingFetcher + DefaultParser: document metadata flows to parse_document
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scrape_pipeline_passes_document_metadata_from_fetch_result(monkeypatch):
    """Metadata (content_type, content_disposition) from FetchResult flows into parse_document."""
    from web_scout.scraping import _document as doc_module

    captured_kwargs: dict = {}

    async def _fake_scrape_document(url, **kwargs):
        captured_kwargs.update(kwargs)
        return SourceArtifact(kind="text", title="report.pdf", text_content="PDF content"), None

    monkeypatch.setattr(doc_module, "scrape_document", _fake_scrape_document)

    fake_fetch = FetchResult(
        url="https://example.org/download?id=123",
        status=200,
        content_type="application/octet-stream",
        content_disposition='attachment; filename="report.pdf"',
        html_content=None,
        body=None,
        headers={},
        used_browser=False,
    )
    monkeypatch.setattr(ScraplingFetcher, "fetch", lambda self, url, context: _async_return(fake_fetch))

    fetcher = ScraplingFetcher()
    parser = DefaultParser()
    context = URLContext(url="https://example.org/download?id=123", depth=0)
    fetch_result = await fetcher.fetch("https://example.org/download?id=123", context)
    parse_result = await parser.dispatch(fetch_result, context)

    assert parse_result.error is None
    assert parse_result.text_content == "PDF content"
    assert captured_kwargs["known_content_type"] == "application/octet-stream"
    assert captured_kwargs["known_content_disposition"] == 'attachment; filename="report.pdf"'


@pytest.mark.asyncio
async def test_scrape_document_reuses_prefetched_pdf_bytes(monkeypatch):
    from web_scout.scraping import _document as doc_module

    pdf_bytes = b"%PDF-1.7 mock data"

    async def _download_unexpected(*args, **kwargs):
        raise AssertionError("prefetched PDF bytes must not be downloaded again")

    async def _fake_convert(received_bytes, url, max_pages, *, vision_model=None):
        assert received_bytes == pdf_bytes
        from web_scout.scraping.types import PdfDocumentLayout

        return "Extracted PDF content with enough text. " * 20, PdfDocumentLayout(document_title="report.pdf")

    monkeypatch.setattr(doc_module, "download_pdf", _download_unexpected)
    monkeypatch.setattr(doc_module, "_convert_pdf_to_markdown", _fake_convert)

    artifact, error = await doc_module.scrape_document(
        "https://example.org/report.pdf",
        known_content_type="application/pdf",
        prefetched_bytes=pdf_bytes,
    )

    assert error is None
    assert artifact.kind == "text"
    assert "Extracted PDF content" in artifact.text_content


@pytest.mark.asyncio
async def test_scrape_document_returns_binary_for_low_text_pdf(monkeypatch):
    from web_scout.scraping import _document as doc_module

    pdf_bytes = b"%PDF-1.7 scanned"

    async def _fake_convert(received_bytes, url, max_pages, *, vision_model=None):
        from web_scout.scraping.types import PdfDocumentLayout

        markdown = "========== page 1 start ==========\n\n<!-- image -->\n\n========== page 1 end =========="
        return markdown, PdfDocumentLayout(document_title="scan.pdf")

    monkeypatch.setattr(doc_module, "_convert_pdf_to_markdown", _fake_convert)

    artifact, error = await doc_module.scrape_document(
        "https://example.org/scan.pdf",
        known_content_type="application/pdf",
        prefetched_bytes=pdf_bytes,
    )

    assert error is None
    assert artifact.kind == "binary"
    assert artifact.mime_type == "application/pdf"
    assert artifact.binary_bytes == pdf_bytes
    assert artifact.title == "scan.pdf"


async def _async_return(value):
    return value


# ---------------------------------------------------------------------------
# Blocked-domain policy
# ---------------------------------------------------------------------------


def test_open_access_publishers_not_blocked():
    """Open-access journals must not be in the default block list."""
    open_access = [
        "frontiersin.org",
        "mdpi.com",
        "journals.plos.org",
    ]
    for domain in open_access:
        assert domain not in RECOMMENDED_EXCLUDE_DOMAINS, f"{domain} is open-access and should not be blocked"


def test_abstract_available_publishers_not_blocked():
    """Publishers with accessible abstracts must not be in the default block list."""
    abstract_available = [
        "researchgate.net",
        "nature.com",
        "academic.oup.com",
    ]
    for domain in abstract_available:
        assert domain not in RECOMMENDED_EXCLUDE_DOMAINS, f"{domain} has accessible content and should not be blocked"


def test_paywalled_publishers_remain_blocked():
    """Hard-paywalled publishers (login-gated even for abstracts) must stay blocked."""
    paywalled = [
        "jstor.org",
    ]
    for domain in paywalled:
        assert domain in RECOMMENDED_EXCLUDE_DOMAINS, f"{domain} is paywalled and should stay blocked"


def test_cloudflare_publishers_unblocked():
    """Publishers scrapeable via shared stealth sessions must not be blocked."""
    unblocked = [
        "sciencedirect.com",
        "springer.com",
        "link.springer.com",
        "wiley.com",
        "onlinelibrary.wiley.com",
        "tandfonline.com",
        "sagepub.com",
        "cambridge.org",
    ]
    for domain in unblocked:
        assert domain not in RECOMMENDED_EXCLUDE_DOMAINS, f"{domain} is scrapeable and should not be blocked"
