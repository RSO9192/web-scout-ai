"""Prefect caches for PDF bytes and URL fetches."""

import asyncio

import pytest

import web_scout.result_cache as result_cache
import web_scout.scraping._document as document_module
from web_scout import get_pdf_pages
from web_scout.result_cache import use_result_cache
from web_scout.scraping import FetchResult, ParseResult, ScraplingFetcher
from web_scout.scraping._document import _convert_pdf_to_markdown
from web_scout.scraping.types import PdfDocumentLayout, SourceArtifact
from web_scout.tools.session_cache import get_or_fetch_session_source_artifact
from web_scout.tools.types import CachedSourceArtifact


def _fetch_result(url: str, *, status: int, error: str) -> FetchResult:
    return FetchResult(
        url=url,
        status=status,
        content_type="",
        content_disposition="",
        html_content=None,
        body=None,
        headers={},
        used_browser=False,
        error=error,
    )


def _parse_result(url: str, content: str) -> ParseResult:
    artifact = SourceArtifact(kind="text", title="Report", text_content=content)
    return ParseResult(url=url, title="Report", text_content=content, links=[], artifact=artifact)


@pytest.mark.asyncio
async def test_same_pdf_bytes_are_parsed_once(monkeypatch):
    calls = {"n": 0}
    layout = PdfDocumentLayout(document_title="Report")

    async def _fake_convert(pdf_bytes, max_pages, vision_model, filename):
        calls["n"] += 1
        await asyncio.sleep(0.05)
        return f"pages={max_pages} vision={vision_model}", layout

    monkeypatch.setattr(document_module, "_convert_pdf_bytes", _fake_convert)
    pdf = b"%PDF-1.7 same-bytes"

    first, second = await asyncio.gather(
        _convert_pdf_to_markdown(pdf, "https://example.org/a.pdf", 5),
        _convert_pdf_to_markdown(pdf, "https://example.org/b.pdf", 5),
    )

    assert calls["n"] == 1
    assert first == second == ("pages=5 vision=None", layout)

    await _convert_pdf_to_markdown(pdf, "https://example.org/c.pdf", 5)
    assert calls["n"] == 1

    await _convert_pdf_to_markdown(pdf, "https://example.org/a.pdf", 2)
    await _convert_pdf_to_markdown(pdf, "https://example.org/a.pdf", 5, vision_model="gemini/flash")
    assert calls["n"] == 3

    with use_result_cache(refresh_pdf_cache=True):
        await _convert_pdf_to_markdown(pdf, "https://example.org/a.pdf", 5)
    assert calls["n"] == 4


