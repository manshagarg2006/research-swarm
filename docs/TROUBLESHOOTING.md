# Troubleshooting

**`research-swarm doctor` is the first step.** It reports Python, hardware profile, Ollama, models,
OCR, PyMuPDF and every provider's configuration. `doctor --network` sends one query to each provider.

| Symptom | Cause and fix |
|---|---|
| `duckduckgo blocked: HTTP 202 challenge` | DuckDuckGo challenges automated clients from some networks. This is reported, not bypassed. Use a self-hosted SearXNG for general web search (docs/INSTALLATION.md §4). |
| `google/bing/brave/searxng: unconfigured` | No keyless API exists; configure SearXNG (or your own free-tier Google/Brave key). The run continues with the other providers and the report lists these as not searched. |
| `semantic_scholar rate_limited (HTTP 429)` | Its keyless pool is shared and often saturated. Other academic providers continue. Retry later. |
| `gdelt rate_limited` or `Server disconnected` | GDELT throttles bursts. The client limit is 10/min; transient errors are retried once more, then reported. |
| `sec_edgar blocked (HTTP 403)` | SEC requires a contact address in the User-Agent: set `RS_APP__CONTACT_EMAIL=you@example.com`. |
| `local model requested but unavailable` | Ollama is not running (`ollama serve`) or no model is installed (`ollama list`). The run continues deterministically. |
| Local model output rejected ("truncated", "invalid JSON") | Slow or verbose models can hit token limits. The step falls back to deterministic processing and the event log says why. Try a different `--model`. |
| Model calls are slow | Each call can take 10–60 s on 7–9B models. Use `--profile lightweight`, a smaller model, or run without `--local-llm`. |
| `PyMuPDF worker failed (signal 11)` | A PDF crashed the native parser. It ran in an isolated process, so only that document fell back to pypdf. |
| Scanned PDFs have no text (`ocr_unavailable`) | Install tesseract: `brew install tesseract`. |
| PDF report missing (activity feed: `could not write executive_report.pdf`) | Install the optional extra: `pip install -e ".[pdf]"`. |
| A run shows `running` but nothing happens | The process was killed or crashed. `research-swarm status` notes inactivity; run `research-swarm resume RUN_ID`. |
| Few claims extracted | Most sources were snippet-only (paywalls, 403s, robots.txt). See the "Documents" line of the coverage audit; increase `--max-documents` or add open-access sources. |
| Quality score capped at 60 | Fewer than 10 sources contributed claims; the score is capped so a thin corpus cannot look strong. |
| Dashboard port in use | `research-swarm dashboard --port 8790`. |
| `database is locked` | Two processes write heavily at once. SQLite WAL handles normal use; avoid running many runs in parallel on one database. |
