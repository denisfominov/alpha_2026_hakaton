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


class CompanyProfile(BaseModel):
    uid: str
    group_id: str | None = None
    okved_code: str | None = None
    okved_name: str | None = None
    region: str | None = None
    revenue: float | None = None
    group_revenue: float | None = None
    is_large: bool = False
    products: list[str] = []
    features: list[Feature] = []
    sensitivities: list[Feature] = []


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


class Claim(BaseModel):
    text: str
    provenance: Provenance
    sources: list[SourceRef] = []
    confidence: float | None = None


class Impact(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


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
    trace_id: str | None = None
