import importlib
import logging
from functools import lru_cache
from typing import Protocol, runtime_checkable

from backend.config import get_settings
from backend.schemas import AnalyticsPassage

log = logging.getLogger("bank")


@runtime_checkable
class BankAnalytics(Protocol):
    name: str

    def search(self, query: str, factors: list[str], limit: int = 5) -> list[AnalyticsPassage]:
        ...


class NoBankAnalytics:
    name = "none"

    def search(self, query, factors, limit=5):
        return []


def load_source(spec):
    if not spec or spec == NoBankAnalytics.name:
        return NoBankAnalytics()
    module_name, _, class_name = spec.partition(":")
    if not class_name:
        raise ValueError(f"bank analytics source must look like package.module:ClassName, got {spec}")
    source = getattr(importlib.import_module(module_name), class_name)()
    if not isinstance(source, BankAnalytics):
        raise TypeError(f"{spec} does not implement BankAnalytics")
    log.info("bank analytics source: %s", source.name)
    return source


@lru_cache(maxsize=1)
def get_source():
    return load_source(get_settings().bank_analytics)
