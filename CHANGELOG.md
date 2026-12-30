<!-- markdownlint-disable MD024 -->
# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.16.0] - 2026-12-30

### Added

- `search_backend="auto"` and list form (for example `["exa", "serper"]`). `"auto"` uses every backend whose API key is set, in the order Serper, Exa, Keenable, then keyless Parallel. When a search fails, the run moves to the next backend and stays there for the rest of that run; each switch is logged as a warning. This lets a run continue when a provider's free credits run out.
- `SearchQuery.backend` records which search backend served each query.

### Changed

- `search_backend="parallel"` now connects to the Parallel MCP server at `https://mcp.parallel.ai/mcp`, which replaces the standalone Search MCP at `search.parallel.ai` for new installations. It is still keyless, and the `web_search` tool and its results are unchanged.

## [1.15.2] - 2026-12-18

### Fixed

- Pin `result_serializer="pickle"` on internal Prefect cache tasks (`web-scout-raw-pdf`, `web-scout-url-fetch`, `web-scout-pdf-parse`) in `call_cached_task()` so they do not inherit a caller task's `result_serializer="json"`, which caused `web-scout-raw-pdf` to fail JSON serialization of raw PDF bytes and roll back every PDF download.

## [1.15.1] - 2026-12-15

### Changed

- Require pdf-extractor-ai 0.3.6 or newer.
- Upgrade locked dependencies, including Docling 2.159.0.

## [1.15.0] - 2026-12-04

### Added

- Opt in to Keenable web search with `search_backend="keenable"` and `KEENABLE_API_KEY`. The backend applies domain filters and passes location hints in the search text.

### Changed

- Requires Scrapling 0.5.2 or newer.

### Fixed

