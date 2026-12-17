# Security model

Research Swarm reads untrusted content from the open web and runs on your machine. The design
assumes **every retrieved page, document, search result and model output is hostile data**.

## Network and retrieval (`ingestion/fetcher.py`, `utils/security.py`)

| Threat | Control |
|---|---|
| SSRF to local services, cloud metadata, LAN | Only `http`/`https`; no credentials in URLs; host resolved and rejected if **any** address is private, loopback, link-local, CGNAT, multicast, reserved or unspecified (IPv4 and IPv6); `localhost` and metadata host names blocked. |
| Redirect to an internal address | Redirects are followed manually (max 5) and every hop is validated again. |
| Huge or endless responses | Streaming download with a byte cap (`ingestion.max_document_mb`, default 25 MB), `Content-Length` pre-check, timeouts. |
| Disguised executables / wrong types | Type decided from magic bytes plus declared MIME; executables, non-Office archives and other binary content are refused even if labelled as text. |
| Crawling where not allowed | `robots.txt` honoured for every retrieval; documents blocked by it are reported as `blocked_robots`. |
| CAPTCHA / bot walls / paywalls | Never bypassed. Challenged providers are marked `blocked` for the session and reported. No login, cookie reuse or proxy rotation. |
| Malformed documents crashing native parsers | PDFs are parsed in a child process with a CPU limit and timeout; a crash costs that document only (pypdf fallback). Text per document is capped (`security.max_text_chars_per_document`). |

## Prompt injection and instruction handling

* Retrieved text is **never executed** and never treated as an instruction. Code in documents is
  never run.
* Documents are scanned for instruction-like text (patterns such as "ignore previous instructions",
  "disregard the system…", "you are now a…", "act as a…", "system prompt", "new instructions:",
  "do not tell the user", and `<system>`/`<assistant>` tags). Matches are flagged on the document and
  in events. Pattern matching cannot catch every paraphrase; the other layers below do not depend on it.
* Sentences that look like instructions are excluded from claim extraction, so they cannot become
  findings.
* When a local model is used, retrieved text is truncated, defanged (role tags removed,
  instruction-like phrases wrapped as `[possible injected instruction: …]`), placed inside
  `<data>` delimiters and preceded by a note that the content is untrusted data.
* Model output is validated: JSON is parsed strictly, generated paragraphs may only cite claim ids
  that exist, and anything invalid falls back to deterministic processing. Models never call tools.

## Secrets and privacy

* No API key is required or read for paid services. The optional free-tier keys
  (`GOOGLE_CSE_KEY`, `BRAVE_API_KEY`, `OPENALEX_API_KEY`) are read from the environment only.
* Logs pass through a redaction filter that masks key-like values, bearer tokens and URL
  credentials. Child processes do not inherit `*_API_KEY`, `*_TOKEN` or `*_SECRET` variables.
* The User-Agent identifies the software; a contact address is added only if you configure one.
* Research data stays local: `data/research_swarm.db` and `runs/`.

## Dashboard

* Binds to `127.0.0.1` by default and has **no authentication**. Do not expose it to a network
  (the Docker compose file also binds to 127.0.0.1).
* All source-derived text is HTML-escaped in the browser; only `http(s)` links are rendered.
* Report downloads are confined to the run's report folder (path traversal is rejected).
* Inputs are validated with pydantic (lengths, ranges).

## Responsible research

* Claims about people are labelled with their evidence status like any other claim. Unverified
  personal allegations are never presented as facts; the investigative mode uses only lawful public
  sources and the same verification rules.
* Model downloads are never started without confirmation.

## Reporting a vulnerability

See [`../SECURITY.md`](../SECURITY.md).