@pytest.mark.asyncio
async def test_same_url_is_fetched_once(monkeypatch):
    calls = {"n": 0}
    url = "https://example.org/report"

    async def _fake_fetch(url, **kwargs):
        calls["n"] += 1
        await asyncio.sleep(0.05)
        return FetchResult(
            url=url,
            status=200,
            content_type="text/html",
            content_disposition="",
            html_content="<html></html>",
            body=None,
            headers={},
            used_browser=False,
        ), _parse_result(url, "Broad source content")

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _fake_fetch)
    kwargs = dict(
        url=url,
        wait_for=None,
        vision_model=None,
        exclude_domains=None,
        max_pdf_pages=50,
    )
    first, second = await asyncio.gather(
        get_or_fetch_session_source_artifact(**kwargs),
        get_or_fetch_session_source_artifact(**kwargs),
    )

    assert calls["n"] == 1
    assert first == second
    assert first[0] == CachedSourceArtifact(
        url=url,
        title="Report",
        artifact_kind="text",
        text_content="Broad source content",
    )

    await get_or_fetch_session_source_artifact(**kwargs)
    assert calls["n"] == 1

    with use_result_cache(refresh_url_cache=True):
        refreshed, error = await get_or_fetch_session_source_artifact(**kwargs)
    assert error is None
    assert refreshed == first[0]
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_blocked_domain_is_skipped_before_fetch(monkeypatch):
    calls = {"n": 0}
    url = "https://www.youtube.com/watch?v=abc"

    async def _blocked_fetch(url, **kwargs):
        calls["n"] += 1
        return _fetch_result(url, status=403, error="blocked domain"), None

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _blocked_fetch)
    kwargs = dict(
        url=url,
        wait_for=None,
        vision_model=None,
        exclude_domains=frozenset({"youtube.com"}),
        max_pdf_pages=50,
    )
    first = await get_or_fetch_session_source_artifact(**kwargs)
    second = await get_or_fetch_session_source_artifact(**kwargs)

    assert first == (None, "skipped: blocked domain")
    assert second == first
    assert calls["n"] == 0

    calls["n"] = 0
    other = "https://example.org/down"

    async def _failing_fetch(url, **kwargs):
        calls["n"] += 1
        return _fetch_result(url, status=503, error="connection timed out"), None

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _failing_fetch)
    fail_kwargs = dict(kwargs, url=other)
    first_fail = await get_or_fetch_session_source_artifact(**fail_kwargs)
    second_fail = await get_or_fetch_session_source_artifact(**fail_kwargs)

    assert first_fail[0] is None
    assert first_fail[1] is not None
    assert "connection timed out" in first_fail[1]
    assert second_fail == first_fail
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_fetch_error_does_not_abort_caller_transaction(monkeypatch, tmp_path):
    """A failed URL fetch or PDF parse must not discard the caller's persisted result."""
    from prefect import task
    from prefect.cache_policies import INPUTS

    calls = {"fetch": 0, "pdf": 0}
    url = "https://example.org/caller-transaction"

    async def _failing_fetch(url, **kwargs):
        calls["fetch"] += 1
        return _fetch_result(url, status=503, error="connection timed out"), None

    async def _failing_pdf(*args, **kwargs):
        calls["pdf"] += 1
        raise RuntimeError("pdf parse failed")

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _failing_fetch)
    monkeypatch.setattr(document_module, "_convert_pdf_bytes", _failing_pdf)

    @task(
        name="caller-evidence-collection",
        persist_result=True,
        result_storage=tmp_path / "caller-results",
        cache_policy=INPUTS.configure(key_storage=tmp_path / "caller-keys"),
    )
    async def collect(marker: str):
        _artifact, error = await get_or_fetch_session_source_artifact(
            url=url,
            wait_for=None,
            vision_model=None,
            exclude_domains=None,
            max_pdf_pages=5,
        )
        try:
            await _convert_pdf_to_markdown(b"%PDF-1.7 caller", "https://example.org/caller.pdf", 1)
            pdf_error = None
        except Exception as exc:
            pdf_error = str(exc)
        return {"marker": marker, "error": error, "pdf_error": pdf_error}

    first = await collect("kept")
    second = await collect("kept")

    assert first["marker"] == "kept"
    assert first["error"] is not None
    assert "connection timed out" in first["error"]
    assert first["pdf_error"] is not None
    assert "pdf parse failed" in first["pdf_error"]
    assert second == first
    assert calls == {"fetch": 1, "pdf": 1}


@pytest.mark.asyncio
async def test_caller_storage_is_used_for_url_fetches(monkeypatch, tmp_path):
    url = "https://example.org/stored"

    async def _fake_fetch(url, **kwargs):
        return FetchResult(
            url=url,
            status=200,
            content_type="text/html",
            content_disposition="",
            html_content="<html></html>",
            body=None,
            headers={},
            used_browser=False,
        ), _parse_result(url, "Stored content")

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _fake_fetch)
    storage = tmp_path / "caller-bucket"
    with use_result_cache(storage):
        artifact, error = await get_or_fetch_session_source_artifact(
            url=url,
            wait_for=None,
            vision_model=None,
            exclude_domains=None,
            max_pdf_pages=10,
        )
    assert error is None
    assert artifact.text_content == "Stored content"
    assert any(path.is_file() for path in storage.rglob("*"))


