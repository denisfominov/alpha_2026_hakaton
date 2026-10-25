import logging
from functools import lru_cache

from backend import factors, vocabulary
from backend.analysis import storage
from backend.llm import prompts
from backend.schemas import EventAnalysis

ROLE = "reasoning"
MAX_TEXT_CHARS = 6000
MAX_TOKENS = 3000

log = logging.getLogger("event")


@lru_cache(maxsize=1)
def allowed_factors():
    raw = vocabulary.load()
    return {**{key: entry["description"] for key, entry in raw["topics"].items()},
            **{factors.industry(key): entry["name"] for key, entry in raw["industries"].items()}}


def _news_text(item):
    text = "\n".join(part for part in (item.get("summary"), item.get("body")) if part) or item["title"]
    return text[:MAX_TEXT_CHARS]


def _hints(news):
    return ", ".join(f"{factor} ({', '.join(hits)})" for factor, (_, hits) in news.factors.items()) or "none"


def _clean(analysis):
    allowed = allowed_factors()
    unknown = [effect.factor for effect in analysis.effects if effect.factor not in allowed]
    if unknown:
        log.warning("dropped unknown factors from event analysis: %s", unknown)
    analysis.effects = [effect for effect in analysis.effects if effect.factor in allowed]
    return analysis


def analyze_event(news, llm, conn, force=False):
    news_id = news.item["news_id"]
    if not force:
        cached = storage.get_event_analysis(conn, news_id)
        if cached:
            return EventAnalysis.model_validate(cached["analysis"])
    prompt = prompts.get("event_analysis")
    item = news.item
    content = prompt.render(
        factors="\n".join(f"- {key}: {text}" for key, text in allowed_factors().items()),
        hints=_hints(news),
        source=", ".join(news.sources) or item["source"],
        published_at=item.get("published_at") or "unknown",
        title=item["title"],
        text=_news_text(item),
    )
    analysis = _clean(llm.structured([{"role": "user", "content": content}], EventAnalysis, role=ROLE,
                                     prompt=prompt, purpose=f"event_analysis:{news_id}", max_tokens=MAX_TOKENS))
    storage.save_event_analysis(conn, news_id, analysis, prompt=prompt.id, model=llm.model(ROLE))
    return analysis
