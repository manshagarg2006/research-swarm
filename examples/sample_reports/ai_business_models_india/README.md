# Sample reports: AI business models and India

Unedited output of the live acceptance run `20261216-170454-identify-emerging-ai-business-mo-b024`
(deep mode, local model `gemma4:latest`, no SearXNG) on 2026-12-16. The run was paused and resumed
during discovery. The reports were re-exported with the final code (`research-swarm export`).

| File | What it is |
|---|---|
| `executive_report.{md,html,pdf,docx}` | the main report: answer, findings, coverage audit, methodology, quality score, references |
| `literature_review.{md,html}` | studies by theme |
| `evidence_dossier.md` | every claim with source, page/section, verification status and reasoning |
| `disagreement_matrix.md`, `disagreements.json`, `debate_matrix.csv` | empty: no genuine contradictions were found in this run |
| `searches.csv` | every search with provider, query, status and result count, failures included |
| `citations.csv`, `metrics.csv`, `themes.json`, `audit.json` | in-text citations, extracted numbers, themes, citation audit |
| `intelligence_dataset.xlsx` | sources, claims, entities and searches as spreadsheet tabs |
| `final_checkpoint_state.json`, `checkpoints.log.txt` | the run's last checkpoint and its checkpoint log (the pause is entry 13) |

Large files (claims CSV, sources JSON, the full JSON dataset, the dossier PDF) were left out to
keep the repository small. Running the same command regenerates them.

Read the README's *Acceptance run* section for an assessment of this output. In short: it is well
grounded and traceable but only loosely on-topic, because no general web engine was configured.
Quoted text in these files comes from third-party sources and remains theirs.