@pytest.mark.asyncio
async def test_filesystem_block_can_be_cache_storage(monkeypatch, tmp_path):
    from prefect.filesystems import LocalFileSystem

    url = "https://example.org/block"

    async def _fake_fetch(url, **kwargs):
        return FetchResult(
            url=url,
            status=200,
            content_type="text/html",
            content_disposition="",
            html_content="<html></html>",
            body=None,
            headers={},
            used_browser=False,
        ), _parse_result(url, "Block content")

    monkeypatch.setattr("web_scout.scraping.fetch_and_parse_url", _fake_fetch)
    storage = LocalFileSystem(basepath=str(tmp_path / "block"))
    with use_result_cache(storage):
        artifact, error = await get_or_fetch_session_source_artifact(
            url=url,
            wait_for=None,
            vision_model=None,
            exclude_domains=frozenset({"skip.example"}),
            max_pdf_pages=10,
        )
    assert error is None
    assert artifact is not None
    assert artifact.text_content == "Block content"


@pytest.mark.asyncio
async def test_pdf_cache_refreshes_after_converter_upgrade(monkeypatch):
    calls = {"n": 0}
    layout = PdfDocumentLayout(document_title="Report")

    async def _fake_convert(pdf_bytes, max_pages, vision_model, filename):
        calls["n"] += 1
        return f"conversion {calls['n']}", layout

    monkeypatch.setattr(document_module, "_convert_pdf_bytes", _fake_convert)
    pdf = b"%PDF-1.7 converter-upgrade"
    url = "https://example.org/report.pdf"

    monkeypatch.setattr(result_cache, "pdf_converter_version", lambda: "0.2.2")
    assert await _convert_pdf_to_markdown(pdf, url, 5) == ("conversion 1", layout)
    assert await _convert_pdf_to_markdown(pdf, url, 5) == ("conversion 1", layout)
    assert calls["n"] == 1

    monkeypatch.setattr(result_cache, "pdf_converter_version", lambda: "0.2.3")
    assert await _convert_pdf_to_markdown(pdf, url, 5) == ("conversion 2", layout)
    assert await _convert_pdf_to_markdown(pdf, url, 5) == ("conversion 2", layout)
    assert calls["n"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["upgrade.pdf", "download"])
async def test_pdf_pages_reconverts_research_download_offline(monkeypatch, path):
    fetches = []
    conversions = []
    url = f"https://example.org/{path}"
    version = "0.2.2"
    online = True

    async def fetch(self, url, context):
        assert online, "tried to download an already cached PDF"
        fetches.append(context.wait_for)
        await asyncio.sleep(0.01)
        return FetchResult(
            url="https://files.example.org/resolved.pdf",
            status=200,
            content_type="application/octet-stream",
            content_disposition="",
            html_content=None,
            body=b"\xef\xbb\xbf%PDF-1.7 data",
            headers={},
            used_browser=False,
        )

    async def convert(pdf_bytes, max_pages, vision_model, filename):
        conversions.append((version, max_pages, vision_model))
        assert pdf_bytes == b"%PDF-1.7 data"
        assert filename == "resolved.pdf"
        text = f"Conversion {version}. " + "This document contains readable source text. " * 12
        markdown = f"========== page 1 start ==========\n{text}\n========== page 1 end =========="
        return markdown, PdfDocumentLayout(document_title="Report")

    monkeypatch.setattr(ScraplingFetcher, "fetch", fetch)
    monkeypatch.setattr(result_cache, "pdf_converter_version", lambda: version)
    monkeypatch.setattr(document_module, "_convert_pdf_bytes", convert)
    kwargs = dict(url=url, wait_for="#document", vision_model=None, exclude_domains=None, max_pdf_pages=50)
    first, second = await asyncio.gather(
        get_or_fetch_session_source_artifact(**kwargs), get_or_fetch_session_source_artifact(**kwargs)
    )
    assert first == second and first[1] is None
    assert fetches == ["#document"] and conversions == [("0.2.2", 50, None)]

    version = "0.2.3"
    online = False
    upgraded = await get_pdf_pages(url, wait_for="#document", max_pdf_pages=12)
    assert upgraded is not None and upgraded.pages[1].startswith("Conversion 0.2.3")
    assert conversions[-1] == ("0.2.3", 12, None)
    assert await get_pdf_pages(url, wait_for="#document", exclude_domains=["example.org"]) is None
    await get_pdf_pages(url, wait_for="#document", max_pdf_pages=12, refresh_pdf_cache=True)
    assert conversions.count(("0.2.3", 12, None)) == 2

    online = True
    await get_pdf_pages(url, wait_for="#other", max_pdf_pages=12)
    await get_pdf_pages(url, wait_for="#document", max_pdf_pages=12, refresh_url_cache=True)
    assert fetches == ["#document", "#other", "#document"]
    await asyncio.gather(
        get_pdf_pages(url, wait_for="#concurrent", vision_model="one"),
        get_pdf_pages(url, wait_for="#concurrent", vision_model="two"),
    )
    assert fetches.count("#concurrent") == 1


