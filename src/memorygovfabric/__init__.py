"""MemoryGovFabric — governed agent memory with provenance and value estimation.

Product-first P1 (see docs/ROADMAP.md). The governance path is complete; causal
credit ships two estimators, with the doubly-robust, paired-replay and amortized
ones due at P4.

    from memorygovfabric import MemoryFabric

    fabric = MemoryFabric("memory.db")
    ep  = fabric.start_episode("agent-a", task_id="onboard-42", context={"team": "sales"})
    mid = fabric.remember("agent-a", "Email follow-up beats calling after a failed onboarding.")
    fabric.validate(mid, actor="reviewer")
    hits = fabric.retrieve("agent-a", "how to follow up?", episode_id=ep.id)
    fabric.record_outcome(ep.id, outcome=1.0, verifier_id="env")
    print(fabric.explain(mid).narrative())
"""

__stability__ = "stable"

from .estimators import (
    IPSEstimator as IPSEstimator,
    NaiveUsageEstimator as NaiveUsageEstimator,
    ValueEstimator as ValueEstimator,
)
from .answerability import ParameterEquivalences as ParameterEquivalences
from .advisory import (
    ReadOnlyAdvisoryDecision as ReadOnlyAdvisoryDecision,
    ReadOnlyAdvisoryPolicy as ReadOnlyAdvisoryPolicy,
    assess_read_only_advisory as assess_read_only_advisory,
)
from .authorization_receipt import (
    AuthorizationProofReceipt as AuthorizationProofReceipt,
    AuthorizationReceiptVerification as AuthorizationReceiptVerification,
    issue_authorization_receipt as issue_authorization_receipt,
    verify_authorization_receipt as verify_authorization_receipt,
)
from .eventlog import EventLog as EventLog
from .events import Event as Event, EventType as EventType
from .decision_records import (
    DecisionEdge as DecisionEdge,
    DecisionEdgeError as DecisionEdgeError,
    DecisionGraph as DecisionGraph,
    DecisionImpact as DecisionImpact,
    DecisionReevaluationReceipt as DecisionReevaluationReceipt,
    DecisionAlternativeAssessment as DecisionAlternativeAssessment,
    DecisionAlternativeView as DecisionAlternativeView,
    DecisionLedger as DecisionLedger,
    DecisionOption as DecisionOption,
    DecisionRecord as DecisionRecord,
    DecisionStatusTransition as DecisionStatusTransition,
    DecisionTransitionError as DecisionTransitionError,
    EvidenceVersion as EvidenceVersion,
    SeenExposure as SeenExposure,
)
from .evidence_status import (
    DecisionReadiness as DecisionReadiness,
    EvidenceValidity as EvidenceValidity,
    RetrievalAssessment as RetrievalAssessment,
    RetrievalRanking as RetrievalRanking,
)
from .explain import Explanation as Explanation
from .exposure import (
    AlwaysExposePolicy as AlwaysExposePolicy,
    Candidate as Candidate,
    EpsilonGreedyPolicy as EpsilonGreedyPolicy,
    ExposureDecision as ExposureDecision,
    ExposurePolicy as ExposurePolicy,
    TopKPolicy as TopKPolicy,
)
from .fabric import (
    FabricError,
    HealthReport as HealthReport,
    MemoryFabric,
    NotFound,
    PolicyViolation,
    RevisionConflictError,
    RetrievalResult,
    TenantView as TenantView,
)
from .federation import (
    FederationSummary as FederationSummary,
    OfferResult as OfferResult,
    PropagationResult as PropagationResult,
    describe as describe,
    offer as offer,
    offer_many as offer_many,
    propagate_retraction as propagate_retraction,
)
from .identity import (
    DEFAULT_TENANT as DEFAULT_TENANT,
    InMemoryRevocations as InMemoryRevocations,
    RevocationStore as RevocationStore,
    SqliteRevocations as SqliteRevocations,
    ROLE_AGENT,
    ROLE_AUDITOR,
    ROLE_OPERATOR,
    Credential,
    IdentityError,
    Principal,
    PrincipalRegistry,
    new_tenant_id as new_tenant_id,
)
from .governance import (
    Firewall as Firewall,
    FirewallRuling as FirewallRuling,
    RetentionPolicy as RetentionPolicy,
    SensitiveDataDetector as SensitiveDataDetector,
)
from .lineage import LineageGraph as LineageGraph, LineageView as LineageView
from .model import (
    SCHEMA_VERSION,
    WEAK_BASES as WEAK_BASES,
    FirewallDecision as FirewallDecision,
    LifecycleState,
    Memory,
    MemoryStats as MemoryStats,
    MemoryType,
    Provenance as Provenance,
    ProvenanceMethod as ProvenanceMethod,
    Scope,
    SecurityClass as SecurityClass,
    ValueEstimate as ValueEstimate,
    WithdrawalBasis,
)
from .projections import Episode as Episode, Projection as Projection
from .relevance import (
    CONTRACT_VERSION as CONTRACT_VERSION,
    MISSING as MISSING,
    ContextPackage as ContextPackage,
    ContextSnapshot as ContextSnapshot,
    ReasonCode as ReasonCode,
    RelevanceAssessment as RelevanceAssessment,
    RelevanceEvidence as RelevanceEvidence,
    RelevanceLabel as RelevanceLabel,
    SelectionDecision as SelectionDecision,
)
from .requirement_graph import (
    AllOfRequirement as AllOfRequirement,
    AnyOfRequirement as AnyOfRequirement,
    ClaimRequirement as ClaimRequirement,
    IndependentSourcesRequirement as IndependentSourcesRequirement,
    RequirementGraph as RequirementGraph,
    RequirementGraphError as RequirementGraphError,
    RuleReference as RuleReference,
    TemporalRequirement as TemporalRequirement,
    minimal_missing_evidence_sets as minimal_missing_evidence_sets,
    parse_requirement_graph as parse_requirement_graph,
    requirement_atom_keys as requirement_atom_keys,
)
from .service import MemoryService, Session
from .session import AgentSession, SessionClosed as SessionClosed
from .vectors import Embedder, HashingEmbedder as HashingEmbedder, VectorIndex as VectorIndex

__version__ = "0.21.0"

# The public surface is this short list. To block an action on a withdrawn fact
# you need only `memorygovfabric.guard`. Names imported above `as` themselves were
# listed here before 0.21; they still import, but new code should take them from
# the module that defines them.
__all__ = [
    "MemoryFabric",
    "RetrievalResult",
    "Memory",
    "MemoryType",
    "Scope",
    "LifecycleState",
    "WithdrawalBasis",
    "FabricError",
    "NotFound",
    "PolicyViolation",
    "RevisionConflictError",
    "IdentityError",
    "MemoryService",
    "Session",
    "AgentSession",
    "Principal",
    "Credential",
    "PrincipalRegistry",
    "ROLE_AGENT",
    "ROLE_OPERATOR",
    "ROLE_AUDITOR",
    "Embedder",
    "SCHEMA_VERSION",
    "__version__",
]


# Lets the old research-package import paths keep working (with a DeprecationWarning, until
# 2027-03-31) when memorygovfabric-labs is installed, and fail with an install hint when it is
# not. Placed last so it never shadows a name this module legitimately defines.
from ._labs_redirect import install as _install_labs_redirect  # noqa: E402

_install_labs_redirect()
