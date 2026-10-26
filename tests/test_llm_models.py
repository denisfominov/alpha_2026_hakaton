import pytest

from backend.config import Settings
from backend.llm.client import ALLOWED_MODELS, LLM, LLMError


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
