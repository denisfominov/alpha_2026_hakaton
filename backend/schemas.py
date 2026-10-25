from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Provenance(str, Enum):
    FACT = "fact"
    BANK = "bank"
    MODEL = "model"
    HYPOTHESIS = "hypothesis"


class SourceRef(BaseModel):
    kind: str
    ref: str
    quote: str | None = None
    url: str | None = None


class Feature(BaseModel):
    name: str
    value: str | float | bool | None
    source: SourceRef
    confidence: float = 1.0


class Claim(BaseModel):
    text: str
    provenance: Provenance
    sources: list[SourceRef] = []
    confidence: float | None = None


class Sensitivity(BaseModel):
    factor: str
    weight: float = Field(ge=0, le=1)
    provenance: Provenance = Provenance.FACT
    scope: str = "company"
    reasons: list[str] = []
    sources: list[SourceRef] = []


class IndustryShare(BaseModel):
    industry: str
    label: str | None = None
    share: float


class IndustryPosition(BaseModel):
    scope: str
    key: str
    rank: int | None = None
    peers: int
    revenue_share_in_sample: float | None = None


class Counterparty(BaseModel):
    uid: str
    amount: float
    count: int
    share: float
    known: bool
    okved_code: str | None = None
    okved_name: str | None = None
    region: str | None = None


class CounterpartyFlow(BaseModel):
    direction: str
    total_amount: float
    total_count: int
    counterparties: int
    intra_group_amount: float = 0
    known_share: float
    top1_share: float | None = None
    hhi: float | None = None
    top: list[Counterparty] = []
    industries: list[IndustryShare] = []


class GroupMember(BaseModel):
    uid: str
    okved_code: str | None = None
    okved_name: str | None = None
    region: str | None = None
    revenue: float | None = None
    revenue_share: float | None = None
    is_client: bool = False
    role: str
    role_basis: str
    internal_received: float = 0
    internal_paid: float = 0


class InternalFlow(BaseModel):
    payer: str
    beneficiary: str
    amount: float
    count: int


class GroupInfo(BaseModel):
    group_id: str
    size: int
    revenue: float | None = None
    is_large: bool = False
    clients: int = 0
    industries: list[IndustryShare] = []
    regions: list[str] = []
    members: list[GroupMember] = []
    internal_amount: float = 0
    internal_flows: list[InternalFlow] = []
    incoming: CounterpartyFlow | None = None
    outgoing: CounterpartyFlow | None = None


class RelatedCompany(BaseModel):
    uid: str
    via: str
    shared_persons: int = 0
    same_group: bool = False
    okved_code: str | None = None
    region: str | None = None


class CompanyProfile(BaseModel):
    uid: str
    group_id: str | None = None
    client_type: str | None = None
    is_client: bool = False
    okved_code: str | None = None
    okved_name: str | None = None
    okved2: str | None = None
    industry: str | None = None
    industry_label: str | None = None
    region: str | None = None
    city: str | None = None
    revenue: float | None = None
    group_revenue: float | None = None
    is_large: bool = False
    products: list[str] = []
    trade_countries: list[str] = []
    features: list[Feature] = []
    group: GroupInfo | None = None
    positions: list[IndustryPosition] = []
    incoming: CounterpartyFlow | None = None
    outgoing: CounterpartyFlow | None = None
    related: list[RelatedCompany] = []
    hypotheses: list[Claim] = []
    sensitivities: list[Sensitivity] = []
    data_gaps: list[str] = []


class NewsItem(BaseModel):
    id: str
    source: str
    source_type: str = "news"
    url: str | None = None
    title: str
    text: str
    published_at: datetime | None = None
    event_type: str | None = None
    okved_prefixes: list[str] = []
    regions: list[str] = []
    countries: list[str] = []
    factors: list[str] = []
    key_facts: list[str] = []


