import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx
from pydantic import BaseModel, ValidationError

from backend.config import get_settings

ROLES = ("fast", "reasoning", "general")
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)

log = logging.getLogger("llm")


class LLMError(RuntimeError):
    pass


@dataclass
class LLMCall:
    role: str
    model: str
    started_at: str
    ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    ok: bool = True
    error: str | None = None
    purpose: str | None = None


@dataclass
class Usage:
    calls: list = field(default_factory=list)

    def add(self, call):
        self.calls.append(call)

    def totals(self):
        result = {}
        for call in self.calls:
            item = result.setdefault(call.model, {"calls": 0, "failed": 0, "prompt_tokens": 0, "completion_tokens": 0})
            item["calls"] += 1
            item["failed"] += not call.ok
            item["prompt_tokens"] += call.prompt_tokens or 0
            item["completion_tokens"] += call.completion_tokens or 0
        return result


def extract_json(text):
    text = FENCE.sub("", (text or "").strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("no JSON object in the response")
    return json.loads(text[start:end + 1])


class LLM:
    def __init__(self, settings=None, transport=None, on_call=None):
        self.settings = settings or get_settings()
        if not self.settings.llm_base_url:
            raise LLMError("LLM_BASE_URL is not set")
        self.client = httpx.Client(
            base_url=self.settings.llm_base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
            timeout=self.settings.llm_timeout_s,
            transport=transport,
        )
        self.usage = Usage()
        self.on_call = on_call

    def model(self, role):
        if role not in ROLES:
            raise LLMError(f"unknown model role {role}")
        return getattr(self.settings, f"llm_model_{role}")

    def _record(self, call):
        self.usage.add(call)
        log.info("call role=%s model=%s ms=%d in=%s out=%s ok=%s%s", call.role, call.model, call.ms,
                 call.prompt_tokens, call.completion_tokens, call.ok, f" error={call.error}" if call.error else "")
        if self.on_call:
            self.on_call(call)

    def _post(self, payload):
        error = None
        for attempt in range(self.settings.llm_max_retries + 1):
            if attempt:
                time.sleep(min(2 ** attempt, 10))
            try:
                response = self.client.post("/chat/completions", json=payload)
            except httpx.TransportError as e:
                error = f"network: {e.__class__.__name__}"
                continue
            if response.status_code == 200:
                return response.json()
            error = f"HTTP {response.status_code}: {response.text[:300]}"
            if response.status_code not in RETRY_STATUS:
                break
        raise LLMError(error)

    def chat(self, messages, role="general", purpose=None, **params):
        model = self.model(role)
        payload = {"model": model, "messages": messages, "temperature": self.settings.llm_temperature, **params}
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        started = time.monotonic()
        try:
            body = self._post(payload)
            content = body["choices"][0]["message"].get("content") or ""
        except (LLMError, KeyError, IndexError, ValueError) as e:
            self._record(LLMCall(role=role, model=model, started_at=started_at,
                                 ms=int((time.monotonic() - started) * 1000), ok=False, error=str(e)[:300],
                                 purpose=purpose))
            raise LLMError(str(e)) from e
        usage = body.get("usage") or {}
        self._record(LLMCall(role=role, model=model, started_at=started_at, ms=int((time.monotonic() - started) * 1000),
                             prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                             purpose=purpose))
        return content

    def structured(self, messages, schema: type[BaseModel], role="general", purpose=None, **params):
        instruction = {"role": "system",
                       "content": "Reply with a single JSON object that matches this JSON schema, without any other "
                                  "text:\n" + json.dumps(schema.model_json_schema(), ensure_ascii=False)}
        messages = [instruction, *messages]
        for attempt in range(2):
            raw = self.chat(messages, role=role, purpose=purpose, **params)
            try:
                return schema.model_validate(extract_json(raw))
            except (ValueError, ValidationError) as e:
                if attempt:
                    raise LLMError(f"invalid structured response: {e}") from e
                messages = [*messages, {"role": "assistant", "content": raw},
                            {"role": "user", "content": f"The JSON is invalid: {e}. Reply with corrected JSON only."}]

    def close(self):
        self.client.close()
