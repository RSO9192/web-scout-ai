"""Tests for the eval fetch, judge, and metrics helpers."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.metrics import (  # noqa: E402
    markdown_link_urls,
    normalize_url,
    record_error,
    record_openai_response,
    record_web_scout,
)


def test_normalize_url_strips_only_tracking_params_and_trailing_slash():
    assert normalize_url("https://a.org/x/?utm_source=openai") == "https://a.org/x"
    assert normalize_url("https://a.org/p?id=3&utm_medium=x") == "https://a.org/p?id=3"
    assert normalize_url("  ") == ""
    assert normalize_url(None) == ""


def test_markdown_link_urls_keeps_parentheses_and_dedupes():
    text = (
        "See [Petén](https://en.wikipedia.org/wiki/Pet%C3%A9n_(department)). "
        "Also [gov.br](https://www.gov.br/inpe/x/?utm_source=openai) and [again](https://www.gov.br/inpe/x)."
    )
    assert markdown_link_urls(text) == [
        "https://en.wikipedia.org/wiki/Pet%C3%A9n_(department)",
        "https://www.gov.br/inpe/x",
    ]


def test_record_web_scout_keeps_cited_urls_and_queries_only():
    result = {
        "synthesis": "Maya [CONAP](https://conap.gob.gt/sigap).",
        "scraped": [{"url": "https://conap.gob.gt/sigap", "title": "SIGAP", "content": "x"}],
        "bot_detected": [{"url": "https://b.org", "content": "Cloudflare"}],
        "queries": [{"query": "q", "language_code": "es"}],
    }

    record = record_web_scout(result)

    assert record["answer"] == "Maya [CONAP](https://conap.gob.gt/sigap)."
    assert record["cited_urls"] == ["https://conap.gob.gt/sigap"]
    assert set(record["extras"]) == {"queries"}
    assert record["extras"]["queries"][0]["language_code"] == "es"
    assert record["error"] is None


def _openai_payload(text: str, annotations: list[dict]) -> dict:
    return {
        "output": [
            {
                "type": "web_search_call",
                "action": {
                    "type": "search",
                    "sources": [
                        {"type": "url", "url": "https://www.iucn.org/hotspots"},
                        {"type": "oai-weather", "name": "weather"},
                    ],
                },
            },
            {"type": "web_search_call", "action": {"type": "open_page", "url": "https://conap.gob.gt/sigap"}},
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": annotations}],
            },
        ]
    }


def test_record_openai_uses_answer_links_and_keeps_consulted():
    text = "CONAP lists the Maya Biosphere. ([conap](https://conap.gob.gt/sigap/?utm_source=openai))"
    payload = _openai_payload(
        text, [{"type": "url_citation", "url": "https://conap.gob.gt/sigap/?utm_source=openai", "title": "SIGAP"}]
    )

    record = record_openai_response(payload)

    assert record["answer"] == text
    assert record["cited_urls"] == ["https://conap.gob.gt/sigap"]
    assert "https://www.iucn.org/hotspots" in record["extras"]["consulted_urls"]
    assert record["extras"]["open_page_urls"] == ["https://conap.gob.gt/sigap"]
    assert record["error"] is None


def test_record_openai_appends_annotation_urls_missing_from_links():
    payload = _openai_payload("Plain text.", [{"type": "url_citation", "url": "https://a.example/"}])

    assert record_openai_response(payload)["cited_urls"] == ["https://a.example"]


def test_record_empty_answer_is_error():
    assert record_web_scout({"synthesis": ""})["error"]
    assert record_openai_response({"output": []})["error"]
    assert record_error("boom") == {"answer": "", "cited_urls": [], "extras": {}, "error": "boom"}


def test_is_pdf_by_magic_bytes():
    from eval.fetch import is_pdf

    assert is_pdf(b"%PDF-1.7 ...", "application/octet-stream")
    assert is_pdf(b"", "application/pdf")
    assert not is_pdf(b"<html>", "text/html")


def test_html_to_text_drops_scripts_and_navigation():
    from eval.fetch import html_to_text

    text = html_to_text(
        "<html><body><nav>Menu</nav><script>var x=1;</script><h1>Zona inti</h1>"
        "<p>No-take zone.</p><footer>Copyright</footer></body></html>"
    )
    assert "Zona inti" in text and "No-take zone." in text
    assert "Menu" not in text and "var x" not in text and "Copyright" not in text


def test_fetch_page_caches_and_does_not_refetch(tmp_path):
    import httpx

    from eval.fetch import fetch_page

    calls = []
    body = "<html><body><h1>Zona inti</h1><p>" + "No-take zone for all fishing gear. " * 10 + "</p></body></html>"

    def handler(request):
        calls.append(request.url)
        return httpx.Response(200, headers={"content-type": "text/html"}, text=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    first = fetch_page("https://kkprajaampat.id/x/?utm_source=openai", tmp_path, client=client)
    second = fetch_page("https://kkprajaampat.id/x", tmp_path, client=client)

    assert first["ok"] and "No-take zone" in first["text"]
    assert first["url"] == "https://kkprajaampat.id/x" and first["fetched_at"]
    assert second == first and len(calls) == 1


def test_fetch_page_marks_403_and_short_text_as_unfetchable(tmp_path, monkeypatch):
    import httpx

    import eval.fetch as fetch
    from eval.fetch import fetch_page

    monkeypatch.setattr(fetch, "render_text", lambda url: "")

    blocked = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, text="blocked")))
    page = fetch_page("https://x.org", tmp_path, client=blocked)
    assert page["ok"] is False and "403" in page["error"]

    shell = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers={"content-type": "text/html"}, text="<p>Loading…</p>")
        )
    )
    page = fetch_page("https://y.org", tmp_path, client=shell)
    assert page["ok"] is False and page["error"]


def test_fetch_page_renders_javascript_shell_in_browser(tmp_path, monkeypatch):
    import httpx

    import eval.fetch as fetch

    rendered = []
    monkeypatch.setattr(fetch, "render_text", lambda url: rendered.append(url) or "Taxas de desmatamento " * 20)
    shell = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers={"content-type": "text/html"}, text="<app-root></app-root>")
        )
    )
    page = fetch.fetch_page("https://terrabrasilis.dpi.inpe.br/app/dashboard", tmp_path, client=shell)
    assert page["ok"] and page["text"].startswith("Taxas de desmatamento")
    assert rendered == ["https://terrabrasilis.dpi.inpe.br/app/dashboard"]


def test_fetch_page_routes_octet_stream_pdf_to_pdf_converter(tmp_path, monkeypatch):
    import httpx

    import eval.fetch as fetch

    monkeypatch.setattr(fetch, "pdf_to_text", lambda content: "Peraturan zonasi " * 30)
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=b"%PDF-1.4 x")
        )
    )
    page = fetch.fetch_page("https://jdih.kkp.go.id/download?id=7", tmp_path, client=client)
    assert page["ok"] and page["text"].startswith("Peraturan zonasi")


TODAY = "2026-10-26"


def _fake_complete(*, check_indices=None, pair_winners=None, captured=None):
    """Stand-in for eval.judge._complete returning schema instances keyed on schema type."""
    import re

    from eval import judge

    pair_winners = list(pair_winners or [])

    def complete(system, user, schema):
        if captured is not None:
            captured.append(user)
        if schema is judge.ExtractedClaims:
            return judge.ExtractedClaims(
                claims=[
                    judge.ExtractedClaim(claim="c1", urls=["https://a.org/"]),
                    judge.ExtractedClaim(claim="c2", urls=["https://b.org"]),
                    judge.ExtractedClaim(claim="c3", urls=[]),
                    judge.ExtractedClaim(claim="c4", urls=["https://not-cited.org"]),
                    judge.ExtractedClaim(claim="c5", urls=["https://b.org", "https://a.org"]),
                ]
            )
        if schema is judge.ClaimChecks:
            claims_part, page_text = user.split("Page text:")
            numbered = [(int(n), text) for n, text in re.findall(r"^(\d+)\. (.*)$", claims_part, flags=re.M)]
            return judge.ClaimChecks(
                checks=[
                    judge.ClaimCheck(
                        index=n,
                        verdict="supported" if text in page_text else "not_supported",
                        reason="on page",
                        url="https://a.org" if text in page_text else "",
                    )
                    for n, text in numbered
                    if check_indices is None or n in check_indices
                ]
            )
        if schema is judge.ScoreReason:
            return judge.ScoreReason(score=4, reason="Names the reserves.")
        if schema is judge.PairVerdict:
            return judge.PairVerdict(winner=pair_winners.pop(0), reason="More specific.")
        raise AssertionError(schema)

    return complete


def _fake_pages(url):
    if url == "https://a.org":
        return {"url": url, "ok": True, "text": "c1 and c5 are on this page.", "error": ""}
    return {"url": url, "ok": False, "text": "", "error": "HTTP 403"}


_RECORD = {"answer": "x", "cited_urls": ["https://a.org", "https://b.org"], "error": None}


def test_judge_record_assigns_code_verdicts(monkeypatch):
    from eval import judge

    monkeypatch.setattr(judge, "_complete", _fake_complete())

    judgment = judge.judge_record(query="q", record=_RECORD, today=TODAY, get_page=_fake_pages)

    verdicts = {claim["claim"]: claim["verdict"] for claim in judgment["claims"]}
    assert verdicts == {"c1": "supported", "c2": "unfetchable", "c3": "uncited", "c4": "uncited", "c5": "supported"}
    c5 = next(claim for claim in judgment["claims"] if claim["claim"] == "c5")
    assert c5["checked_url"] == "https://a.org"
    assert judgment["completeness"] == {"score": 4, "reason": "Names the reserves."}


def test_judge_record_marks_missing_verdicts_as_judge_error(monkeypatch):
    from eval import judge

    monkeypatch.setattr(judge, "_complete", _fake_complete(check_indices=[1]))

    judgment = judge.judge_record(query="q", record=_RECORD, today=TODAY, get_page=_fake_pages)

    verdicts = {claim["claim"]: claim["verdict"] for claim in judgment["claims"]}
    assert verdicts["c1"] == "supported"
    assert verdicts["c5"] == "judge_error"


def test_every_prompt_carries_today(monkeypatch):
    from eval import judge

    captured = []
    monkeypatch.setattr(judge, "_complete", _fake_complete(pair_winners=["A", "B"], captured=captured))

    judge.judge_record(query="q", record=_RECORD, today=TODAY, get_page=_fake_pages)
    judge.judge_pair(query="q", answer="x", baseline_answer="y", today=TODAY)

    assert captured and all(user.startswith(f"Today's date: {TODAY}.") for user in captured)


def test_judge_pair_needs_agreement_across_swapped_order(monkeypatch):
    from eval import judge

    monkeypatch.setattr(judge, "_complete", _fake_complete(pair_winners=["A", "A"]))
    assert judge.judge_pair(query="q", answer="x", baseline_answer="y", today=TODAY)[0] == "tie"

    monkeypatch.setattr(judge, "_complete", _fake_complete(pair_winners=["A", "B"]))
    winner, reasons = judge.judge_pair(query="q", answer="x", baseline_answer="y", today=TODAY)
    assert winner == "system" and len(reasons) == 2

    monkeypatch.setattr(judge, "_complete", _fake_complete(pair_winners=["B", "A"]))
    assert judge.judge_pair(query="q", answer="x", baseline_answer="y", today=TODAY)[0] == "baseline"


def test_select_passages_keeps_short_text_and_trims_long_text():
    from eval.judge import select_passages

    assert select_passages("short", ["anything"]) == "short"
    long_text = ("filler " * 20_000) + "Apuí 1,230 km² deforestation" + (" filler" * 20_000)
    picked = select_passages(long_text, ["Apuí deforestation 1,230 km²"], limit=3_000)
    assert "Apuí 1,230 km²" in picked and len(picked) <= 3_000


def test_fetch_page_rejects_non_text_content(tmp_path):
    import httpx

    from eval.fetch import fetch_page

    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"\xff\xd8\xff" * 500)
        )
    )
    page = fetch_page("https://theseapeople.org/zonation.jpg", tmp_path, client=client)
    assert page["ok"] is False and "image/jpeg" in page["error"]


def test_judge_record_treats_unreadable_page_as_unfetchable(monkeypatch):
    from eval import judge

    fake = _fake_complete()

    def complete(system, user, schema):
        if schema is judge.ClaimChecks:
            return judge.ClaimChecks(
                checks=[
                    judge.ClaimCheck(index=1, verdict="unreadable", reason="Garbled OCR."),
                    judge.ClaimCheck(index=2, verdict="supported", reason="on page"),
                ]
            )
        return fake(system, user, schema)

    monkeypatch.setattr(judge, "_complete", complete)

    judgment = judge.judge_record(query="q", record=_RECORD, today=TODAY, get_page=_fake_pages)

    c1 = next(claim for claim in judgment["claims"] if claim["claim"] == "c1")
    assert c1["verdict"] == "unfetchable" and c1["reason"] == "Garbled OCR."


def test_select_passages_default_keeps_a_long_non_english_document_whole():
    from eval.judge import select_passages

    # A 179-page Indonesian zoning plan: English claims share no words with it,
    # so trimming by word overlap would drop the table that supports them.
    document = "| 26 | Bubu tradisional (Catatan: Dengan Kuota) | X | Dengan Izin* |\n" * 11_000
    assert len(document) > 700_000
    assert select_passages(document, ["Traditional bubu traps require permission"]) == document


def test_judge_record_supports_claims_found_on_another_cited_page(monkeypatch):
    import re

    from eval import judge

    def complete(system, user, schema):
        if schema is judge.ExtractedClaims:
            return judge.ExtractedClaims(
                claims=[
                    judge.ExtractedClaim(claim="no-go zone", urls=["https://a.org"]),
                    judge.ExtractedClaim(claim="absent everywhere", urls=["https://a.org"]),
                ]
            )
        if schema is judge.ClaimChecks:
            assert "Page https://a.org:\nA page" in user and "Page https://d.org:\nD page" in user
            numbered = re.findall(r"^(\d+)\. (.*)$", user, flags=re.M)
            return judge.ClaimChecks(
                checks=[
                    judge.ClaimCheck(
                        index=int(n),
                        verdict="supported" if text == "no-go zone" else "not_supported",
                        reason="",
                        url="https://d.org" if text == "no-go zone" else "",
                    )
                    for n, text in numbered
                ]
            )
        return judge.ScoreReason(score=3, reason="")

    pages = {
        "https://a.org": {"ok": True, "text": "A page"},
        "https://d.org": {"ok": True, "text": "D page"},
    }
    monkeypatch.setattr(judge, "_complete", complete)
    record = {"answer": "x", "cited_urls": ["https://a.org", "https://d.org"], "error": None}

    judgment = judge.judge_record(query="q", record=record, today=TODAY, get_page=pages.__getitem__)

    by_claim = {claim["claim"]: claim for claim in judgment["claims"]}
    assert by_claim["no-go zone"]["verdict"] == "supported"
    assert by_claim["no-go zone"]["checked_url"] == "https://d.org"
    assert by_claim["absent everywhere"]["verdict"] == "not_supported"


# --- Final review fixes ---


def test_normalize_url_leaves_other_query_bytes_untouched():
    assert normalize_url("https://x.gov/d?MjAyNA==") == "https://x.gov/d?MjAyNA=="
    assert normalize_url("https://x.gov/d?q=a%20b&path=x/y") == "https://x.gov/d?q=a%20b&path=x/y"
    assert normalize_url("https://x.gov/d?flag") == "https://x.gov/d?flag"
    assert normalize_url("https://x.gov/d?a=1;b=2") == "https://x.gov/d?a=1;b=2"
    assert normalize_url("https://x.gov/d?id=7&utm_source=openai&x=1") == "https://x.gov/d?id=7&x=1"


def test_record_openai_joins_every_text_part():
    payload = {
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "First part.", "annotations": []}]},
            {"type": "message", "content": [{"type": "output_text", "text": "Second part.", "annotations": []}]},
        ]
    }
    answer = record_openai_response(payload)["answer"]
    assert "First part." in answer and "Second part." in answer


def test_blind_judges_never_see_tracking_params(monkeypatch):
    from eval import judge

    captured = []
    monkeypatch.setattr(judge, "_complete", _fake_complete(pair_winners=["A", "B"], captured=captured))
    answer = "Maya ([conap.gob.gt](https://conap.gob.gt/sigap/?utm_source=openai))"
    record = {"answer": answer, "cited_urls": ["https://conap.gob.gt/sigap"], "error": None}

    judge.judge_record(query="q", record=record, today=TODAY, get_page=_fake_pages)
    judge.judge_pair(query="q", answer=answer, baseline_answer="y", today=TODAY)

    assert captured and not any("utm_source" in user for user in captured)


def test_judge_record_keeps_completeness_when_the_check_call_fails(monkeypatch):
    from eval import judge

    def complete(system, user, schema):
        if schema is judge.ExtractedClaims:
            return judge.ExtractedClaims(claims=[judge.ExtractedClaim(claim="on a", urls=["https://a.org"])])
        if schema is judge.ClaimChecks:
            raise RuntimeError("context length exceeded")
        return judge.ScoreReason(score=3, reason="")

    monkeypatch.setattr(judge, "_complete", complete)
    record = {"answer": "x", "cited_urls": ["https://a.org"], "error": None}

    judgment = judge.judge_record(
        query="q", record=record, today=TODAY, get_page=lambda url: {"ok": True, "text": "A page"}
    )

    assert judgment["claims"][0]["verdict"] == "judge_error"
    assert "context length exceeded" in judgment["claims"][0]["reason"]
    assert judgment["completeness"]["score"] == 3


def test_check_instructions_treat_walls_and_shells_as_unreadable():
    from eval.judge import CHECK_INSTRUCTIONS

    unreadable = next(line for line in CHECK_INSTRUCTIONS.splitlines() if line.startswith("unreadable:"))
    assert "bot" in unreadable and "consent" in unreadable and "login" in unreadable
    assert "main content" in unreadable


def test_fetch_page_does_not_cache_transient_failures(tmp_path):
    import httpx

    from eval.fetch import fetch_page

    statuses = [503, 200]
    body = "<p>" + "Anchoveta quota for the first season. " * 10 + "</p>"

    def handler(request):
        status = statuses.pop(0)
        return httpx.Response(status, headers={"content-type": "text/html"}, text=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert fetch_page("https://produce.gob.pe/x", tmp_path, client=client)["ok"] is False
    assert fetch_page("https://produce.gob.pe/x", tmp_path, client=client)["ok"] is True

    def raise_timeout(request):
        raise httpx.ConnectTimeout("timed out")

    timeouts = httpx.Client(transport=httpx.MockTransport(raise_timeout))
    fetch_page("https://slow.gov/x", tmp_path, client=timeouts)
    assert not list(tmp_path.glob("*.json")) or all(
        "slow.gov" not in path.read_text() for path in tmp_path.glob("*.json")
    )


def test_fetch_page_caches_permanent_failures(tmp_path):
    import httpx

    from eval.fetch import fetch_page

    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404, text="missing")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetch_page("https://gone.org", tmp_path, client=client)
    fetch_page("https://gone.org", tmp_path, client=client)
    assert len(calls) == 1


def test_prompts_keep_collective_statements_collective():
    from eval.judge import CHECK_INSTRUCTIONS, EXTRACT_INSTRUCTIONS

    # "X, Y and Z protect mangroves and support tapirs" must not become "each of X, Y, Z supports tapirs".
    assert "collective" in EXTRACT_INSTRUCTIONS.lower()
    assert "as a whole" in CHECK_INSTRUCTIONS.lower()


def test_check_instructions_accept_direct_inference_but_not_outside_knowledge():
    from eval.judge import CHECK_INSTRUCTIONS

    supported = next(line for line in CHECK_INSTRUCTIONS.splitlines() if line.startswith("supported:"))
    assert "follows directly" in supported
    assert "own knowledge" in CHECK_INSTRUCTIONS
