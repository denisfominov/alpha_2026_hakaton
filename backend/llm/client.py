import json
import logging
import re
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone

import openai
from pydantic import BaseModel, ValidationError

from backend.analysis import storage
from backend.config import get_settings
from backend.llm import prompts

ROLES = ("fast", "reasoning", "general", "vision")
ALLOWED_MODELS = ("google/gemma-4-26b-a4b-it", "z-ai/glm-5.3-flash", "qwen/qwen3.6-35b-a3b",
                  "deepseek/deepseek-v4.1-flash", "qwen/qwen3-vl-30b-a3b-instruct", "moonshotai/kimi-k2.6")
FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)
BUDGET_EXCEEDED = "daily budget is used up"

log = logging.getLogger("llm")


class LLMError(RuntimeError):
    pass


@dataclass
class LLMCall:
    role: str
    model: str
    started_at: str
    ms: int
    prompt: str | None = None
    purpose: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost: float | None = None
    ok: bool = True
    error: str | None = None


@dataclass
class Usage:
    calls: list = field(default_factory=list)

    def add(self, call):
        self.calls.append(call)

    def totals(self):
        result = {}
        for call in self.calls:
            item = result.setdefault(call.model, {"calls": 0, "failed": 0, "prompt_tokens": 0, "completion_tokens": 0,
                                                  "cost_rub": 0.0})
            item["calls"] += 1
            item["failed"] += not call.ok
            item["prompt_tokens"] += call.prompt_tokens or 0
            item["completion_tokens"] += call.completion_tokens or 0
            item["cost_rub"] += call.cost or 0
        return result


def extract_json(text):
    text = FENCE.sub("", (text or "").strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object in the response")
    return json.loads(text[start:end + 1])


class LLM:
    def __init__(self, settings=None, on_call=None):
        self.settings = settings or get_settings()
        if not self.settings.llm_base_url or not self.settings.llm_api_key:
            raise LLMError("LLM_BASE_URL and LLM_API_KEY must be set")
        self.client = openai.OpenAI(base_url=self.settings.llm_base_url, api_key=self.settings.llm_api_key,
                                    timeout=self.settings.llm_timeout_s, max_retries=self.settings.llm_max_retries)
        self.usage = Usage()
        self.on_call = on_call

    def model(self, role):
        if role not in ROLES:
            raise LLMError(f"unknown model role {role}")
        model = getattr(self.settings, f"llm_model_{role}")
        if model not in ALLOWED_MODELS:
            raise LLMError(f"model {model} is not in the allowed list")
        return model

    def _check_budget(self):
        with closing(storage.connect(self.settings.insights_db_path)) as conn:
            spent = storage.spent_today(conn)
        if spent >= self.settings.daily_budget_rub:
            raise LLMError(f"{BUDGET_EXCEEDED}: {spent:.2f} of {self.settings.daily_budget_rub:.0f} RUB")

    def _record(self, call):
        self.usage.add(call)
        log.info("call role=%s model=%s prompt=%s ms=%d in=%s out=%s cost=%s ok=%s%s", call.role, call.model,
                 call.prompt, call.ms, call.prompt_tokens, call.completion_tokens, call.cost, call.ok,
                 f" error={call.error}" if call.error else "")
        if self.on_call:
            self.on_call(call)

    def chat(self, messages, role="general", prompt=None, purpose=None, **params):
        model = self.model(role)
        self._check_budget()
        call = LLMCall(role=role, model=model, started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       ms=0, prompt=prompt.id if prompt else None, purpose=purpose)
        effort = params.pop("reasoning", self.settings.llm_reasoning.get(role))
        if effort:
            params["extra_body"] = {**params.get("extra_body", {}),
                                    "reasoning": {"enabled": False} if effort == "off" else {"effort": effort}}
        started, response = time.monotonic(), None
        try:
            response = self.client.chat.completions.create(
                model=model, messages=messages, temperature=params.pop("temperature", self.settings.llm_temperature),
                **params)
            choice = response.choices[0]
            content = choice.message.content or ""
            if not content and choice.finish_reason == "length":
                raise LLMError("the model used the whole token limit without an answer")
        except (openai.OpenAIError, LLMError, IndexError) as e:
            call.ok, call.error = False, str(e)[:300]
            self._finish(call, started, response)
            raise LLMError(str(e)) from e
        self._finish(call, started, response)
        return content

    def _finish(self, call, started, response):
        call.ms = int((time.monotonic() - started) * 1000)
        if response is not None and response.usage:
            call.prompt_tokens, call.completion_tokens = response.usage.prompt_tokens, response.usage.completion_tokens
            call.cost = getattr(response.usage, "cost", None)
        self._record(call)

    def structured(self, messages, schema: type[BaseModel], role="general", prompt=None, purpose=None, **params):
        instruction = prompts.get("structured_output").render(
            schema=json.dumps(schema.model_json_schema(), ensure_ascii=False))
        messages = [{"role": "system", "content": instruction}, *messages]
        for attempt in range(2):
            raw = self.chat(messages, role=role, prompt=prompt, purpose=purpose, **params)
            try:
                return schema.model_validate(extract_json(raw))
            except (ValueError, ValidationError) as e:
                if attempt:
                    raise LLMError(f"invalid structured response: {e}") from e
                retry = prompts.get("structured_retry").render(error=str(e)[:1000])
                messages = [*messages, {"role": "assistant", "content": raw}, {"role": "user", "content": retry}]

    def close(self):
        self.client.close()
