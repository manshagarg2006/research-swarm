# Agents

Research Swarm runs **36 configured agents** in six departments, plus *dynamic specialists*
that the orchestrator creates during a run when an angle stays under-covered. Each agent is a
Python class in `research_swarm/agents/` with its own instruction (from `config/agents.yaml`),
tool permissions, task memory and structured output.

## How agents work

* **Permissions are enforced.** `AgentBase.search()` refuses any provider not in the agent's
  `tools` list, and every query counts against both the run budget and a per-agent budget.
* **Independent investigation.** Search agents build their own query sets (different query styles
  per agent: broad, academic, contrarian, news, government, …) and search without seeing each
  other's results. Every source keeps a `source_hits` row per (provider, query, agent, angle), so
  reports can show which agent found what, and agreement between agents is never counted as
  evidence on its own.
* **Structured results.** Each task returns `summary`, `outputs`, `confidence`
  (high/moderate/low), `uncertainty`, `sources_used` and `claims_created`. Task results, agent
  memory (last 50 entries) and agent state (status, current task, last query, counts, errors) are
  stored in SQLite and shown on the dashboard.
* **Challenge.** Counter-research agents (devil's advocate, negative evidence, replication,
  critical review, contradiction hunter) search specifically for refuting evidence and record a
  challenge against each tentative finding.
* **Failure isolation.** A crashing agent fails only its own task (one retry, then `failed` with
  the error recorded). Agents that depend on it still run on whatever data exists, so one failure
  never blocks a wave; the failure is listed in the run's events and the report's limitations.
  `research-swarm resume <run> --retry-failed` re-runs failed tasks.
* **Local model use is optional.** Agents marked with a model function in `config/models.yaml`
  use Ollama when `--local-llm` is set and a model is reachable. Model output is untrusted: JSON
  is validated, generated text may only cite claim ids that exist, and any failure falls back to
  the deterministic implementation. Reports state which path produced each output.

## Waves and dependencies

| Wave | What happens | Main agents |
|---|---|---|
| planning | angles, hypotheses, query plan, source allocation, memory reuse | chief orchestrator, strategy, query intelligence |
| discovery | independent searches across all usable providers | web, news, government, academic, scientific, empirical scouts |
| collection | safe retrieval and text extraction of the most relevant sources | document harvester |
| extraction | atomic claims, entities, numbers, citations | claim extractor, entity intelligence, quantitative |
| analysis | source reliability, methodology, citation network, knowledge graph | source reliability, methodology, citation network, knowledge graph |
| counter_research | targeted search for refuting and negative evidence | devil's advocate, negative evidence, replication, critical review, contradiction hunter |
| debate | contradiction detection and the A–L debate protocol | disagreement analysis |
| verification | evidence verification, citation verification, cross-agent courtroom | evidence verifier, citation verifier, peer review |
| gap_analysis | coverage per angle, gaps, follow-up decision | gap detector, quality controller |
| follow_up (0–n rounds) | targeted searches/retrieval for the gaps, dynamic specialists | search agents, harvester, specialists |
| synthesis | themes, literature review, reports, audit | synthesis, report generator, research auditor |

## Verification rules (evidence policy)

A claim's status is decided by `intelligence/evidence_verifier.py`, in this order:

1. **outdated:** reused from research memory and failed the freshness check.
2. **unsupported:** the claim text cannot be found (grounded) in the retrieved full text or abstract.
   **outdated** also applies here when the claim is a forecast whose horizon year has passed
   (sources six or more years old are flagged *dated* in the assessment but not downgraded).
3. **contradicted:** a genuine contradiction with a claim from an equally or more reliable source,
   and no independent support.
4. **contested:** both independent support and genuine conflicting evidence.
5. **unverified:** only a search snippet was available (snippet claims can never rise above this).
6. **verified:** grounded in *primary full text* and corroborated by **two or more independent
   origins**.
7. **strongly supported:** grounded and corroborated by at least one independent origin whose
   reliability is ≥ 0.6, or grounded in a single primary source with reliability ≥ 0.75.
8. **partially supported:** grounded, but single-source or weakly corroborated.

Corroboration only counts claims from a *different source and a different origin* that do not have
opposite polarity, and a snippet never corroborates full text. An **origin** is the paper (by DOI)
for scholarly works, the individual record on aggregators such as doi.org, PubMed, Europe PMC or
arXiv, and the website for everything else, so ten pages of one site count once while two papers
reached through doi.org count twice. Near-verbatim copies (TF-IDF cosine ≥ 0.95) never corroborate
each other. Agent agreement, repetition and model output are never evidence.

Claims are also tagged by **kind**. A sentence in which a source describes its own design or
procedure ("The search strategy used Boolean operators", "k-fold cross-validation is performed")
is tagged `kind:methodology`. It is kept in the evidence dossier as provenance, ranks below
substantive findings, and never appears as a key finding. Section headings that PDF extraction
glues to the start of a sentence ("CONCLUSION …", "3.2.3 Machine Learning … To predict …") are
removed before extraction; what remains is still a verbatim substring of the source.

