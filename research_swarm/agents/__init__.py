"""Agent implementations and the class registry used by the orchestrator."""

from __future__ import annotations

from .academic_researcher import AcademicScoutAgent, MetaAnalysisAgent
from .citation_network import CitationNetworkAgent
from .citation_verifier import CitationVerifierAgent
from .claim_extractor import ClaimExtractionAgent
from .counter_research import ContradictionHunterAgent, CriticalReviewAgent
from .devil_advocate import DevilsAdvocateAgent
from .disagreement import DisagreementAgent
from .dynamic import DynamicSpecialistAgent
from .empirical_researcher import EmpiricalResearchAgent
from .entity_intelligence import EntityIntelligenceAgent
from .evidence_verifier import EvidenceVerificationAgent
from .gap_detector import GapDetectorAgent
from .knowledge_graph import KnowledgeGraphAgent
from .methodology import MethodologyAgent
from .negative_evidence import NegativeEvidenceAgent
from .peer_review import PeerReviewAgent
from .planner import ChiefOrchestratorAgent
from .quality_auditor import QualityControllerAgent, ResearchAuditorAgent
from .quantitative import QuantitativeAgent
from .query_intelligence import QueryIntelligenceAgent
from .replication import ReplicationAgent
from .report_generator import ReportGeneratorAgent
from .research_strategy import ResearchStrategyAgent
from .scientific_researcher import ScientificScoutAgent
from .source_reliability import SourceReliabilityAgent
from .synthesis import SynthesisAgent
from .web_researcher import DocumentHarvesterAgent, GlobalWebAgent, GovernmentAgent, NewsAgent, WebScoutAgent

AGENT_CLASSES = {cls.__name__: cls for cls in (
    ChiefOrchestratorAgent, ResearchStrategyAgent, GapDetectorAgent, QueryIntelligenceAgent, QualityControllerAgent,
    WebScoutAgent, GlobalWebAgent, NewsAgent, GovernmentAgent, DocumentHarvesterAgent, AcademicScoutAgent,
    ScientificScoutAgent, EmpiricalResearchAgent, CitationNetworkAgent, MethodologyAgent, MetaAnalysisAgent,
    ContradictionHunterAgent, DevilsAdvocateAgent, NegativeEvidenceAgent, ReplicationAgent, CriticalReviewAgent,
    EntityIntelligenceAgent, ClaimExtractionAgent, EvidenceVerificationAgent, QuantitativeAgent, SourceReliabilityAgent,
    CitationVerifierAgent, DisagreementAgent, KnowledgeGraphAgent, PeerReviewAgent, SynthesisAgent, ReportGeneratorAgent,
    ResearchAuditorAgent, DynamicSpecialistAgent)}

__all__ = ["AGENT_CLASSES"]
