# web-scout-ai

![web-scout-ai logo](https://raw.githubusercontent.com/RSO9192/web-scout-ai/main/assets/web-scout-logo.svg)

[![PyPI Version](https://img.shields.io/pypi/v/web-scout-ai)](https://pypi.org/project/web-scout-ai/)
[![Downloads](https://static.pepy.tech/badge/web-scout-ai/month)](https://pepy.tech/project/web-scout-ai)
[![Python Versions](https://img.shields.io/pypi/pyversions/web-scout-ai)](https://pypi.org/project/web-scout-ai/)
[![License](https://img.shields.io/github/license/RSO9192/web-scout-ai)](https://github.com/RSO9192/web-scout-ai/blob/main/LICENSE)

**The web research tool for your agent: cited answers, with the evidence behind every claim.**

Give your agent one tool call. `web-scout-ai` searches the web, reads the pages and documents it finds, follows up when evidence is incomplete, and returns a cited answer together with what it extracted from each source and an account of every URL it could not read.

**On document-heavy research questions, 91% of Web Scout's claims were backed by a page it cites, against 78% for OpenAI web search, with a third fewer unsupported claims per answer** ([evaluation](#evaluation)).

```python
from agents import Agent, Runner, function_tool
from web_scout import run_web_research
from web_scout.utils import get_model


@function_tool
async def web_research(question: str) -> str:
    """Research a question on the web and return an answer with inline citations."""
    result = await run_web_research(question)
    return result.synthesis


agent = Agent(
    name="Analyst",
    model=get_model("bedrock_mantle/openai.gpt-6-luna"),
    instructions="Use web_research whenever you need facts from web sources.",
    tools=[web_research],
)
result = await Runner.run(agent, "Indonesia biodiversity hotspots: current status and recent trend")
print(result.final_output)
```

The example uses the [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/), which `web-scout-ai` already depends on. `Agent` needs a `model`: `get_model()` turns a [LiteLLM](https://docs.litellm.ai/docs/providers) id into one, including the default `bedrock_mantle/openai.gpt-6-luna`. A native OpenAI model name such as `"gpt-5.4"` can be passed as a string instead. `run_web_research()` is a plain async function, so it wraps the same way as a tool in LangChain, pydantic-ai or any other framework.

<details>
<summary><strong>Example output</strong> (excerpt)</summary>

Query: `Indonesia biodiversity hotspots current status and recent trend`

> Indonesia’s two recognized biodiversity hotspots are Sundaland and Wallacea
> [Threatened Biodiversity Hotspots in
> Indonesia](https://www.kew.org/science/our-science/projects/indonesia-biodiversity-hotspot-old).
> The clearest recent national-level indicator—not a hotspot-by-hotspot
> measure—is the Red List Index: it fell from 0.77 in 2018 to 0.75 in 2024;
> Indonesia’s 2025–2029 strategic plan sets a target of 0.76 by 2029 [Deputy
> Minister: Biodiversity Status Documents Become a Compass for Indonesia’s
> Conservation
> Policy](https://www.kehutanan.go.id/pers/wamenhut-dokumen-status-keanekaragaman-hayati-jadi-kompas-kebijakan-konservasi-indonesia).
> The index is described as an aggregate indicator of species extinction risk
> [Deputy Minister: Biodiversity Status Documents Become a Compass for
> Indonesia’s Conservation
> Policy](https://www.kehutanan.go.id/pers/wamenhut-dokumen-status-keanekaragaman-hayati-jadi-kompas-kebijakan-konservasi-indonesia).
>
> For Wallacea, the available detailed profile is dated: its latest
> biodiversity-status data were compiled through November 1, 2013. It recorded
> 560 globally threatened species—308 terrestrial or freshwater and 252
> marine—including 35 critically endangered, 108 endangered, and 417 vulnerable
> species [Wallacea Biodiversity Hotspot, pp. 5, 9–10,
> 20](https://www.cepf.net/resources/calls-for-proposals/ecosystem-profile-technical-summary-1).
> Forest cover was reported as 17.7 million hectares, about half of Wallacea’s
> land area, in 2011 [Wallacea Biodiversity Hotspot, pp. 5, 9–10,
> 20](https://www.cepf.net/resources/calls-for-proposals/ecosystem-profile-technical-summary-1).
> For 2000–2011, annual deforestation rates in Key Biodiversity Areas were 0.09%
> in protected areas, 0.21% in unprotected areas, and 0.29% in partially
> protected areas [Wallacea Biodiversity Hotspot, pp. 5, 9–10,
> 20](https://www.cepf.net/resources/calls-for-proposals/ecosystem-profile-technical-summary-1).
> These figures show documented pressures but are too old to establish
> Wallacea’s current status.

This is a fraction of what that call returned. The full synthesis was 4,804 characters; `result.scraped` also held the extract from each of the 8 sources it read (~6,700 characters)—including a CEPF ecosystem profile, a 2024 national biodiversity status report, Indonesia's Ministry of Forestry and UNEP's country fiche—plus an audit trail of the 3 searches, 3 irrelevant fetches, 1 source error and 17 snippet-only hits that were not used as citations. Results vary with the query, sources, model, and network.

</details>

## Why Web Scout

Built-in web search tools (OpenAI `web_search`, Anthropic web search, Google Search grounding) are black boxes: you are tied to one vendor's model and search stack, you only get a final paragraph plus links, and checking a claim means re-fetching pages and guessing where a figure came from. Raw search APIs (Serper, Exa, Keenable, Parallel) avoid lock-in, but only hand back links and snippets—you still have to build the fetching, PDF parsing, follow-up loop, and citation checks yourself.

Web Scout sits in the middle: a bounded, inspectable research pipeline you own.

| | Raw search APIs (Serper, Exa, Keenable, Parallel) | Built-in model web search (OpenAI, Anthropic, Gemini) | Web Scout |
| --- | --- | --- | --- |
| **Vendor lock-in** | None (search only) | Locked to one model + search vendor | **None** — any LiteLLM model per stage, any search backend |
| **Reads real documents** | Snippets or basic text | Opaque browsing | **Full pipeline** — JS/Cloudflare, dashboards, PDF/DOCX/PPTX/XLSX, vision for charts & scans |
| **Intermediate artifacts** | Links & snippets only | None (answer + links only) | **Cached & reusable** — per-source extracts, per-page PDF Markdown + headings, raw PDF bytes |
| **Claim verification** | None | Re-fetch links and search manually | **Direct** — deterministic citation check, PDF page ranges, per-source evidence, optional `verify_pdf_claims` |
| **Auditability** | Search hits only | Hidden queries & silent drops | **Full audit trail** — queries, scraped extracts, irrelevant hits, HTTP errors, bot walls, unused snippets |

Specifically, Web Scout gives you three things a built-in web-search tool cannot:

- **No vendor lock-in.** Pick any LLM via [LiteLLM](https://docs.litellm.ai/docs/providers) (Bedrock, OpenAI, Anthropic, Gemini, local models)—even a different model per stage—and swap search backends (`serper`, `exa`, `keenable`, keyless `parallel`, or your own [`SearchBackend`](https://github.com/RSO9192/web-scout-ai/blob/main/src/web_scout/search_backends.py)). Wrap `run_web_research()` as a tool in OpenAI Agents SDK, LangChain, pydantic-ai, or plain Python.
- **Reusable intermediate artifacts.** Research does not end at a summary paragraph. Every run returns per-source evidence (`result.scraped`) and caches downloaded PDFs and Docling conversions on disk (or a cloud bucket via Prefect). Pull out full per-page Markdown with section headings via `get_pdf_pages()` without downloading or parsing the document twice—or fetch raw PDF bytes with `fetch_pdf()`—ready to chunk, embed in a vector store, or archive.
- **Direct claim verification on the source document.** A deterministic final check rejects citations to invented or snippet-only URLs before returning. Every PDF citation includes physical page ranges (`pp. 5, 9–10, 20`), `result.scraped` carries the extracted evidence per source, and `get_pdf_pages()` gives you the exact pages read—so you or a downstream verifier can check every claim straight against the source document. Turn on `verify_pdf_claims=True` to add an in-pipeline claim-support check on PDF extracts.

Plus the research mechanics you would otherwise have to build on top of a search API: multi-round coverage checks, automatic local-language queries for country questions, link following on index/dashboard pages, domain allow/block lists, and an explicit account of every URL that failed or hit a bot wall.

If you only need search links, call a search API directly. Put Web Scout inside your agent when it needs to read real documents, produce artifacts you can store and verify, and stay independent of any single model vendor.

## Quick start

```bash
pip install web-scout-ai
web-scout-setup
```

`web-scout-setup` installs the Patchright-managed Chromium browser and its system dependencies, then downloads Docling and RapidOCR model weights with `pdf_extractor_download_models`. It may request `sudo` for OS-level browser libraries.

The default research models run on Amazon Bedrock Mantle, vision fallback uses Gemini, and open-web search uses Serper:

```bash
export AWS_BEARER_TOKEN_BEDROCK="your-bedrock-api-key"
export GEMINI_API_KEY="your-gemini-api-key"
export SERPER_API_KEY="your-serper-api-key"
```

Exa, [Keenable](https://docs.keenable.ai) and keyless [Parallel Search MCP](https://docs.parallel.ai/integrations/mcp/search-mcp) are also supported, and any [LiteLLM](https://docs.litellm.ai/docs/providers) model can replace the defaults; see [Configuration](https://github.com/RSO9192/web-scout-ai/blob/main/docs/configuration.md).

```python
import asyncio

from web_scout import run_web_research


async def main():
    result = await run_web_research("What are the main threats to coral reefs worldwide?")

    print(result.synthesis)

    print("\nSources read:")
    for source in result.scraped:
        print(f"- {source.title or source.url}: {source.url}")

    if result.bot_detected or result.scrape_failed:
        print(f"\nCould not read {len(result.bot_detected) + len(result.scrape_failed)} source(s)")


asyncio.run(main())
```

Restrict discovery to trusted domains, or skip search and start from a page, document, API endpoint or database listing:

```python
result = await run_web_research("Latest evidence on sea-level rise", include_domains=["ipcc.ch", "nasa.gov"])

result = await run_web_research(
    "Extract the recommended adaptation measures and supporting evidence",
    direct_url="https://example.org/report.pdf",
)
```

## Evaluation

Web Scout (default settings) and OpenAI web search (`gpt-6-astra`, high reasoning effort) answered 11 questions, twice each: 8 document-heavy questions whose answers sit inside official documents and data, and 3 simple lookups a search snippet can answer. An independent fetcher downloaded every page each answer cites, and a Gemini judge split each answer into claims and checked them against those pages. Only the final answers were scored.

| Web Scout / OpenAI web search | Document-heavy (8) | Simple lookups (3) |
| --- | --- | --- |
| Verified claims: cited and backed by the cited pages | **91% / 78%** | 100% / 100% |
| Unsupported or contradicted claims per answer | **0.7 / 1.1** | 0.0 / 0.0 |
| Claims with a citation | **99% / 87%** | 100% / 100% |
| Completeness (1–5) | 4.4 / 4.3 | 5.0 / 5.0 |

Run on 2026-10-27 with v1.13.0. Per-question results, scoring rules and limitations are in [docs/evaluation.md](https://github.com/RSO9192/web-scout-ai/blob/main/docs/evaluation.md); reproduce with `python eval/compare_search.py`.

The scores cover the answer alone. OpenAI web search returns the answer and its links; Web Scout also returns the evidence it extracted from every source it read. In the [example above](#web-scout-ai), that was 8 sources and about 6,700 characters, roughly 840 per source. One entry, excerpted:

```python
entry = result.scraped[i]
entry.url      # "https://www.kehutanan.go.id/pers/wamenhut-dokumen-status-keanekaragaman-hayati-jadi-kompas-kebijakan-konservasi-indonesia"
entry.content  # "Indonesia's Red List Index (RLI), an aggregate indicator of species extinction risk and SDG
               #  indicator 15.5.1, fell from 0.77 in 2018 to 0.75 in 2024. The Ministry's 2025–2029 strategic
               #  plan sets a target for the RLI to rise to 0.76 by 2029. …"
```

The result is a Pydantic model, so `result.model_dump_json()` stores the extracts with the answer. Keep them to check a claim later, answer follow-up questions or build your own corpus, without fetching the pages again.

## The return value is an audit trail

`run_web_research()` returns a typed `WebResearchResult`:

```python
class WebResearchResult(BaseModel):
    synthesis: str
    scraped: list[UrlEntry]
    scrape_failed: list[UrlEntry]
    blocked_by_policy: list[UrlEntry]
    source_http_error: list[UrlEntry]
    scraped_irrelevant: list[UrlEntry]
    bot_detected: list[UrlEntry]
    snippet_only: list[UrlEntry]
    queries: list[SearchQuery]
```

| Field | Meaning |
| --- | --- |
| `synthesis` | Final answer with inline Markdown citations |
| `scraped` | Sources successfully read and extracted; `content` contains the query-relevant evidence |
| `scrape_failed` | Extraction attempts that failed for an unclassified reason |
| `blocked_by_policy` | Sources skipped because their domain is in `exclude_domains` |
| `source_http_error` | Source-side HTTP or network failures |
| `scraped_irrelevant` | Pages fetched successfully but not useful for the query |
| `bot_detected` | Sources that still returned a bot-protection wall |
| `snippet_only` | Search results discovered but not opened; snippets are never valid citation targets |
| `queries` | Every search query executed, its result count, domain restrictions, country, and language |

`UrlEntry` contains `url`, `title`, `content`, `reference` (the citation label, with page ranges for PDFs), `mime_type`, and `has_pdf_pages`. `SearchQuery` contains `query`, `num_results_returned`, `domains_restricted`, `country_code`, and `language_code`.

The synthesizer is instructed to use scraped evidence only. A deterministic final check rejects citations to invented or snippet-only URLs and retries the synthesis with feedback.

## Keep the sources: chunk PDFs and verify claims

Because Web Scout caches every downloaded PDF and its Docling conversion (on disk at `~/.cache/web-scout` or in a cloud bucket via `cache_storage`), you can pull out the full source documents after a run without fetching or parsing them again:

```python
from pathlib import Path
from web_scout import fetch_pdf, get_pdf_pages, run_web_research

result = await run_web_research("Indonesia biodiversity hotspots: current status and recent trend")

# Store the answer, per-source extracts, and full audit trail
Path("research.json").write_text(result.model_dump_json(indent=2))

# Pull out full per-page Markdown and section headings for any PDF read (served from cache)
for source in result.scraped:
    if source.has_pdf_pages:
        pdf = await get_pdf_pages(source.url)
        if pdf is not None:
            for page_num, markdown in pdf.pages.items():
                section = pdf.section_by_page.get(page_num, "")
                # Chunk by page/section for a vector store, or verify cited pages directly

        # Or download the raw PDF bytes directly if you want to archive the original file
        pdf_bytes = await fetch_pdf(source.url)
```

This turns a research call into an ingestible, verifiable artifact:
- **Chunk and index:** feed `pdf.pages` and `pdf.section_by_page` straight into your RAG pipeline or knowledge base.
- **Verify any claim on the source:** match inline citations (e.g. `pp. 5, 9–10, 20`) against `result.scraped` extracts or the exact physical pages in `pdf.pages`, or pass `verify_pdf_claims=True` to run an in-pipeline claim-support check on PDF extracts.

## How it works

```text
question
   │
   ├─ generate targeted searches ─ search in parallel ─ select diverse URLs
   │                                                     │
   │                                                     ▼
   │      static HTML ────────┐                    fetch in parallel
   │      JS / bot challenge ─┤                          │
   │      documents ──────────┼─ route + extract ◀───────┘
   │      JSON / images ──────┘         │
   │                                    ▼
   └─ follow-up search ◀── evaluate evidence coverage
                                        │ sufficient
                                        ▼
                              grounded synthesis
                                        │
                                        ▼
                               citation validation
```

| Input encountered | What the pipeline does |
| --- | --- |
| Static HTML | Uses a fast HTTP fetch and converts the page to clean Markdown |
| JS-heavy pages and SPA shells | Escalates to a stealth Chromium browser and can interact with page controls |
| Cloudflare or similar bot challenges | Retries with Scrapling's stealth browser and Cloudflare challenge handling |
| PDF, DOCX, PPTX, XLSX | Downloads and converts the document with Docling |
| Scanned PDFs, charts, maps, images | Uses the configured vision model when text extraction is insufficient |
| JSON endpoints | Converts structured payloads into readable evidence |
| List, index, and database pages | Ranks detail links, follows them, and can take one pagination hop |
| Thin or incomplete evidence | Scrapes promising backlog URLs or generates targeted follow-up searches |

The browser fallback can pass many JS-gated and Cloudflare-protected pages, but it is not a guarantee: sites can still block automation. Those URLs are reported in `result.bot_detected` instead of disappearing or being presented as evidence. Use the package only where you have permission and in accordance with the source site's terms.

## Main options

| Option | Default | What it does |
| --- | --- | --- |
| `research_depth` | `"standard"` | `"deep"` runs more searches and reads more sources |
| `include_domains` | `None` | Restricts discovery to these domains |
| `exclude_domains` | `None` | Blocks domains; `RECOMMENDED_EXCLUDE_DOMAINS` is a curated list |
| `direct_url` | `None` | Skips search and starts from this URL |
| `search_backend` | `"serper"` | `"exa"`, `"keenable"` or `"parallel"` (keyless) |
| `models` | GPT-6 Luna, Gemini vision | LLM per stage, using LiteLLM model IDs |
| `coverage_criteria` | `None` | Extra conditions the evidence must meet |
| `extractor_guidance` | `None` | Refines what each source extractor keeps |
| `verify_pdf_claims` | `False` | Adds an in-pipeline claim-support check on PDF extracts |
| `cache_storage` | `~/.cache/web-scout` | Local directory or Prefect block (e.g. GCS bucket) for cached sources and PDFs |

Every option, single-URL fetching (`fetch()` / `fetch_pdf()`), source caching and resource cleanup are documented in [Configuration](https://github.com/RSO9192/web-scout-ai/blob/main/docs/configuration.md). See the [performance report](https://github.com/RSO9192/web-scout-ai/blob/main/docs/performance.md) for measurements and limits.

## Requirements

- Python 3.13
- API keys for the configured model providers (Bedrock and Gemini with the default models)
- A Serper, Exa or Keenable API key for search mode (Parallel needs none)
- Chromium setup for rendered pages, interactive sites, and browser fallbacks

## Contributing

The main extension point is [`SearchBackend`](https://github.com/RSO9192/web-scout-ai/blob/main/src/web_scout/search_backends.py). New backends should implement the async `search()` contract and return a `SearchResponse` of normalized `SearchResult`s (title, url, snippet).

Bug reports and focused pull requests are welcome at [github.com/RSO9192/web-scout-ai](https://github.com/RSO9192/web-scout-ai).

## License

[MIT](https://github.com/RSO9192/web-scout-ai/blob/main/LICENSE)