- Cache PDF downloads separately from conversions. Upgrading `pdf-extractor-ai` reconverts saved PDFs without contacting the source again. Older text-only cache entries may require one successful download. (#24)
- Accept and trim leading bytes when the `%PDF` marker fits within the first 16 bytes. (#25)
- Drain browser work before research returns, fails, or is cancelled. Close partially started sessions after cancelled prewarms and close idle browsers when the final overlapping research call exits. (#26)

## [1.14.9] - 2026-12-03

### Fixed

- Require `pdf-extractor-ai>=0.3.5` so a native PDF parser crash cannot terminate Web Scout. The extractor retries with PDFium in a fresh process and raises a Python exception if that process also crashes.

## [1.14.8] - 2026-11-30

### Added

- `UrlEntry.mime_type` and `UrlEntry.has_pdf_pages` record the normalized MIME type and whether Docling produced readable per-page PDF markdown.
- `get_pdf_pages()`, `ParsedPdfPages`, and `PdfFetchError` return clean per-page markdown and section headings from the session/PDF caches (or convert via the shared Docling worker on cache miss), distinguishing permanent non-PDF/scanned/404 responses (`None`) from transient fetch failures (`PdfFetchError`).

## [1.14.7] - 2026-11-24

### Changed

- Requires `pdf-extractor-ai>=0.3.4`.
- `web-scout-setup` downloads Docling and RapidOCR weights with `pdf_extractor_download_models` after installing the browser.

## [1.14.6] - 2026-11-20

### Changed

- PDF figure descriptions pass low reasoning effort to every vision model, not only Gemini; LiteLLM drops it for models that do not support reasoning.

## [1.14.5] - 2026-11-17

### Fixed

- PDF extracts write `relevant_content` in English regardless of the document language, matching the HTML extractor. Evidence snippets stay in the source language, so quote checks against the cited pages still match.

## [1.14.4] - 2026-11-16

### Fixed

- A Jev `ClassificationError` during one scrape now fails only that scrape. The URL is recorded as `scrape_failed`, the other URLs in the batch are kept, and the research continues. This covers the content extractor, a waiter on that same URL, and PDF claim checks. Jev failures during search-result selection, follow-up selection, and coverage evaluation still stop the research.
- Network errors name the request that failed: URL, HTTP method, and headers. Credential and cookie headers are redacted, so a traceback such as `HTTP 403` says which request failed without printing secrets.
- A PDF body sent as `application/octet-stream` is recognized as a PDF, the same as a response that omits `Content-Type`.

### Changed

- Development installs include `mypy>=1.14`. `.githooks/pre-commit` runs ruff, mypy, and pytest, omitting tests marked `integration`, once linked as `.git/hooks/pre-commit`.

## [1.14.3] - 2026-11-11

### Changed

- Requires `docling>=2.150.0`, `docling-parse>=7.25.0`, and `pdf-extractor-ai>=0.3.2`. The lock file was regenerated. Resolved versions include Docling 2.150.0, docling-core 2.106.0, docling-parse 7.25.0, pdf-extractor-ai 0.3.2, LiteLLM 1.109.0, openai-agents 0.24.0, Scrapling 0.5.1, and Prefect 3.9.2.

## [1.14.2] - 2026-11-03

### Fixed

- Serper's Google `/goto` result links are resolved to destination URLs before domain filtering, exclusions, deduplication, diversification, PDF detection and citation handling. Searches whose results already contain real URLs make no extra request.
- Unresolved links are retried once after Serper's `retryAfter` delay, capped at 30 seconds, then dropped if still unresolved. Resolution failures, including malformed retry hints, preserve resolved links without failing the search.
- Serper link resolution uses a dedicated HTTP client with a 60-second timeout, keeping slow resolves out of the search connection pool shared by concurrent research runs.

## [1.14.1] - 2026-10-28

### Changed

- Requires `pdf-extractor-ai>=0.3.1`. Its picture filter now uses Docling's public classifier API, a custom classifier returning the wrong number of labels no longer fails a PDF, and if the classifier cannot load, one warning says the filter is off and every picture is sent to the vision model.

## [1.14.0] - 2026-10-28

### Changed

- Requires `pdf-extractor-ai>=0.3.0`, which no longer sends icons, photographs, logos, barcodes, signatures, stamps or tiny images to the vision model when it describes PDF figures. Charts, maps, tables and diagrams are still described. On deep eval runs, Gemini calls per PDF fell 58% and Gemini cost per PDF fell 52–69%, with the same key answer facts.
- PDF figure descriptions ask Gemini vision models for low reasoning effort (other providers are left at their default). On 30 charts, maps and tables this cost 43% less and ran twice as fast as Gemini Flash's default, with no lost labels, units, series or readable values. Measured on `gemini-3.8-flash`, which Google also serves for requests to the default `gemini-3.7-flash`.

## [1.13.0] - 2026-10-27

### Added

- Dashboard-style pages can now be read. Pages that look like dashboards (known dashboard and BI hosts, chart libraries, large inline data, little prose) are rendered in the browser even when the plain download looks complete, and the same-site JSON and CSV data the page loads is captured, together with inline script JSON and linked CSV/XLSX files. On the Brazil eval question this reaches INPE's TerraBrasilis PRODES data that earlier versions never saw.
- The content extractor sees a short catalog of a dashboard's data files and an `open_data_source` tool that searches records, filters on exact field values (including several values at once with `any_of`) and ranks records by a numeric field. Values are returned as stored; the tool does no arithmetic. Each data file quoted becomes its own citable source.
- Click tools are offered on detected dashboards, and Power BI and Tableau pages are read from a screenshot with the vision model.
- Open search now follows the links the extractor flags on scraped pages, including rejected ones, in one capped wave per round (`urls_followup` from the depth preset), before the coverage check.
- Multi-part questions are split into requirements by the query planner. The page extractor, the PDF extractor and linked documents keep a source that answers at least one requirement, so pages with part of the answer (such as the national PRODES total for a municipal question) are no longer discarded.
- `scripts/compare_versions.py` runs a question set on an old and a new version (cold cache, sequential, resumable) and reports claim support, completeness, a head-to-head preference, PDF and data-source counts, model calls and wall time. `scripts/compare_questions.json` adds eight hand-checked dashboard and report questions to the eval's twelve.

### Changed

- Dashboard renders forced by detection are capped at 15 seconds and fall back to the plain response, and they no longer mark the whole host as browser-only.
- Follow-up waves respect the 25-scrape limit and reserve room for later rounds, and rounds stop once the limit is reached.
- The URL cache key gains a data-capture version, so pages cached by earlier versions are fetched once more after upgrading.
- `ExtractorOutput` gains `data_quotes`, which names the data file behind each data-derived fact. It is empty for ordinary pages.
- When sources give a newer estimate and the most recent final figure for the same measure, answers report both, newest first, each labelled as the source states it and cited separately. The extractor looks up both periods in a data file.
- Parsed-PDF and URL cache entries are keyed on the installed `pdf-extractor-ai` version, so a converter upgrade refreshes cached conversions. Existing entries miss once after upgrading.
- Requires `pdf-extractor-ai>=0.2.3`, which renders tables without padding. A 50-page statistical report with a dotted table of contents no longer converts to millions of characters; on the Kenya eval question extraction calls fell from about 1,140 to 230.
- Answers round numbers with long decimals to two places instead of printing raw stored values.
- The PDF download deadline is now 240 seconds (was 75) and can be raised via `pdf_download_deadline_s`. The URL fetch deadline grows to match.

### Fixed

- PDFs behind incomplete TLS certificate chains or Cloudflare challenges (e.g. KNBS, ANSD, CONAP) now download. The browser fallback fetches the file inside the page instead of returning Chromium's PDF-viewer HTML, and it follows cross-origin redirects.
- The PDF extractor and the vision fallback pass a resolved API key to LiteLLM, so an unexpanded `${AWS_BEARER_TOKEN_BEDROCK}` placeholder no longer reaches Bedrock as an invalid bearer token. Providers that sign requests without an API key (`bedrock`, `vertex_ai`) are left to LiteLLM's own credentials.
- A browser render cancelled by a timeout marks its shared session broken instead of returning a half-loaded page to the pool.

## [1.12.1] - 2026-10-22

### Changed

- Updated `pdf-extractor-ai` to `>=0.2.2` so extraction does not fail on scanned PDFs with tables.

## [1.12.0] - 2026-10-21

### Added

- `run_web_research(..., synthesize=False)` skips the synthesiser model call and returns `synthesis=""`. Search, scraping, extraction, coverage evaluation, and direct-URL mode still run, and the result includes the tracker URL groups. The default remains `synthesize=True`, including the citation retry.

## [1.11.3] - 2026-10-21

### Changed

- Updated runtime dependencies, including Scrapling 0.5, openai-agents 0.20, MCP Python SDK 2.3, Docling 2.141, LiteLLM 1.106, and Prefect 3.9.

### Fixed

- `search_backend="parallel"` reads MCP v2 tool results. The SDK renamed `isError` and `structuredContent` to `is_error` and `structured_content`, so Parallel search failed after the MCP 2 upgrade.

## [1.11.2] - 2026-10-19

### Added

- `ParallelBackend`, selected with `search_backend="parallel"`. It runs anonymous Fast-mode search through Parallel Search MCP, so no search-provider account, API key, or extra package is required. Domain filters are enforced locally on returned URLs, and country and language hints are included in the search objective. Source reading stays on the existing scraping pipeline. Serper remains the default.

### Fixed

- PDF downloads from hosts that answer with an Akamai interstitial before the file, including MDPI links that end in `/pdf`. The HTTP client posts the challenge proof and refetches the same URL. The file is then recognized from `Content-Disposition` and a `%PDF` body, on any host that serves this challenge.
- A fetched PDF is reported as `application/pdf` when the server omits `Content-Type`.

## [1.11.1] - 2026-10-13

### Changed

- Short research agents retry transient model failures through the Agents SDK. The synthesiser, query generator, coverage evaluator, follow-up selector, and search-result selector retry up to three times with backoff on provider advice, `Retry-After`, network errors, and HTTP 408, 409, 429, and 5xx. The content extractor keeps its own multi-turn retry loop.
- Mantle synthesis no longer allow-lists `reasoning_effort` through LiteLLM `extra_args`. The synthesiser still requests high reasoning effort through `ModelSettings.reasoning`, which LiteLLM 1.104+ accepts natively.

## [1.11.0] - 2026-10-13

### Added

- Automatic country-aware multilingual search planning for initial and follow-up discovery. The planner identifies a canonical country name, which Web Scout resolves through an internal ISO 3166-1 registry before passing the validated code to Serper (`gl`) or Exa (`userLocation`). Country-specific research mixes English with the principal local publication language, and query audit records include the resolved country and language codes.

### Changed

- Final research syntheses are always written in English, including when source evidence is retrieved in other languages.
- Search-result selection now uses a reranker that treats requested geography as part of relevance while balancing authority, direct evidence, accessibility, and source diversity. By default it is a structured GPT selector on the new `search_result_selector` model key (default: `web_researcher`). With `DISABLE_JEV=false` it runs on Jev, which judges each result and keeps the most probable ones; Jev failures raise `ClassificationError`.
- Require `litellm>=1.104`, whose bundled model map routes `bedrock_mantle/openai.gpt-6-luna` to the Responses API. With older versions the content extractor fell back to Chat Completions, where Mantle rejects function tools.

### Fixed

- With `include_domains`, `site:` operators written by the query planner are removed before searching, and the planner is told not to add them. Serper already prepends the domain filter, so the duplicate used up Google's query-length limit.
- Search results from `exclude_domains` are dropped before URL selection. With Serper, which ignores exclusions, they previously took scrape slots and were then blocked at fetch time.
- Query planning and initial result selection receive the current date. Requests for current or recent evidence prioritize the latest reporting period, while frequency and trend requests target repeated or multi-year observations.

## [1.10.0] - 2026-10-12

### Changed

- Jev is off by default: `DISABLE_JEV` now defaults to `true`, so crawler link selection, follow-up link selection, coverage evaluation and PDF claim verification use the configured GPT models and `TYPESAFE_API_KEY` is not required. Set `DISABLE_JEV=false` to run all four on Jev.

### Removed

- `WEB_SCOUT_CLASSIFICATION_BACKEND`, `WEB_SCOUT_CRAWLER_BACKEND`, `WEB_SCOUT_COVERAGE_BACKEND`, `WEB_SCOUT_FOLLOWUP_BACKEND` and `WEB_SCOUT_PDF_CLAIMS_BACKEND`. `DISABLE_JEV` is the only classification switch.

### Fixed

- PDF section visual descriptions request the `SectionVisualSummaries` JSON schema instead of plain JSON mode. Gemini could return a bare list or invalid JSON (unescaped LaTeX, raw newlines, extra brackets), which dropped the visual enrichment for that section.

## [1.9.1] - 2026-10-08

### Changed

- Per-URL `[fetch]`, `[fetcher]`, `[extract]`, `[extract-tool]`, `[pdf-extract]`, and `[pdf-extractor]` traces are DEBUG. Extraction and scrape failures stay at ERROR.

### Fixed

- A blocked-domain URL completes `web-scout-url-fetch` and is cached as `skipped: blocked domain`. Other fetch and PDF-parse failures still raise and stay uncached.
- URL and PDF cache tasks do not join the caller's Prefect transaction. A web-scout failure cannot roll that transaction back or discard the caller's persisted result.

## [1.9.0] - 2026-10-08

### Added

- Prefect caches for PDF parses and URL fetches. PDF parses are keyed by SHA-256, page limit, and vision model, so the same PDF is parsed once across URLs. URL fetches are cached for every run.
- `cache_storage`, `refresh_pdf_cache`, and `refresh_url_cache` on `run_web_research`. Storage defaults to `~/.cache/web-scout` and can be a caller-supplied Prefect block, such as a GCS bucket. The refresh flags recompute those entries.
- `prefect>=3.4,<4`.

### Changed

- Replace the in-memory URL session cache with the durable Prefect URL cache. `cache=True` is still accepted and does not turn caching off. Failed fetches are not stored. Concurrent callers wait instead of fetching or parsing the same URL or PDF twice.
- PDF stream names and title fallbacks still come from the URL filename. The filename is not part of the PDF cache key.
- Replace Orchestrator's third-party crawler implementation with the shared Jev/GPT follow-up selectors, respecting `WEB_SCOUT_CRAWLER_BACKEND` and `DISABLE_JEV`.
- Keep `Crawl4AICrawler` as a compatibility alias for `DefaultCrawler`, including heuristic-only and custom GPT connection configuration.

### Removed

- Crawl4AI integration and setup, unused Markdown conversion helpers, and legacy Crawl4AI result handling.
- Unused crawler credential validation in `run_web_research()`.
- The in-run linked-document cache. Linked documents use the URL cache.

## [1.8.2] - 2026-10-07

### Added

- `DISABLE_JEV=true` forces every Jev-backed feature onto its retained GPT implementation without requiring a TypeSafe token. Unset or `false` preserves Jev defaults.
- Independent `jev|gpt` environment settings for crawler classification, coverage evaluation, follow-up selection and PDF claim verification: `WEB_SCOUT_CRAWLER_BACKEND`, `WEB_SCOUT_COVERAGE_BACKEND`, `WEB_SCOUT_FOLLOWUP_BACKEND` and `WEB_SCOUT_PDF_CLAIMS_BACKEND`.

### Changed

- Replace the public `followup_backend` parameter with `WEB_SCOUT_FOLLOWUP_BACKEND`. Migrate `followup_backend="luna"` to `WEB_SCOUT_FOLLOWUP_BACKEND=gpt`; the configured GPT models and providers remain unchanged.
- Require `pdf-extractor-ai>=0.2.1`, including PDFium recovery for failed PDF conversion chunks.

### Fixed

- Propagate source-fetch and parsing failures to shared-cache waiters as source errors rather than cancelling concurrent research tasks. Genuine task cancellation still propagates.

## [1.8.1] - 2026-10-06

### Added

- **Fetch and PDF parse visibility**: every network URL is logged at INFO under
  ``[fetch]`` (``via=http|pdf|browser|api|search``) with status and byte size.
  PDF conversion logs start/finish with byte size and elapsed seconds.
  ``run_web_research`` calls ``configure_logging()`` so these lines appear in
  notebooks without a separate setup step.

### Fixed

- **Repository landing pages now reach the primary PDF**: HTML parsing surfaces
  `citation_pdf_url` meta tags (DSpace / Open Knowledge) into page links, and the
  content extractor may call `scrape_linked_document` on publication/repository
  landings that advertise a primary Download PDF or bitstream download — even
  when the abstract looks content-rich. Extensionless `/bitstreams/.../download`
  URLs are accepted by the linked-document gate.
- **DSpace / Open Knowledge item pages fetch the primary PDF**: frontend
  `/bitstreams/{uuid}/download` URLs are rewritten to
  `/server/api/core/bitstreams/{uuid}/content`. Thin SPA shells resolve the PDF
  via `citation_pdf_url` or the DSpace item REST API (`/server/api/core/items/{uuid}`),
  and the scraper auto-follows that primary PDF so research no longer depends on
  the extractor LLM clicking Download PDF.
- **Quieter third-party noise**: disable openai-agents trace export (avoids
  ``OPENAI_API_KEY is not set, skipping trace export``) and set
  ``litellm.suppress_debug_info`` so the printed LiteLLM feedback / debug banner
  no longer appears on mapped provider errors.

## [1.8.0] - 2026-10-06

### Added

- **Jev semantic classification**, pinned to `jev-1.13.0`, for requirement coverage,
  gap completion, candidate relevance, crawler link selection and optional PDF
  evidence verification. `WEB_SCOUT_CLASSIFICATION_BACKEND=jev` is the default and
  requires `TYPESAFE_API_KEY`; set it to `gpt` to retain the existing GPT
  classification prompts, models and verification behavior. Query generation,
  factual extraction, visual descriptions and synthesis retain their configured
  generative models.
- **Grounded coverage and verification**: generate a requirement checklist once
  alongside queries, judge coverage against scraped source text rather than
  generated summaries, and verify PDF evidence against its actual cited pages.
  Verbatim quotations are checked deterministically before semantic verification.
  Support and completion require probability >= 0.8; uncertain results remain
  unverified or unfilled. Search snippets only guide candidate selection.
- **Resource shutdown and diagnostics**: `await web_scout.scraping.close_resources()`
  closes resources for the current event loop after active requests finish.
  Monotonic stage timings, pytest duration reporting, repeatable browser fixtures,
  labeled Jev evaluation cases and local performance results are included in
  `docs/performance.md` and the benchmark scripts.
- **Exposed ScraplingFetcher.fetch() as public API**: `web_scout.fetch()` and `web_scout.fetch_pdf()` are now available as public API to download web resources using web-scout's robust fetching mechanism.

### Changed

- **Updated to pdf-extractor-ai==0.2.0**, which contains important optimizations.
- **Follow-up link selection defaults to TypeSafe Jev**, with Luna still available
  through the separate `followup_backend="luna"` option. Luna continues to use
  `models["followup_selector"]`. Default crawler link selection no longer executes
  crawl4ai; exported crawler names, constructor compatibility, explicit heuristic
  mode and custom configuration retain their optional compatibility path.
- **Reusable browser sessions**: retain bounded per-host stealth sessions on the
  same event loop, evict idle sessions after 120 seconds, prewarm known included
  hosts during search, and share the interactive browser process through isolated
  contexts. Active requests are protected from eviction and failed-request cleanup.
- **Content readiness replaces network-idle and fixed-delay waits**: require DOM
  readiness, resolved challenges and a visible requested selector or stable useful
  content/controls before reading. Never-ready pages return readiness errors.
  Screenshots additionally await fonts and visible images; text extraction blocks
  unnecessary resources while visual paths retain them.
- **Bounded transport work**: reuse HTTP, binary-download and search clients;
  apply 75-second overall fetch/download deadlines and a 45-second search retry
  budget, honoring Retry-After. Restrict browser escalation to plausible JavaScript
  or challenge pages and cache short-lived host routing decisions.
- **Separate admission limits and bounded caches**: independently limit HTTP,
  browser, PDF and model work. Admit known PDFs before streaming downloads, allow
  two PDF operations at a time, and cap each download at 128 MiB by default
  (`WEB_SCOUT_MAX_PDF_BYTES`). Source caches retain at most 128 items / 32 MiB for
  five minutes; keys include output-shaping options. Release consumed transport
  responses and raw HTML when internal consumers no longer need them.
- **PDF integration uses one lazy, process-wide CPU extractor**. When supported by
  the companion `pdf-extractor-ai`, the internal text-only path incrementally
  produces Markdown/layout without unused raster images; older package versions
  retain the public extraction fallback. Physical page references and public
  signatures/return types are preserved.
- **Companion PDF optimizations** (provided by the updated `pdf-extractor-ai`, not
  bundled in this wheel): initialize and reuse the non-OCR Docling pipeline on
  first PDF; initialize OCR only on explicit request; bound conversion queues and
  page chunks; reuse source streams and one render per page for figure crops;
  release native/PIL resources; and bound visual-summary batches while preserving
  the non-mutating API. The accepted page-chunk default is one: four/eight pages
  increased peak memory in local trials. No temporary-file RAM workaround is used.
- **Reusable asynchronous TypeSafe clients** use bounded retries for transient
  failures, rate limits and unavailable models. Missing credentials, authentication
  failures and exhausted errors propagate without silently falling back to GPT.

### Fixed

- **Large coverage inputs exceeding Jev's context limit**: split scraped sources
  into overlapping, byte-bounded evidence batches, retain URLs and examine sources
  through their ends. A requirement is filled only when a batch fully supports it;
  partial support across separate batches does not accumulate into completion.
- **Mantle synthesis rejecting `reasoning_effort`**: explicitly allow the OpenAI
  parameter through LiteLLM for Mantle synthesis while retaining high reasoning.
- **Mantle GPT models selecting an unsupported route**: register the `/openai/v1`
  routing flag when LiteLLM's bundled model metadata is missing or stale, without
  relying on a GPT-5.6 template or overwriting existing pricing. GPT-OSS retains
  its standard `/v1` route.

Local eight-page PDF trials measured warm conversion at 4.24 s versus 6.64 s
baseline, or 2.84 s using the internal text-only path. A continuously active
analytics fixture reached content readiness in 0.65 s while network-idle timed out
at 2.05 s. These are local measurements, not Cloud Run performance claims; see
`docs/performance.md` for environments, memory results and evaluation limitations.

## [1.7.0] - 2026-09-24

### Changed

- **Default text models are Bedrock Mantle GPT-6 Luna.** `web_researcher`, `content_extractor`, and `followup_selector` now use `bedrock_mantle/openai.gpt-6-luna`. `vision_fallback` stays `gemini/gemini-3.7-flash`. Set `AWS_BEARER_TOKEN_BEDROCK` (or `BEDROCK_MANTLE_API_KEY`) plus `GEMINI_API_KEY`. GPT-5.6 and GPT-6 Luna share LiteLLM's Mantle route in `us-east-1`. GPT-6 is registered from the GPT-5.6 capability entry when the bundled price map omits it, so both stay on `/openai/v1`.
- **PDF extraction requires a strict JSON object.** Prompts now include a full output contract for evidence and no-evidence results, including exact `has_evidence`, `relevant_content`, and `evidence` fields. Calls use strict JSON Schema and retry up to three times with the validation error when the model returns null, a renamed field, or a non-object.
- **Synthesis may not treat search snippets as evidence.** Snippet-only and inaccessible sources are routing and audit metadata. The synthesiser must not use them for factual claims or supporting context.

## [1.6.1] - 2026-09-22

### Changed

- **Scrapling minimum raised to `>=0.4.15`**: guarantees the Cloudflare Turnstile/Interstitial solver works in headless mode and regardless of browser locale (0.4.14 could loop forever on interactive challenges when `headless=True`, and could miss localized challenge pages after the locale stopped being forced to `en-US`). Browser tabs in a stealth session are now reused across requests, which compounds the existing per-host session pool. After updating, run `scrapling install --force` once in existing environments to refresh browsers.

## [1.6.0] - 2026-08-27

### Added

- **Exa search backend**: `run_web_research(search_backend="exa")` (requires `EXA_API_KEY`) searches via exa.ai's `/search` API with `type="auto"`. Implemented with direct httpx calls — no new dependencies. Since bare Exa results carry no snippet, query-relevant `highlights` (capped at 1000 characters) fill the `snippet` field; richer than a Google snippet, which benefits the coverage evaluator's unscraped-candidate reasoning. Live-validated against the real API (field mapping, include and exclude filters, subdomain semantics matching Serper's `site:`).
- **Capability-based domain exclusion**: `SearchBackend.search()` gains an `exclude_domains` parameter, applied natively where the engine supports it. Exa receives the exclude set as `excludeDomains`, so excluded domains never occupy result slots. Serper ignores the parameter — Google has no native exclusion and `-site:` emulation would eat its ~32-term query budget — and relies on the pipeline's post-search URL filter, which continues to run for every backend. The `web_search` function tool accepts `exclude_domains` under the same semantics.
- **`RECOMMENDED_EXCLUDE_DOMAINS`**: the previously implicit blocklist is now a curated opt-in constant exported from the package root (social/video platforms with no scrapeable text, bot-blocked search engines, hard-paywalled publishers). Pass it — or extend it — via `exclude_domains`.

### Changed

- **Breaking: no domains are blocked by default.** `exclude_domains=None` now means nothing is excluded; the implicit `BLOCKED_DOMAINS` default is gone (the constant was renamed to `RECOMMENDED_EXCLUDE_DOMAINS` and must be passed explicitly). Callers who relied on the silent default should pass `exclude_domains=RECOMMENDED_EXCLUDE_DOMAINS`. Contradictions now fail fast with `ValueError` instead of being silently reconciled: a domain present in both `include_domains` and `exclude_domains`, or a `direct_url` whose host is excluded.
- **Breaking: search contract slimmed to what the pipeline consumes.** `SearchResponse` now carries only `results`, and `SearchResult` only `title`/`url`/`snippet`. Removed: the `PeopleAlsoAsk` and `KnowledgeGraph` dataclasses, `SearchResponse.people_also_ask`/`knowledge_graph`/`related_searches`, and `SearchResult.date`/`position`. These were engine-specific extras rendered solely in the `create_web_search` tool text and never used by the research pipeline; dropping them keeps every backend on one uniform output. Custom `SearchBackend` subclasses must accept the new `exclude_domains` keyword in `search()`.
- **Serper retry logic extracted**: the 429/5xx exponential-backoff loop moved to a module-level `_post_with_retries()` helper shared by both backends.

## [1.5.0] - 2026-08-24

### Added

- **Structured relevance verdict (`has_evidence`) on both extraction paths**: `ExtractorOutput` (HTML extractor) and `PdfExtractResult` (PDF extractor) now carry a schema-enforced `has_evidence` boolean that is the authoritative signal for whether a page/document contains facts answering the query. Previously the verdict rode on the model reproducing the exact sentinel string `"[No relevant content found for this query]"` in free text; hedged meta-summaries ("the page does not display X…", "a country-specific assessment would require…") slipped past the string checks and entered the citable `scraped` bucket. The sentinel remains as a deterministic fallback (it is also produced programmatically by the PDF path and round-trips through cached rendered text). Live-validated on the FAOSTAT homepage (4/5 runs leaked before, 0/4 after) and an FAO guideline PDF asked a Somalia-specific query.
- **Hub pages keep their links when judged irrelevant**: a list/hub page with no direct evidence is now recorded as `scraped_irrelevant` (never citable) while its ranked `relevant_links` survive on the failure outcome and in the rendered text, so hub deepening and follow-up selection continue to work. Previously the sentinel path dropped links entirely, which pressured the extractor to hedge with meta-summaries to keep the crawl alive. `build_failure_outcome` accepts optional `page_type`/`links` for this.

### Changed

- **Synthesis citations are now slot ids resolved mechanically**: the synthesiser is shown scraped sources as `S1, S2, …` (no URLs in the evidence payload) and cites `[S1]` / `[S1, S3]`; slot ids are replaced with `[reference](url)` markdown links in code after synthesis. This makes hallucinated, truncated, or parent-path citation URLs impossible by construction. The deterministic citation judge (`_judge_synthesis`) and its URL/page-span regex checks are removed; the single retry now triggers only when unknown slot ids are cited, and unresolved ids are left as visible plain text rather than becoming wrong links. PDF page spans ride the slot label from `UrlEntry.reference` mechanically.
- **`extractor_guidance` now applies to PDF extraction**: the public-API argument was silently ignored for PDF sources (both directly scraped PDFs and documents fetched via `scrape_linked_document`); it is now injected into all PDF extraction prompts as subordinate guidance, matching the HTML extractor's contract.
- **Extractor no-evidence rule tightened**: the rule now explicitly applies to list pages, states that promising links do not make a page evidence, and bans meta-descriptions of where the answer might be found. PDF prompts gained the equivalent rule ("generic guidance, methodology, definitions, or 'how to assess' content is not evidence").
- **Behavioral note for callers**: pages/documents that previously entered `result.scraped` as no-evidence filler now land in `result.scraped_irrelevant`, so `scraped` can be smaller (or empty) more often — honestly reflecting actual evidence coverage.

## [1.4.3] - 2026-08-24

### Fixed

- **Cloudflare-protected domains (e.g. `onlinelibrary.wiley.com`) no longer fail under parallel pipeline load**: browser fetches now reuse one shared stealth session per host (single-flight creation, page pooling, max 4 concurrent browser fetches) instead of launching a fresh browser per URL, which inflated per-fetch latency past the 60 s page timeout under contention.


## [1.4.2] - 2026-08-21

### Fixed

- **`<script>`/`<style>` text no longer leaks into parsed page content**: `_html_to_markdown` passed `strip=["script", "style", "noscript"]` to markdownify, which only skips tag *conversion* and lets the inner text through — on script-heavy publisher pages (Cambridge, ScienceDirect, Wiley) the first 30k chars of `text_content` were 100% JS/CSS junk, so the content extractor classified every page as irrelevant. Non-content elements (`script`, `style`, `noscript`, `svg`) are now removed from the DOM before markdown conversion; article prose starts at offset 0 on all tested publisher pages.


## [1.4.1] - 2026-08-21

### Changed

- **Scrapling minimum raised to `>=0.4.14`**: guarantees the StealthyFetcher locale fix (browsers no longer force `en-US`, avoiding locale/IP mismatches that triggered rate-limiting), the mojibake fix for non-UTF-8 pages fetched via browser, a ~5-6x faster `get_all_text()`, and stable dependency resolution (0.4.13 required a prerelease `curl_cffi` that uv and Poetry refuse by default). After updating, run `scrapling install --force` once in existing environments to refresh browsers.


## [1.4.0] - 2026-08-21

### Added

- **PDF visual enrichment via Gemini**: Docling now extracts section structure, page spans, and graphical elements; each section with visuals is sent to the vision model (default `gemini/gemini-3.7-flash`) so charts and diagrams are replaced with detailed textual summaries that preserve quantitative detail.
- **PDF page-span citations**: Docling extracts include page-number banners and section spans. Short PDFs are used in full; long PDFs are processed section-by-section (document context → per-section evidence with pages → final answer), and citations surface page numbers.

### Changed

- **Breaking: `allowed_domains` replaced by `exclude_domains`**: `run_web_research()` and the scrape/explore path now take an explicit blocklist (`exclude_domains`) instead of an allow-override. `None` (default) uses `BLOCKED_DOMAINS`; `[]` disables domain blocking. Hostnames from `include_domains` and `direct_url` are still subtracted from the effective exclude set.
- **Docling reading order**: layout is rebuilt from Docling geometry as columns left-to-right and top-to-bottom within each column, fixing scrambled multi-column PDF text.
- **Docling accelerator pinned to CPU**: avoids Apple GPU crashes during PDF conversion.

### Fixed

- **Multi-column PDF reading order**: structural chunks no longer follow Docling's native order when it mis-orders column layouts.


## [1.3.10] - 2026-08-11

### Added

- **Extractor-only application guidance**: `run_web_research()` now accepts optional `extractor_guidance` that is appended to each per-source content extractor prompt without affecting query generation, coverage evaluation, or final synthesis. The prompt explicitly preserves the base extractor contract when application guidance conflicts with source-grounding, tool-use, output-schema, page-type, or no-evidence rules.


## [1.3.9] - 2026-07-31

### Changed

- **`boto3` runtime dependency added** (`^1.43.61`): required by LiteLLM's AWS Bedrock provider, enabling Bedrock-hosted models (including reasoning-effort support) out of the box.
- **`openai-agents` minimum raised to `>=0.13`**: older releases did not forward `ModelSettings.reasoning` through `LitellmModel`, so reasoning effort silently never reached LiteLLM-backed models.

### Fixed

- **Modern reasoning-effort passing**: the synthesiser now sets reasoning effort via the typed `ModelSettings(reasoning=Reasoning(effort="high"))` API instead of the legacy `extra_args={"reasoning_effort": ...}` passthrough. The Agents SDK forwards this correctly to both OpenAI models and LiteLLM-wrapped providers.


## [1.3.5] - 2026-07-27

### Changed

- **Scrapling PDF download retries**: PDF downloads via `AsyncFetcher` now use 3 attempts with a fixed 2-second retry delay, improving resilience on flaky document hosts.


## [1.3.4] - 2026-07-27

### Changed

- **Direct PDF routing and byte reuse**: URLs that visibly identify as PDFs now use the dedicated binary download chain instead of generic browser page navigation. PDF bytes already fetched by either the direct or header-detected path are passed into Docling without a second network request.
- **Bounded PDF transport fallback**: PDF downloads now make one attempt per transport, avoiding nested retries around Scrapling's own retry loop. Bot-protected documents prefer the browser but retain Scrapling and urllib as fallbacks instead of becoming browser-only.

### Fixed

- **False browser-download detection on `/files/` URLs**: only Playwright's explicit `Download is starting` navigation signal routes to document handling. Connection errors no longer become `__DOWNLOAD_REDIRECT__` merely because the URL contains `file`.
- **Source/network failure classification**: exhausted PDF transports and recognized browser network failures now populate `source_http_error` instead of `scrape_failed`.
- **Fetch-error preservation at status zero**: parser routing now retains the original transport error instead of replacing it with `unsupported content` when no HTTP status was received.
- **Invalid URL retry storms**: non-absolute or non-HTTP(S) URLs are rejected before Scrapling or Playwright is invoked.


## [1.3.3] - 2026-07-25

### Fixed

- **Docling lock consolidation**: converter creation and PDF conversion/export/cleanup now share a single process-wide lock, closing a race where overlapping native Docling use could still crash under concurrent PDF workloads.
- **Concurrent PDF regression coverage**: tests cover concurrent PDF conversions and assert that shared Docling converter use never overlaps.


## [1.3.2] - 2026-07-24

### Fixed

- **Native crashes during concurrent PDF processing**: Docling PDF conversion, Markdown export, and cleanup are now protected by a process-wide lock. Downloads and content extraction remain concurrent, while the native document pipeline is serialized across simultaneous `run_web_research()` calls to prevent segmentation faults in direct-PDF workloads.
- **Concurrent PDF regression coverage**: a focused test now launches multiple PDF conversions concurrently and verifies that use of the shared Docling converter never overlaps.


## [1.3.0] - 2026-05-19

### Changed

- **Extractor control flow is now prefetch-first and deterministic**: the content extractor no longer relies on a free-roaming `raw_scrape()` tool loop for normal pages. Python now prefetches the source first, passes the prefetched content into the extractor prompt, and keeps rich pages on a one-turn extraction path with no extra tools exposed.
- **Page-shape routing now uses a shared lightweight classifier**: HTML routing and extractor tool gating now share the same structural page assessment (`content_page`, `record_page`, `interactive_shell`, `uncertain`) with scored `content`, `record`, and `interactive` signals plus a confidence margin.
- **Tool exposure is materially stricter on content-rich pages**: strong prose now wins over weak metadata or SPA hints, reducing unnecessary Playwright interaction and linked-document deepening on ordinary article and publication pages.
- **Follow-up ranking is more conservative and query-aware**: section/topic hubs and operational forecast or warning pages are filtered more aggressively when they do not match the query intent, so deepening prefers detail pages over broad portals.
- **Direct-URL document following is more robust**: direct URL mode now treats high-confidence document follow-ups as eligible deepening targets even when they live on a different domain from the parent page, which restores expected behavior for repositories and catalogue records that point to authoritative PDFs on separate hosts.
- **Browser link preservation is broader**: browser-rendered pages now retain external links and icon-only document links when they are converted into prefetched markdown, improving downstream record-page and follow-up detection on JavaScript-heavy detail pages.
- **Validation tooling is stronger**: the maintained probe matrix now records content-quality fields such as scraped character counts, low-value source flags, and snippet-vs-scrape balance, making live regression checks more meaningful than simple pass/fail runs.

### Fixed

- **Extractor max-turn failures on content-rich pages**: the main failure mode where the sub-agent exhausted its turn budget after already having usable page content is addressed by prefetched extraction, stricter tool gating, and recovery from substantial prefetched content.
- **Over-eager interactive fallback on medium-rich pages**: content-heavy WHO, FAO, World Bank, Frontiers-style pages are much less likely to receive Playwright interaction tools when the prefetched content is already substantive.
- **FAOLEX-style detail pages now reach the primary document**: repository records that render legal or policy metadata in-page and expose the actual text as an icon/download link no longer stop at summarizing the record page alone. The linked document is now preserved and can be scraped as a follow-up source.
- **Background `asyncio` future warning cleaned up**: unexpected internal scrape failures no longer leave a shared in-flight future resolved only via a synthetic `scrape aborted unexpectedly` exception, which previously produced noisy `Future exception was never retrieved` warnings during long live matrices. These failures now resolve into a normal failure outcome and the fallback future is cancelled if ever left unresolved.
- **Misleading JSON/document routing on download-style endpoints**: response handling now relies more on the authoritative `GET` payload shape than on `HEAD` alone, improving routing of extensionless and API-style document downloads into the document path.


## [1.2.2] - 2026-05-18

### Added

- **Configurable interactive click budget**: `create_scrape_and_extract_tool` now accepts a `max_interactive_clicks` parameter (default: `5`) that controls how many Playwright clicks the content extractor sub-agent may perform per page. Previously this was only tunable via the internal heuristics dataclass.

### Fixed

- **Extractor sub-agent turn exhaustion on complex SPAs**: `list_interactive_elements` now returns the same hard-stop message as `click_element` once the click budget is exhausted. Previously the agent could call `list_interactive_elements` an unlimited number of times after hitting the click cap, burning through the 30-turn `Runner.run` budget and raising `Max turns (30) exceeded` on heavily interactive pages such as procurement data portals.


## [1.2.1] - 2026-05-14

### Changed

- **Legacy Office routing is now explicit**: legacy Office binaries such as `.doc`, `.xls`, and `.ppt` are no longer routed into the docling document path. They are detected during URL validation and skipped with a deterministic unsupported-format reason instead of failing later during conversion.
- **Follow-up document heuristics now match actual support**: direct follow-up candidate selection and document-link heuristics now treat `PDF`, `DOCX`, `PPTX`, and `XLSX` as supported document targets, and stop prioritizing legacy Office binaries that the extractor cannot parse.
- **Direct-URL document deepening now uses authoritative routing**: direct URL mode now consults the same `_build_scrape_plan(...)` router used by the scraper, so extensionless document downloads and header-detected documents are treated consistently when deciding whether to suppress same-domain follow-up scraping.
- **Failure-aware direct-URL follow-up selection**: direct URL deepening now distinguishes between successful extractor outcomes and failure outcomes. Successful pages keep the existing broad legacy follow-up parsing, while failed pages only contribute explicitly rendered follow-up links instead of mining arbitrary URLs out of failure boilerplate.

### Fixed

- **Legacy Office document crashes**: URLs resolving to legacy Word/Excel/PowerPoint formats no longer reach docling and trigger `InputFormat ... does not match any allowed format` errors.
- **Mixed-signal document detection**: when a server advertises a legacy MIME type but the filename or URL clearly indicates a supported format such as `.docx`, the router now prefers the supported extension and keeps the document path enabled.
- **Linked-document validation metadata scope**: `scrape_linked_document` now correctly passes validation-discovered `Content-Type` and `Content-Disposition` metadata through its uncached path, restoring consistent behavior for extensionless document downloads.
- **Self-follow-up loops after direct-URL failures**: failed direct URLs no longer re-enter same-domain deepening by rediscovering the parent URL from the legacy `No relevant content found at ...` wrapper text.
- **Malformed bare follow-up URLs**: fallback link extraction now strips trailing colons from bare URLs, preventing malformed candidates such as `https://example.org/report:`.
- **Version metadata alignment**: package version metadata is now aligned across `pyproject.toml` and `src/web_scout/__init__.py`.

## [1.2.0] - 2026-05-13

### Added

- **Process-lifetime session source cache** (`cache=True`): `run_web_research(..., cache=True)` reuses successful query-agnostic URL source artifacts for the lifetime of the current Python process. On the first visit to a URL the raw artifact (full page markdown, converted PDF/DOCX bytes, JSON payload) is fetched and stored in memory. Subsequent calls for the same URL skip the network fetch and document conversion entirely — the LLM extractor still runs per-query to produce a query-specific summary. The cache is keyed on URL, `wait_for` selector, and `max_pdf_pages`; `max_content_chars` is applied at read time so a single cached artifact serves any truncation setting. The cache is in-memory only, is not shared across processes, and is cleared automatically when Python exits.

### Changed

- **Extractor reruns on cached sources**: cached URLs still pass through the LLM extractor and synthesiser for every query. Query-specific extracted summaries and final synthesis are never cached — only the raw source artifact is reused.

## [1.1.1] - 2026-04-30

### Changed

- **Concurrent linked-document de-duplication**: parallel extractor agents now share in-flight state for `scrape_linked_document`, so the same linked PDF or primary document is fetched and converted only once per run even when multiple pages reference it at the same time.
- **Document routing metadata reuse**: document `Content-Type` and `Content-Disposition` discovered during validation now flow through to document scraping, avoiding redundant metadata probes for extensionless download URLs.
- **PDF retry client reuse**: PDF HTTP download retries now reuse a single `httpx` client instead of recreating one for each attempt, reducing connection setup overhead on slow or flaky document hosts.

### Fixed

- **Domain normalization for plain hostnames**: `_normalize_domain` now correctly handles raw domain inputs like `wocat.net` and `iccat.int`, restoring expected behavior for `include_domains` and other domain-restricted workflows.

## [1.1.0] - 2026-04-23

### Added

- **SPA/form-contamination detection**: two new detectors — `_has_fragment` (identifies SPA URLs with hash-based routing) and `_is_form_contaminated` (identifies pages that are survey/nav-only with no substantive content) — prevent the extractor from wasting a scrape slot on pages that can never yield research value.
- **Interactive browser navigation**: the content extractor can now follow SPA routes and interact with page elements during extraction, enabling access to JS-rendered content that previously returned empty or thin results.
- **Quality probe script**: `tests/quality_probe.py` provides a reusable benchmark for manual quality assessment across a diverse query matrix.
- **Comprehensive test suite**: new test modules covering search backends, agent helpers, full pipeline, live scraping, SPA/form detection, interactive tools, and coverage grounding.

### Changed

- **Pipeline concurrency raised**: `max_concurrent` default increased from 3 to 6, roughly halving wall-clock time on multi-source queries.
- **Shared document cache**: `scrape_linked_document` now uses a process-level cache keyed on URL, eliminating duplicate fetches when the same linked document appears across multiple search results.
- **Extractor instructions extended**: the extractor LLM is now instructed to react to SPA and form-contamination signals injected into the raw scrape output, improving routing decisions without requiring a second scrape pass.
- **Hardened evaluator prompt**: coverage evaluation instructions tightened to reduce false positives on thin or bot-blocked source sets.
- **Improved bot-detection rules**: additional heuristics added to detect and classify bot-blocked responses more reliably.

### Removed

- **DuckDuckGo search backend**: `DuckDuckGoBackend` and its dependency are removed. The backend was already flagged as development/fallback-only since v0.9.4. `SearchBackend` is now an open extension point for community contributions.

## [1.0.5]

### Changed

- Suppress crawl4ai logs
- **Synthesis grounding rules tightened**: `SYNTHESISER_INSTRUCTIONS` now contains three explicit, absolute directives — NO TRAINING DATA, REPORT GAPS, and THIN COVERAGE — that prevent the synthesiser model from filling missing evidence with training-data knowledge. Previously the instructions said "only use scraped sources" but the phrasing was weak enough that models routinely violated it when scraped content was thin.
- **Synthesis prompt includes failure context**: the prompt sent to the synthesiser now lists all sources that could not be accessed (bot-blocked, policy-blocked, or failed URLs) in a dedicated section, so the model knows why coverage is limited and cannot plausibly hallucinate content from those sources. A source count and explicit thin-coverage warning are prepended when fewer than three sources were successfully scraped.
- **Open-access and abstract-available scientific publishers unblocked**: `frontiersin.org`, `mdpi.com`, `journals.plos.org` (fully open-access) and `researchgate.net`, `nature.com`, `academic.oup.com` (abstract always accessible, often full text) are removed from the default blocked-domain list. These publishers are primary sources for many research queries and were incorrectly treated as thin-content domains. Consistently paywalled publishers (`sciencedirect.com`, `springer.com`, `wiley.com`, `cambridge.org`, `jstor.org`, `tandfonline.com`, `sagepub.com`) remain blocked.
- **Deterministic citation judge now restricted to scraped sources**: previously `valid_urls` (the set used to detect hallucinated citations) included both scraped URLs and snippet-only search results. This allowed the model to cite a real-looking snippet URL while providing training-data facts that never appeared in any extracted content. `valid_urls` now only includes URLs that were actually scraped and extracted, so any citation to a snippet-only or invented URL is flagged and triggers the synthesis retry.

## [1.0.3]

### Added

- configurable max characters from web scrapes
- increased max turns to 30
- Better logging and better failed url classification
- **Structured JSON extraction**: URLs that return JSON payloads are now routed to a dedicated extractor instead of being skipped outright. The scraper returns a trimmed, readable markdown representation of the payload for downstream extraction.
- **Image URL extraction**: direct image URLs can now be routed through the optional vision fallback model, allowing extraction from charts, maps, scans, and image-only sources when a vision-capable model is configured.
- **`max_pdf_pages` parameter on `run_web_research()`**: controls how many pages are extracted from PDFs (default: 50). Useful for reducing latency on large reports when only the opening sections are needed.
- **Transient LLM error retry**: the content extractor now retries automatically on transient provider errors (`ServiceUnavailableError`, `RateLimitError`, `APIConnectionError`, `BadGatewayError`) with exponential backoff (1 s → 2 s → 4 s delays, up to 4 total attempts). Transient 503/502/429 responses no longer cause a URL to be immediately marked as `scrape_failed`.
- **Routing tests for content-type handling**: added coverage for extensionless document downloads, JSON endpoints, image URLs, and short metadata pages that should not be discarded as thin content.

### Changed

- **Document detection now uses response headers**: primary documents are no longer identified only by filename suffix. The router now inspects `Content-Type` and `Content-Disposition`, which allows extensionless repository and signed download URLs to be treated as documents.
- **Thin-page validation is less aggressive for metadata records**: short repository and catalogue pages are now preserved when they look like metadata pages or document landing pages, allowing the extractor to follow linked primary documents.
- **Hub deepening cap now honoured**: the depth-preset hub caps (10 for `standard`, 15 for `deep`) were previously silently overridden to 3 at both hub call sites. The preset values are now respected. Non-hub fallback deepening (same-domain links from a direct URL, or thin-coverage domain mode) intentionally retains a cap of 3.
- **Follow-up link extraction improved**: `_extract_links_from_markdown` now uses regex scanning across the full content instead of only matching line-leading list items. Links embedded mid-sentence, in indented blocks, or as bare URLs are now captured, improving hub deepening and follow-up candidate quality.
- **Log noise reduced**: scraping logs are now limited to bot-detected URLs and scrape failures. Routing decisions, intermediate fallbacks, and successful scrapes are no longer logged at `INFO` level, keeping production logs actionable.

### Fixed

- **Playwright browser context leak in PDF download and vision fallback**: `_download_pdf_via_browser` and `_scrape_via_vision` both called `browser.close()` without first calling `context.close()`, and had no outer `try/finally` around the browser launch itself. Playwright `BrowserContext` objects are now always explicitly closed before the browser, in all exit paths including exceptions.
- **`asyncio.Future` left pending on unexpected scrape exceptions**: if an exception bypassed both inner `try/except` blocks inside the scrape tool, the `Future` stored in `in_flight` was removed from the dict but never resolved, leaving concurrent callers awaiting `asyncio.shield()` to hang indefinitely. The `finally` block now always resolves the future.
- **pypdfium2 GC ordering in docling PDF conversion**: child objects (pages) were being garbage-collected after their parent `PdfDocument` had already been finalized, triggering an `AssertionError` in pypdfium2's `_close_template`. The conversion wrapper now explicitly deletes the result and converter objects before calling `gc.collect()`, enforcing the correct cleanup order.
- **`BrowserConfig` passed to HTTP-only crawler**: `_scrape_html_fast` was passing a `BrowserConfig` to `AsyncWebCrawler` when using `AsyncHTTPCrawlerStrategy`, which does not launch a browser and does not accept a browser config. The argument is removed.
- **Browser retry path had no exception handling**: the second `AsyncWebCrawler` call in `_scrape_html_browser` (triggered when `wait_for` causes a timeout) was not wrapped in a `try/except`. Exceptions now return a clean error tuple instead of propagating uncaught.
- **Playwright fallback for bot-protected PDFs**: when a plain httpx PDF download is blocked (e.g. Akamai returns 403), the scraper now falls back to a headless Chromium download via Playwright. Previously, these downloads silently triggered a crash via the now-removed docling direct-URL fallback.
- **Crash on PDF download failure**: the docling direct-URL fallback (`source = url`) has been removed. It could not succeed in any case that httpx already failed, and its unhandled exception surfaced as a confusing `ERROR` log. Failures now return a clean error string.
- **Crash on non-PDF document conversion failure**: DOCX/PPTX/XLSX conversion via docling is now wrapped in a `try/except`, returning a clean error instead of propagating an unhandled exception to the caller.
- **Linked-document extraction rejected valid extensionless downloads**: `scrape_linked_document` now validates whether a URL actually resolves to a document instead of requiring a visible `.pdf`/`.docx` suffix.
- **Version metadata mismatch**: package version metadata is now aligned across `pyproject.toml` and `src/web_scout/__init__.py`.

## [0.9.4]

### Fixed

- **DuckDuckGo dependency pinned to stable package**: replaced the `ddgs` dependency with `duckduckgo-search = ">=6.0,<9.0"`. The `ddgs` package only exists from version 9.x (a full rename and rewrite of `duckduckgo-search`) and its "Dux Distributed Global Search" aggregation mode returns completely irrelevant results when Bing parsing fails — including programming tutorial sites for biodiversity queries. The stable `duckduckgo-search` 6–8.x series is used instead.
- **DuckDuckGo off-topic result guard**: `DuckDuckGoBackend` now checks whether returned results share at least one keyword with the query. Results that fail this check are dropped and a warning is logged, preventing the synthesis stage from receiving garbage sources.
- **DuckDuckGo production warning**: selecting `search_backend="duckduckgo"` now emits a `WARNING` log explaining it is a development/fallback option only and that Serper should be used in production.

## [0.9.2]

### Added

- **Database / list-page deepening**: the pipeline now detects when a scraped page is a database list or index ("hub page") via a new `page_type` field on the extractor output. When a hub is detected, the pipeline follows up to 10 item links (standard depth) or 15 (deep), and performs one hop of pagination when a "next page" link is present. Works in both `direct_url` and domain-restricted modes.
- `allowed_domains` parameter on `run_web_research`, `create_scrape_and_extract_tool`, and `scrape_url`: pass a list of domains (e.g. `["reddit.com"]`) to remove them from the default blocked-domain list, enabling research on social platforms when needed.
- `_normalize_domain` helper: automatically strips scheme, `www.`, paths, and ports from `include_domains` entries, so callers can pass `"https://www.wocat.net/en/"` and get correct results.
- `pytest pythonpath = ["src"]` configuration so tests run without manual `PYTHONPATH` setup.

### Changed

- `relevant_links` cap in the content extractor raised from 5 to 15. On list pages, the extractor LLM ranks and returns up to 15 item links ordered by query relevance.
- URL deduplication (`ResearchTracker._normalize_url`) now strips common tracking query parameters (`utm_*`, `fbclid`, `gclid`, `_ga`, etc.) before keying URLs, preventing the same page from being scraped multiple times due to tracking suffixes.

### Fixed

- `_find_next_page_url` now handles relative pagination links (e.g. `[Next](/page/2)`) by resolving them against the base URL, and treats `www.example.com` and `example.com` as the same domain when comparing for same-domain validation.
- Fragment-only links (`#section`) and non-navigable schemes (`mailto:`, `javascript:`) are now explicitly excluded from pagination link detection.
- Hub page candidate deduplication: both page-1 and page-2 link collections now apply the same `l not in candidates` guard, preventing duplicate URLs from consuming hub deepening slots.
- `include_domains` entries are normalised at the API boundary, fixing silent failures when callers pass scheme-prefixed or path-suffixed domain strings.
- `extracted_contents` is now explicitly reset in all four branches of the search-mode loop, preventing stale values from leaking between iterations.

## [0.9.0-beta] - 2026-03-11

### Added

- Initial release.
- Deterministic web research pipeline: query generation, search, triage, parallel scrape, coverage evaluation, synthesis.
- Three research modes: open web search, domain-restricted search, direct URL extraction.
- Pluggable search backends: Serper (Google-quality) and DuckDuckGo (zero-config).
- Smart scraping via crawl4ai: static HTML (fast HTTP), JS-rendered pages (Playwright).
- Document extraction via docling: PDF, DOCX, PPTX, XLSX.
- Vision fallback for scanned PDFs and empty JS pages.
- Any LLM provider via LiteLLM: OpenAI, Anthropic, Google Gemini, Mistral, Groq, and more.
- Structured Pydantic v2 output with full source attribution.
- URL validation: skips dead links, paywalls, binary files, blocked domains.
- Circuit breakers to prevent runaway API costs.
