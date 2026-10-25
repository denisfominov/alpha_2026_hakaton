import json
import re
from dataclasses import dataclass, field

from backend.schemas import Provenance

SECTIONS = ("what_happened", "why_it_matters", "risks", "opportunities", "actions", "bank_view")
REQUIRED_SECTIONS = ("what_happened", "why_it_matters")
FACT_SOURCE_KINDS = {"news", "event_analysis", "company_field", "group", "payment_graph", "rule"}
BANK_SOURCE_KIND = "alfa_analytics"
DEFAULT_HYPOTHESIS_CONFIDENCE = 0.5
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
SMALL_NUMBERS = {str(n) for n in range(0, 13)}


@dataclass
class Issue:
    section: str
    index: int | None
    kind: str
    detail: str

    def text(self):
        where = f"{self.section}[{self.index}]" if self.index is not None else self.section
        return f"{where}: {self.kind} — {self.detail}"


@dataclass
class CheckReport:
    issues: list = field(default_factory=list)
    fixes: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.issues

    def summary(self):
        return {"ok": self.ok, "issues": [i.text() for i in self.issues], "fixes": self.fixes}


def collect_sources(value, found=None):
    found = set() if found is None else found
    if isinstance(value, dict):
        if isinstance(value.get("kind"), str) and isinstance(value.get("ref"), str):
            found.add((value["kind"], value["ref"]))
        for item in value.values():
            collect_sources(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            collect_sources(item, found)
    return found


def numbers_in(text):
    return {n.replace(",", ".") for n in NUMBER.findall(text)}


def _forms(value):
    forms = {f"{value:.0f}", f"{value:.1f}", f"{value:.2f}"}
    return {f.rstrip("0").rstrip(".") if "." in f else f for f in forms}


def context_numbers(*parts):
    text = " ".join(p if isinstance(p, str) else json.dumps(p, ensure_ascii=False, default=str) for p in parts)
    numbers = numbers_in(text)
    known = numbers | {n.rstrip("0").rstrip(".") for n in numbers if "." in n}
    for n in numbers:
        value = float(n)
        if 0 < value <= 1:
            known |= _forms(value * 100)
        for scale in (1e3, 1e6, 1e9, 1e12):
            if value >= scale:
                known |= _forms(value / scale)
    return known


def verify(draft, allowed_sources, known_numbers):
    report = CheckReport()
    has_bank_sources = any(kind == BANK_SOURCE_KIND for kind, _ in allowed_sources)
    if draft.bank_view and not has_bank_sources:
        draft.bank_view = []
        report.fixes.append("bank_view cleared: no bank analytics in the context")

    for section in SECTIONS:
        for index, claim in enumerate(getattr(draft, section)):
            valid = [s for s in claim.sources if (s.kind, s.ref) in allowed_sources]
            if len(valid) < len(claim.sources):
                dropped = [f"{s.kind}:{s.ref}" for s in claim.sources if (s.kind, s.ref) not in allowed_sources]
                report.fixes.append(f"{section}[{index}]: removed unknown sources {dropped}")
                claim.sources = valid
            if not claim.sources:
                report.issues.append(Issue(section, index, "no_sources", "the claim has no source from the context"))
            if claim.provenance == Provenance.HYPOTHESIS and claim.confidence is None:
                claim.confidence = DEFAULT_HYPOTHESIS_CONFIDENCE
                report.fixes.append(f"{section}[{index}]: default confidence for a hypothesis")
            if claim.provenance == Provenance.FACT and claim.sources \
                    and not any(s.kind in FACT_SOURCE_KINDS for s in claim.sources):
                report.issues.append(Issue(section, index, "fact_without_fact_source",
                                           "a fact must cite the news or company data"))
            if claim.provenance == Provenance.BANK and not any(s.kind == BANK_SOURCE_KIND for s in claim.sources):
                report.issues.append(Issue(section, index, "bank_provenance",
                                           "a bank claim must cite bank analytics"))
            if section == "bank_view" and claim.provenance != Provenance.BANK:
                report.issues.append(Issue(section, index, "bank_view_provenance", "bank_view holds only bank claims"))
            unknown = sorted(numbers_in(claim.text) - known_numbers - SMALL_NUMBERS)
            if unknown:
                report.issues.append(Issue(section, index, "unknown_numbers",
                                           f"numbers not found in the context: {', '.join(unknown)}"))

    for section in REQUIRED_SECTIONS:
        if not getattr(draft, section):
            report.issues.append(Issue(section, None, "empty_section", "the section must not be empty"))
    return draft, report


def drop_failed(draft, report):
    failed = {(i.section, i.index) for i in report.issues if i.index is not None}
    for section in SECTIONS:
        claims = getattr(draft, section)
        setattr(draft, section, [c for index, c in enumerate(claims) if (section, index) not in failed])
    complete = all(getattr(draft, section) for section in REQUIRED_SECTIONS)
    return draft, complete