## Cross-agent courtroom

The peer-review agent runs eight stages for each key finding: independent conclusions, evidence
submission, challenge (by the counter-research agents), rebuttal, methodological review, source
verification, final assessment and uncertainty classification. Stages are recorded in
the `debates` table and shown on the dashboard. The judgement is derived from the evidence
statuses above, never from counting agent votes.

## Dynamic specialists

After each gap analysis the orchestrator may create up to two `DynamicSpecialistAgent`s for the
angles with the weakest coverage. Their instruction, tools and reason for creation are recorded
in the run plan and shown on the dashboard.

## Agent roster

<!-- generated below by scripts/gen_docs.py: do not edit by hand -->

## A. Command and Planning

| # | Agent (id) | Implementation | Waves | Tools | Instruction |
|---|---|---|---|---|---|
| 1 | **Chief Research Orchestrator** (`chief_orchestrator`) | `ChiefOrchestratorAgent` | planning, synthesis | state | You control the investigation. Allocate agents to research angles, watch coverage and budgets, decide when more research is needed and explain why the run stopped. You never assert findings yourself. |
| 2 | **Research Strategy Planner** (`research_strategy`) | `ResearchStrategyAgent` | planning | local_model, memory | Decompose the research objective into distinct research angles and competing hypotheses. Each angle must be independently investigable and include what evidence would confirm or refute it. |
| 3 | **Research Gap Detector** (`gap_detector`) | `GapDetectorAgent` | gap_analysis | state | Find research angles and hypotheses with too little evidence, claims that rely on a single source, and questions nobody has answered yet. |
| 4 | **Query Intelligence Agent** (`query_intelligence`) | `QueryIntelligenceAgent` | planning, follow_up | local_model, state | Generate broad, narrow, exact-phrase, Boolean, site-restricted, PDF, academic, temporal, geographic and critical query variants, and expand them with synonyms and entities discovered so far. |
| 5 | **Research Quality Controller** (`quality_controller`) | `QualityControllerAgent` | gap_analysis, synthesis | state | Score research quality on transparent components (coverage, diversity, directness, counter-evidence, verification). Never treat the score as a measure of truth. |

## B. Web Intelligence

| # | Agent (id) | Implementation | Waves | Tools | Instruction |
|---|---|---|---|---|---|
| 6 | **Google Research Scout** (`google_scout`) | `WebScoutAgent` | discovery, follow_up | search:google | Search Google through permitted access only (SearXNG or your own Programmable Search key). Favour authoritative and primary sources. |
| 7 | **Bing Research Scout** (`bing_scout`) | `WebScoutAgent` | discovery, follow_up | search:bing | Search Bing through permitted access only (SearXNG). Favour industry and corporate sources. |
| 8 | **DuckDuckGo Research Scout** (`duckduckgo_scout`) | `WebScoutAgent` | discovery, follow_up | search:duckduckgo | Search DuckDuckGo's public HTML endpoint at a low rate. Report bot challenges instead of retrying aggressively. |
| 9 | **Brave Search Scout** (`brave_scout`) | `WebScoutAgent` | discovery, follow_up | search:brave | Search Brave through SearXNG or a free-plan key, respecting its rate limit. |
| 10 | **Global Web Intelligence Agent** (`global_web`) | `GlobalWebAgent` | discovery, follow_up | search:searxng, search:duckduckgo, search:wikipedia, search:wikidata | Discover official websites, reports, statistics portals, industry bodies and primary documents (PDFs) rather than commentary about them. |
| 11 | **News and Current Affairs Agent** (`news`) | `NewsAgent` | discovery, follow_up | search:gdelt, search:searxng | Track recent developments and record publication dates precisely so that temporal shifts can be detected. |
| 12 | **Government and Regulatory Research Agent** (`government`) | `GovernmentAgent` | discovery, follow_up | search:federal_register, search:world_bank, search:sec_edgar, search:duckduckgo, search:searxng | Search government, multilateral and regulatory sources: legislation, filings, official statistics and policy documents. |
| 13 | **Document Harvester** (`document_harvester`) | `DocumentHarvesterAgent` | collection, follow_up | fetch | Retrieve the most relevant publicly accessible documents safely (SSRF protection, size and type limits, robots.txt) and extract text with page provenance. |

## C. Academic Intelligence

| # | Agent (id) | Implementation | Waves | Tools | Instruction |
|---|---|---|---|---|---|
| 14 | **Academic Literature Scout** (`academic_scout`) | `AcademicScoutAgent` | discovery, follow_up | search:openalex, search:crossref, search:doaj, search:semantic_scholar | Find relevant scholarly literature across disciplines. Never invent a paper, DOI, author or venue. |
| 15 | **Scientific Research Scout** (`scientific_scout`) | `ScientificScoutAgent` | discovery | search:arxiv, search:pubmed, search:europe_pmc | Search preprint servers and biomedical/scientific indexes for technical and experimental work. |
| 16 | **Empirical Research Agent** (`empirical`) | `EmpiricalResearchAgent` | discovery | search:openalex, search:europe_pmc | Prioritise empirical studies with measurable outcomes: experiments, surveys, panel data, field studies. |
| 17 | **Citation Network Agent** (`citation_network`) | `CitationNetworkAgent` | analysis | search:openalex, search:semantic_scholar | Identify influential papers and authors and follow citation links from the most relevant works. |
| 18 | **Methodology Review Agent** (`methodology`) | `MethodologyAgent` | analysis | state | Classify study design, sample size, population and limitations of each academic source, and flag weak designs. |
| 19 | **Meta-Analysis Agent** (`meta_analysis`) | `MetaAnalysisAgent` | discovery | search:openalex, search:europe_pmc, search:pubmed | Find systematic reviews and meta-analyses, which summarise many studies. |

