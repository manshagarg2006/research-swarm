# Search sources

No provider requires a paid key. Every provider's status is recorded per query (`ok`, `empty`,
`unconfigured`, `rate_limited`, `blocked`, `unavailable`, `error`) and the executive report's
*Search coverage audit* lists, for every provider, whether it was searched, how many queries
succeeded and every failure. **A provider that was not configured or not reachable is never
reported as searched.**

## Behaviour

* **Rate limits** are enforced client-side per provider (table below). HTTP 429 → `rate_limited`
  for the session (with `Retry-After` honoured for retries); HTTP 403/bot challenge → `blocked`
  for the session. After four failed requests (network errors or HTTP 5xx after retries) a provider
  is `unavailable` for the rest of the session.
* **CAPTCHAs and bot challenges are never solved or bypassed.** DuckDuckGo answers automated
  clients from some networks with an HTTP 202 challenge; the client then tries the lite endpoint
  once and otherwise reports `blocked`.
* **Caching:** results are cached in SQLite for 72 h (`search.cache_ttl_hours`).
* **Normalisation:** every result becomes a source record with canonical URL, DOI (normalised),
  title, authors, year, venue, publication type, abstract (OpenAlex inverted indexes are
  reconstructed), citation count, open-access URL and provenance (provider, query, rank, agent,
  angle, retrieval time). Sources are de-duplicated by DOI, then canonical URL, and merged keeping
  the richest value for each field.
* **robots.txt** is respected for document retrieval (`search.respect_robots_txt`).
* **User-Agent** is `ResearchSwarm/0.1 (+project URL)`. Set `app.contact_email` (or
  `RS_APP__CONTACT_EMAIL`) to add a contact address. SEC EDGAR requires one and returns 403 without it.

## General web search: what works without paying

Major engines do not offer free, keyless APIs, and scraping their result pages violates their
terms. Options, in order of preference:

1. **Self-hosted SearXNG** (free, open source). `docker compose --profile searxng up -d`
   with the included `docker-compose.yml`, then set `search.searxng_url: http://127.0.0.1:8888`.
   This enables the `searxng`, `google`, `bing` and `brave` providers (through SearXNG's engines).
2. **DuckDuckGo HTML endpoint**: keyless, but may be challenged (see above).
3. **Free-tier keys you own** (optional): Google Programmable Search (`GOOGLE_CSE_KEY` +
   `GOOGLE_CSE_CX`, 100 queries/day) and Brave Search free plan (`BRAVE_API_KEY`). These are never
   required; without them the providers report `unconfigured`.

Academic, reference, news and government sources (OpenAlex, Crossref, arXiv, Semantic Scholar,
PubMed, Europe PMC, DOAJ, Wikipedia, Wikidata, GDELT, Federal Register, World Bank, SEC EDGAR)
are keyless public APIs.

## Not implemented

CORE, Google Scholar, OECD, UN data portals, company registries and patent offices are not
implemented: Google Scholar forbids automated access; CORE needs a (free) key and registration;
the others need per-portal adapters. See the roadmap in the README.

## Provider registry (`config/search_sources.yaml`)

<!-- generated below by scripts/gen_docs.py: do not edit by hand -->

| Provider | Kind | Access | Client rate limit (req/min) | Enabled | Terms / notes |
|---|---|---|---|---|---|
| `duckduckgo` | web | Public HTML endpoint html.duckduckgo.com/html (no key) | 8 | yes | Personal, low-volume use. Bot challenges are reported, never bypassed. |
| `searxng` | web | Self-hosted SearXNG JSON API (set search.searxng_url) | 30 | yes | Your own instance; upstream engines' terms apply. |
| `google` | web | Via your SearXNG instance (engines=google), or Google Programmable Search JSON API with your own free-tier key (env GOOGLE_CSE_KEY + GOOGLE_CSE_CX) | 10 | yes | No scraping of google.com result pages. Free tier: 100 queries/day. |
| `bing` | web | Via your SearXNG instance (engines=bing). The Bing Web Search API was retired by Microsoft in 2025. | 10 | yes | No scraping of bing.com result pages. |
| `brave` | web | Via your SearXNG instance (engines=brave), or Brave Search API with your own free-plan key (env BRAVE_API_KEY) | 10 | yes | Free plan is rate limited (1 query/second). |
| `wikipedia` | reference | MediaWiki Action API, en.wikipedia.org/w/api.php (no key) | 60 | yes | CC BY-SA content; identify client in User-Agent. |
| `wikidata` | reference | Wikidata wbsearchentities API (no key) | 60 | yes | CC0 data. |
| `openalex` | academic | api.openalex.org/works (no key; optional free key env OPENALEX_API_KEY) | 60 | yes | CC0 metadata. Daily request budget applies. |
| `crossref` | academic | api.crossref.org/works (no key) | 40 | yes | Metadata free to reuse; polite pool with contact email. |
| `arxiv` | academic | export.arxiv.org/api/query Atom feed (no key) | 15 | yes | One request every 3 seconds. |
| `semantic_scholar` | academic | api.semanticscholar.org/graph/v1 (no key; shared unauthenticated pool, frequently rate limited) | 10 | yes | Semantic Scholar API licence; 429s are expected without a key. |
| `pubmed` | academic | NCBI E-utilities esearch + esummary (no key) | 20 | yes | Max 3 requests/second without key. |
| `europe_pmc` | academic | ebi.ac.uk/europepmc/webservices/rest/search (no key) | 40 | yes | Free; open-access subset reusable per article licence. |
| `doaj` | academic | doaj.org/api/search/articles (no key) | 20 | yes | CC0 metadata. |
| `gdelt` | news | GDELT DOC 2.0 API api.gdeltproject.org/api/v2/doc/doc (no key) | 10 | yes | Free; one request every 5 seconds recommended. |
| `federal_register` | government | federalregister.gov/api/v1/documents.json (no key) | 30 | yes | US public domain. |
| `world_bank` | government | World Bank Documents & Reports API search.worldbank.org/api/v2/wds (no key) | 30 | yes | World Bank terms of use (mostly CC BY 4.0). |
| `sec_edgar` | government | efts.sec.gov/LATEST/search-index full-text search (no key, User-Agent with contact required) | 30 | yes | Max 10 requests/second; SEC asks for a contact address in User-Agent (app.contact_email). |