async def test_pdf_conversion_failure_keeps_download(monkeypatch):
    downloads = 0
    attempts = 0

    async def fetch(self, url, context):
        nonlocal downloads
        downloads += 1
        return FetchResult(
            url=url, status=200, content_type="application/pdf", content_disposition="",
            html_content=None, body=b"%PDF-1.7 data", headers={}, used_browser=False,
        )

    async def convert(*args):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("converter unavailable")
        return "Readable report text. " * 25, PdfDocumentLayout(document_title="Report")

    monkeypatch.setattr(ScraplingFetcher, "fetch", fetch)
    monkeypatch.setattr(document_module, "_convert_pdf_bytes", convert)
    kwargs = dict(
        url="https://example.org/retry.pdf", wait_for=None, vision_model=None, exclude_domains=None, max_pdf_pages=5
    )
    assert await get_or_fetch_session_source_artifact(**kwargs) == (None, "converter unavailable")
    artifact, error = await get_or_fetch_session_source_artifact(**kwargs)
    assert error is None and artifact is not None and artifact.text_content.startswith("Readable")
    assert downloads == 1 and attempts == 2


def test_pdf_converter_version_reads_installed_metadata(monkeypatch):
    from importlib import metadata

    result_cache.pdf_converter_version.cache_clear()
    monkeypatch.setattr(metadata, "version", lambda name: "9.9.9" if name == "pdf-extractor-ai" else "")
    assert result_cache.pdf_converter_version() == "9.9.9"

    def _missing(name):
        raise metadata.PackageNotFoundError(name)

    result_cache.pdf_converter_version.cache_clear()
    monkeypatch.setattr(metadata, "version", _missing)
    assert result_cache.pdf_converter_version() == "unknown"
    result_cache.pdf_converter_version.cache_clear()


@pytest.mark.asyncio
async def test_pdf_cache_works_inside_json_serialized_caller_task(monkeypatch, tmp_path):
    from prefect import task as prefect_task
    from prefect.cache_policies import INPUTS

    downloads = 0
    conversions = 0

    async def fetch(self, url, context):
        nonlocal downloads
        downloads += 1
        return FetchResult(
            url=url,
            status=200,
            content_type="application/pdf",
            content_disposition="",
            html_content=None,
            body=b"%PDF-1.7 json-caller-bytes",
            headers={},
            used_browser=False,
        )

    async def convert(*args):
        nonlocal conversions
        conversions += 1
        return "Readable report text. " * 25, PdfDocumentLayout(document_title="Report")

    monkeypatch.setattr(ScraplingFetcher, "fetch", fetch)
    monkeypatch.setattr(document_module, "_convert_pdf_bytes", convert)

    @prefect_task(
        persist_result=True,
        result_serializer="json",
        result_storage=tmp_path / "caller-results",
        cache_policy=INPUTS.configure(key_storage=tmp_path / "caller-keys"),
    )
    async def caller_task(run_id: str) -> str:
        artifact, error = await get_or_fetch_session_source_artifact(
            url="https://example.org/json-caller.pdf",
            wait_for=None,
            vision_model=None,
            exclude_domains=None,
            max_pdf_pages=5,
        )
        assert error is None
        assert artifact is not None
        assert artifact.text_content.startswith("Readable")
        return f"ok:{run_id}"

    assert await caller_task("first") == "ok:first"
    assert await caller_task("second") == "ok:second"
    assert downloads == 1
    assert conversions == 1
