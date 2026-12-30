# web-scout-ai

![web-scout-ai logo](https://raw.githubusercontent.com/RSO9192/web-scout-ai/main/assets/web-scout-logo.svg)

[![PyPI Version](https://img.shields.io/pypi/v/web-scout-ai)](https://pypi.org/project/web-scout-ai/)
[![Downloads](https://static.pepy.tech/badge/web-scout-ai/month)](https://pepy.tech/project/web-scout-ai)
[![Python Versions](https://img.shields.io/pypi/pyversions/web-scout-ai)](https://pypi.org/project/web-scout-ai/)
[![License](https://img.shields.io/github/license/RSO9192/web-scout-ai)](https://github.com/RSO9192/web-scout-ai/blob/main/LICENSE)

**The web research tool for your agent: cited answers, with the evidence behind every claim.**

Give your agent one tool call. `web-scout-ai` searches the web, reads the pages and documents it finds, follows up when evidence is incomplete, and returns a cited answer together with what it extracted from each source and an account of every URL it could not read.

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

Built-in model web search (OpenAI, Anthropic, Gemini) locks you into a black box; raw search APIs (Serper, Exa, Keenable, Parallel) leave you to build the entire research stack. Web Scout gives you a bounded, inspectable pipeline you own:

| Capability | Search APIs | Built-in Web Search | Web Scout |
| --- | --- | --- | --- |
| **No vendor lock-in** | ✅ Search only | ❌ Single vendor | ✅ Any LLM + search |
| **JS, Cloudflare & PDFs** | ❌ Snippets only | ⚠️ Opaque / limited | ✅ Stealth browser + Docling + vision |
| **Reusable PDFs & extracts** | ❌ Links only | ❌ Answer + links only | ✅ Extracts + cached PDF pages |
| **Direct claim verification** | ❌ None | ⚠️ Manual re-fetch | ✅ Page ranges + source text |
| **Full URL & query audit trail** | ⚠️ Hits only | ❌ Hidden drops | ✅ Every URL + failure reason |

- **No vendor lock-in.** Use any [LiteLLM](https://docs.litellm.ai/docs/providers) model (even different models per stage), swap search backends (`serper`, `exa`, `keenable`, keyless `parallel`, or a custom [`SearchBackend`](https://github.com/RSO9192/web-scout-ai/blob/main/src/web_scout/search_backends.py)), and wrap `run_web_research()` in any agent framework or plain Python.
- **Reusable intermediate artifacts.** Every run returns per-source extracts (`result.scraped`) and caches downloaded PDFs and Docling conversions on disk or cloud storage. Pull out full per-page Markdown with section headings via `get_pdf_pages()` without re-downloading or re-parsing—or raw bytes via `fetch_pdf()`—ready to chunk, index, or archive.
- **Direct claim verification.** A deterministic check rejects invented or snippet-only citations. Every PDF citation carries physical page ranges (`pp. 5, 9–10, 20`) you can verify directly against `result.scraped` or `get_pdf_pages()`, with optional in-pipeline checking via `verify_pdf_claims=True`.
- **Reaches real sites.** Built on [Scrapling](https://github.com/D4Vinci/Scrapling) with per-host stealth Patchright/Chromium sessions and interactive page control: solves Cloudflare challenges (reusing session cookies per host), clicks through SPA/dashboard controls, captures underlying JSON/CSV payloads, and parses PDFs/Office docs with Docling and vision. Blocked sites are reported explicitly in `result.bot_detected`.

If you only need search links, call a search API directly. Put Web Scout inside your agent when it needs to read real documents, produce artifacts you can store and verify, and stay independent of any single vendor.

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

To run on free search tiers, set any of `SERPER_API_KEY`, `EXA_API_KEY` and `KEENABLE_API_KEY` and pass `search_backend="auto"`. Web Scout uses them in turn and ends on keyless Parallel search, so a run keeps going when one provider's credits run out. [Automatic fallback](https://github.com/RSO9192/web-scout-ai/blob/main/docs/configuration.md#automatic-fallback-search_backendauto) lists where to get each key.

Exa, [Keenable](https://docs.keenable.ai) and keyless [Parallel MCP](https://docs.parallel.ai/integrations/mcp/quickstart) are also supported, and any [LiteLLM](https://docs.litellm.ai/docs/providers) model can replace the defaults; see [Configuration](https://github.com/RSO9192/web-scout-ai/blob/main/docs/configuration.md).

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

## The return value is an audit trail

`run_web_research()` returns a typed `WebResearchResult` Pydantic model:

| Field | Type | Meaning |
| --- | --- | --- |
| `synthesis` | `str` | Final answer with inline Markdown citations |
| `scraped` | `list[UrlEntry]` | Sources read and extracted; `content` holds the query-relevant evidence |
| `scrape_failed` | `list[UrlEntry]` | Extraction attempts that failed for an unclassified reason |
| `blocked_by_policy` | `list[UrlEntry]` | Sources skipped because their domain is in `exclude_domains` |
| `source_http_error` | `list[UrlEntry]` | Source-side HTTP or network failures |
| `scraped_irrelevant` | `list[UrlEntry]` | Pages fetched successfully but not useful for the query |
| `bot_detected` | `list[UrlEntry]` | Sources that still returned a bot-protection wall |
| `snippet_only` | `list[UrlEntry]` | Search results discovered but not opened; never valid citation targets |
| `queries` | `list[SearchQuery]` | Every search query executed, result count, domain filters, country, language, and the backend that served it |

`UrlEntry` contains `url`, `title`, `content`, `reference` (citation label, with page ranges for PDFs), `mime_type`, and `has_pdf_pages`. `SearchQuery` contains `query`, `num_results_returned`, `domains_restricted`, `country_code`, `language_code`, and `backend`.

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
| `search_backend` | `"serper"` | `"exa"`, `"keenable"`, `"parallel"` (keyless), `"auto"` (every key that is set, falling back in turn) or a list such as `["exa", "serper"]` |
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
