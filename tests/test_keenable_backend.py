"""Tests for KeenableBackend: backend selection, request shape and result parsing."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from web_scout._pipeline_flow import _build_search_backend
from web_scout.search_backends import KeenableBackend, SerperBackend


def _client_returning(json_data: dict, status_code: int = 200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = {}
    resp.content = b"{}"
    resp.json = MagicMock(return_value=json_data)
    resp.raise_for_status = MagicMock()
    client = AsyncMock()
    client.post = AsyncMock(return_value=resp)
    return client


def test_selection_requires_key(monkeypatch):
    monkeypatch.delenv("KEENABLE_API_KEY", raising=False)
    with pytest.raises(ValueError, match="KEENABLE_API_KEY"):
        _build_search_backend("keenable")


def test_selection_with_key_and_serper_stays_default(monkeypatch):
    monkeypatch.setenv("KEENABLE_API_KEY", "k-test")
    monkeypatch.setenv("SERPER_API_KEY", "s-test")
    assert isinstance(_build_search_backend("keenable"), KeenableBackend)
    assert isinstance(_build_search_backend("serper"), SerperBackend)


@pytest.mark.asyncio
async def test_request_shape_and_result_mapping():
    client = _client_returning(
        {
            "query": "fish production",
            "mode": "pro",
            "results": [
                {"title": "FAO yearbook", "url": "https://fao.org/yearbook", "snippet": " Catch data. "},
                {"title": None, "url": "https://worldbank.org/fish"},
                {"title": "No URL", "url": ""},
                {"title": "Extra", "url": "https://example.org/extra", "snippet": "x"},
            ],
        }
    )
    backend = KeenableBackend(api_key="k-test")

    with patch("web_scout.scraping._resources.search_client", return_value=client):
        response = await backend.search("fish production", max_results=2, country_code="BO", language_code="es")

    args, kwargs = client.post.call_args
    assert args[0] == "https://api.keenable.ai/v1/search"
    assert kwargs["headers"]["X-API-Key"] == "k-test"
    assert kwargs["json"] == {"query": "fish production", "max_results": 2, "snippet_max_length": 1000}
    assert [(r.title, r.url, r.snippet) for r in response.results] == [
        ("FAO yearbook", "https://fao.org/yearbook", "Catch data."),
        ("Untitled", "https://worldbank.org/fish", ""),
    ]
    assert (response.query, response.country_code, response.language_code) == ("fish production", "BO", "es")


@pytest.mark.asyncio
async def test_domain_filters():
    backend = KeenableBackend(api_key="k-test")

    client = _client_returning({"results": []})
    with patch("web_scout.scraping._resources.search_client", return_value=client):
        await backend.search("fish production", include_domains=["fao.org"], exclude_domains=["reddit.com"])
    sent = client.post.call_args.kwargs["json"]
    assert sent["query"] == "fish production"
    assert sent["site"] == "fao.org"
    assert sent["exclude_domains"] == ["reddit.com"]

    client = _client_returning({"results": []})
    with patch("web_scout.scraping._resources.search_client", return_value=client):
        await backend.search("fish production", include_domains=["fao.org", "worldbank.org"])
    sent = client.post.call_args.kwargs["json"]
    assert sent["query"] == "(site:fao.org OR site:worldbank.org) fish production"
    assert "site" not in sent and "exclude_domains" not in sent


@pytest.mark.asyncio
async def test_max_results_bounds():
    backend = KeenableBackend(api_key="k-test")
    client = _client_returning({"results": []})
    with patch("web_scout.scraping._resources.search_client", return_value=client):
        assert (await backend.search("fish production", max_results=0)).results == []
        client.post.assert_not_called()
        await backend.search("fish production", max_results=80)
    assert client.post.call_args.kwargs["json"]["max_results"] == 50
