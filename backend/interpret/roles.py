import json
from functools import lru_cache
from pathlib import Path

ROLES_FILE = Path(__file__).resolve().parent / "roles.json"
MAX_BOOST = 1.0


@lru_cache(maxsize=1)
def roles():
    return json.loads(ROLES_FILE.read_text(encoding="utf-8"))


def _weight(settings, factor):
    weights = settings["factors"]
    if factor in weights:
        return weights[factor]
    prefix = factor.split(":", 1)[0]
    return weights.get(f"{prefix}:*", 0.0) if ":" in factor else 0.0


def apply_role(card, role):
    settings = roles()[role]
    focus = {factor: _weight(settings, factor) for factor in card.matched_factors}
    focus = {factor: weight for factor, weight in focus.items() if weight > 0}
    order = [s for s in settings["sections"] if s in card.sections] + \
            [s for s in card.sections if s not in settings["sections"]]
    card.role = role
    card.role_focus = sorted(focus, key=lambda f: -focus[f])
    card.role_score = round((card.score or 0) * (1 + min(MAX_BOOST, sum(focus.values()))), 4)
    card.sections = {section: card.sections[section] for section in order}
    card.sections_order = order
    return card


def rank(cards, role):
    return sorted((apply_role(card, role) for card in cards), key=lambda c: -c.role_score)