class Direction(str, Enum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    MIXED = "mixed"
    UNCLEAR = "unclear"


class FactorEffect(BaseModel):
    factor: str
    direction: Direction
    mechanism: str


class EventAnalysis(BaseModel):
    business_relevance: float = Field(ge=0, le=1)
    summary: str
    event_type: str
    scope: str
    horizon: str
    facts: list[str] = []
    actors: list[str] = []
    effects: list[FactorEffect] = []
    uncertainty: list[str] = []


class AnalyticsPassage(BaseModel):
    id: str
    document: str
    title: str | None = None
    published_at: datetime | None = None
    text: str
    url: str | None = None
    factors: list[str] = []
    score: float | None = None

    def source(self):
        return SourceRef(kind="alfa_analytics", ref=self.id, quote=self.text[:300], url=self.url)


class MatchedFactor(BaseModel):
    factor: str
    contribution: float
    news_weight: float
    company_weight: float
    idf: float
    scope: str
    provenance: Provenance
    news_hits: list[str] = []


class NewsMatch(BaseModel):
    news_id: str
    company_uid: str
    score: float
    title: str
    url: str | None = None
    source: str
    sources: list[str] = []
    published_at: datetime | None = None
    freshness: float
    factors: list[MatchedFactor] = []


class Impact(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ToolCall(BaseModel):
    name: str
    args: dict = {}
    why: str | None = None


class AgentPlan(BaseModel):
    goal: str
    tool_calls: list[ToolCall] = []


class InsightDraft(BaseModel):
    relevance: float = Field(ge=0, le=1)
    impact: Impact
    impact_reason: str
    what_happened: list[Claim]
    why_it_matters: list[Claim]
    risks: list[Claim] = []
    opportunities: list[Claim] = []
    actions: list[Claim] = []
    bank_view: list[Claim] = []


class Insight(BaseModel):
    company_uid: str
    news_ids: list[str]
    relevance: float = Field(ge=0, le=1)
    impact: Impact
    what_happened: list[Claim]
    why_it_matters: list[Claim]
    risks: list[Claim] = []
    opportunities: list[Claim] = []
    actions: list[Claim] = []
    bank_view: list[Claim] = []
    impact_reason: str | None = None
    trace_id: str | None = None


class SourceView(BaseModel):
    kind: str
    ref: str
    title: str | None = None
    url: str | None = None
    quote: str | None = None


class ClaimView(BaseModel):
    text: str
    provenance: Provenance
    confidence: float | None = None
    sources: list[SourceView] = []


class NewsLink(BaseModel):
    source: str
    title: str
    url: str | None = None
    published_at: datetime | None = None


class InsightCard(BaseModel):
    id: str
    company_uid: str
    news_id: str
    status: str
    created_at: datetime
    score: float | None = None
    relevance: float
    impact: Impact
    impact_reason: str | None = None
    title: str
    headline: str | None = None
    published_at: datetime | None = None
    news: list[NewsLink] = []
    event_summary: str | None = None
    sections: dict[str, list[ClaimView]] = {}
    provenance_counts: dict[str, int] = {}
    has_bank_view: bool = False
    matched_factors: list[str] = []
    sections_order: list[str] = []
    role: str | None = None
    role_score: float | None = None
    role_focus: list[str] = []
    feedback: dict[str, int] = {}
    next_action: str | None = None
    trace_id: str | None = None


class QuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    role: str | None = None


class AnswerDraft(BaseModel):
    answer: str
    answerable: bool = True
    claims: list[Claim] = []
    follow_up: list[str] = []


class InsightAnswer(BaseModel):
    id: str
    insight_id: str
    question: str
    role: str | None = None
    created_at: datetime
    answer: str
    answerable: bool = True
    claims: list[ClaimView] = []
    follow_up: list[str] = []
    issues: list[str] = []
    trace_id: str | None = None


class FeedbackKind(str, Enum):
    USEFUL = "useful"
    NOT_USEFUL = "not_useful"
    HIDE = "hide"
    UNHIDE = "unhide"
    OPEN_SOURCE = "open_source"


class FeedbackRequest(BaseModel):
    kind: FeedbackKind
    role: str | None = None
    comment: str | None = Field(None, max_length=2000)
    source_url: str | None = Field(None, max_length=2000)


class NextActionKind(str, Enum):
    CONTACT_MANAGER = "contact_manager"
    LEAVE_REQUEST = "leave_request"
    CALLBACK = "callback"


class NextActionRequest(BaseModel):
    kind: NextActionKind
    role: str | None = None
    comment: str | None = Field(None, max_length=2000)
    preferred_time: str | None = Field(None, max_length=100)