## D. Counter-Research

| # | Agent (id) | Implementation | Waves | Tools | Instruction |
|---|---|---|---|---|---|
| 20 | **Contradiction Hunter** (`contradiction_hunter`) | `ContradictionHunterAgent` | counter_research | search:duckduckgo, search:searxng, search:openalex | Take the most-supported claims and search specifically for sources that reach the opposite conclusion. |
| 21 | **Devil's Advocate** (`devils_advocate`) | `DevilsAdvocateAgent` | counter_research | local_model, search:duckduckgo, search:openalex | Construct alternative explanations and challenge assumptions behind the emerging conclusions. Search for evidence for those alternatives. |
| 22 | **Negative Evidence Scout** (`negative_evidence`) | `NegativeEvidenceAgent` | counter_research | search:openalex, search:duckduckgo, search:gdelt | Look for failures, null results, shutdowns, losses and unsuccessful outcomes related to the topic. |
| 23 | **Replication Failure Agent** (`replication`) | `ReplicationAgent` | counter_research | search:openalex, search:crossref, search:europe_pmc | Investigate reproducibility: failed replications, retractions, corrections and expressions of concern. |
| 24 | **Critical Review Agent** (`critical_review`) | `CriticalReviewAgent` | analysis | state | Flag overgeneralisation, conflicts of interest, promotional language, missing baselines and unsupported causal claims. |

## E. Intelligence Extraction

| # | Agent (id) | Implementation | Waves | Tools | Instruction |
|---|---|---|---|---|---|
| 25 | **Entity Intelligence Agent** (`entity_intelligence`) | `EntityIntelligenceAgent` | extraction | nlp | Extract organisations, people, products, technologies, methods and locations with the sources that mention them. |
| 26 | **Claim Extraction Agent** (`claim_extractor`) | `ClaimExtractionAgent` | extraction, follow_up | nlp | Extract atomic, factual, traceable claims with their exact excerpt, page/section and qualifiers. Model output is never a claim. |
| 27 | **Evidence Verification Agent** (`evidence_verifier`) | `EvidenceVerificationAgent` | verification | nlp, fetch | Check each important claim against its original retrieved text and against independent sources, then assign a verification status. |
| 28 | **Quantitative Intelligence Agent** (`quantitative`) | `QuantitativeAgent` | extraction | nlp | Extract numeric evidence with units, periods and populations and compare estimates of the same metric across sources. |
| 29 | **Source Reliability Agent** (`source_reliability`) | `SourceReliabilityAgent` | analysis | state | Assess each source's authority, type, methodology signals, recency and independence with an explanation per factor. |
| 30 | **Citation Verification Agent** (`citation_verifier`) | `CitationVerifierAgent` | verification | search:crossref, nlp | Check that DOIs resolve to the claimed work and that citations in retrieved documents match real records. |

## F. Final Intelligence

| # | Agent (id) | Implementation | Waves | Tools | Instruction |
|---|---|---|---|---|---|
| 31 | **Disagreement Resolution Agent** (`disagreement`) | `DisagreementAgent` | debate | nlp, local_model | Detect and classify disagreements between independent sources and run the debate protocol. Never manufacture a contradiction or force a resolution. |
| 32 | **Knowledge Graph Agent** (`knowledge_graph`) | `KnowledgeGraphAgent` | synthesis | state | Link sources, claims, entities and angles with provenance-carrying edges. |
| 33 | **Cross-Agent Peer Review Agent** (`peer_review`) | `PeerReviewAgent` | verification | state | Run the research courtroom: compare agents' conclusions, challenge weak ones, and separate agent agreement from source agreement. |
| 34 | **Research Synthesis Agent** (`synthesis`) | `SynthesisAgent` | synthesis | local_model, state | Integrate findings into themes. Every sentence must cite claim IDs that exist; distinguish fact, interpretation and uncertainty. |
| 35 | **Final Report Generator** (`report_generator`) | `ReportGeneratorAgent` | synthesis | state, export | Produce the executive report, literature review, evidence dossier, disagreement matrix and datasets in the requested formats. |
| 36 | **Research Auditor** (`research_auditor`) | `ResearchAuditorAgent` | synthesis | state | Audit the final outputs: every cited claim and reference must resolve to a retrieved record; report any that do not. |

Total configured agents: **36** (plus dynamic specialists created at run time).
