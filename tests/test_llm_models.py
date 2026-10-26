from datetime import datetime, timezone

import pytest

from backend.analysis import storage
from backend.config import Settings
from backend.llm.client import ALLOWED_MODELS, LLM, LLMCall, LLMError


def client(**models):
    return LLM(Settings(_env_file=None, llm_base_url="http://localhost:9", llm_api_key="test", **models))


def test_default_models_are_allowed():
    llm = client()
    assert all(llm.model(role) in ALLOWED_MODELS for role in ("fast", "reasoning", "general"))


def test_model_outside_the_list_is_rejected_before_the_request():
    llm = client(llm_model_general="openai/gpt-4o")
    with pytest.raises(LLMError, match="not in the allowed list"):
        llm.chat([{"role": "user", "content": "hi"}], role="general")
    assert llm.usage.calls == []


def test_calls_stop_when_the_daily_budget_is_used_up(tmp_path):
    db = tmp_path / "insights.db"
    conn = storage.connect(db)
    storage.record_llm_call(conn, LLMCall(role="general", model="qwen/qwen3.6-35b-a3b", ms=1, cost=2.5,
                                          started_at=datetime.now(timezone.utc).isoformat()))
    assert storage.spent_today(conn) == 2.5
    assert storage.usage(conn)[0]["cost_rub"] == 2.5
    conn.close()
    llm = LLM(Settings(_env_file=None, llm_base_url="http://localhost:9", llm_api_key="test", insights_db_path=db,
                       daily_budget_rub=2))
    with pytest.raises(LLMError, match="daily budget is used up"):
        llm.chat([{"role": "user", "content": "hi"}], role="general")
    assert llm.usage.calls == []
