"""Planner for any OpenAI-compatible chat API: Ollama (free, on your own server), vLLM,
LM Studio, or a hosted service. Uses httpx only; no extra SDK.

    CYBERLAB_AI_PROVIDER=openai-compatible
    CYBERLAB_AI_BASE_URL=http://localhost:11434/v1     # Ollama
    CYBERLAB_AI_MODEL=qwen2.5:7b
    CYBERLAB_AI_API_KEY=...                            # only if the service needs one

The model is asked for JSON matching the draft schema (structured outputs). Servers that
don't support schemas get a plain JSON-mode retry with the schema in the instructions. The
draft is then validated and checked by the policy engine like every other draft, so a weak
or confused model can't produce an unsafe lab.
"""

from __future__ import annotations

import json

import httpx

from cyberlab.architect.core import ArchitectError, ArchitectRefused, ArchitectUnavailable

# A complete draft is well under 2000 tokens. The cap stops a small local model that gets
# stuck repeating itself within seconds-to-minutes, instead of running until the timeout.
MAX_TOKENS = 4096
REFUSAL_WORDS = ("i can't help", "i cannot help", "i can't assist", "i cannot assist")


class OpenAICompatibleModel:
    name = "openai-compatible"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout: float = 120,
        client: httpx.Client | None = None,
        max_tokens: int = MAX_TOKENS,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.Client(timeout=timeout, headers=headers)
        if client is not None and api_key:
            self._client.headers.update(headers)

    def _post(self, body: dict) -> httpx.Response:
        try:
            return self._client.post(f"{self.base_url}/chat/completions", json=body)
        except httpx.TimeoutException as exc:
            raise ArchitectUnavailable(
                "the AI model took too long (a large local model may need a bigger server)"
            ) from exc
        except httpx.HTTPError as exc:
            raise ArchitectUnavailable(
                f"could not reach the AI service at {self.base_url}"
            ) from exc

    def draft(self, *, system: str, prompt: str, schema: dict) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": self.max_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "lab_draft", "strict": True, "schema": schema},
            },
        }
        res = self._post(body)
        if res.status_code in (400, 422) and "response_format" in res.text:
            # Older servers: JSON mode, with the schema spelled out in the instructions.
            body["response_format"] = {"type": "json_object"}
            body["messages"] = [
                {
                    "role": "system",
                    "content": system + "\n\nAnswer with one JSON object matching this JSON "
                    "Schema, and nothing else:\n" + json.dumps(schema),
                },
                {"role": "user", "content": prompt},
            ]
            res = self._post(body)
        if res.status_code in (401, 403):
            raise ArchitectUnavailable("the AI service rejected CYBERLAB_AI_API_KEY")
        if res.status_code == 404:
            raise ArchitectUnavailable(
                f"the AI service doesn't know the model {self.model!r} "
                "(with Ollama: ollama pull <model>)"
            )
        if res.status_code == 429:
            raise ArchitectUnavailable("the AI service is busy; try again in a minute")
        if res.status_code >= 400:
            raise ArchitectUnavailable(f"the AI service returned an error ({res.status_code})")
        try:
            choice = res.json()["choices"][0]
            text = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ArchitectError("the AI service sent an answer CyberLab can't read") from exc
        if choice.get("message", {}).get("refusal") or (
            not text.lstrip().startswith("{") and any(w in text.lower() for w in REFUSAL_WORDS)
        ):
            raise ArchitectRefused(
                "the AI declined this request. CyberLab builds practice labs for authorized "
                "testing only; try describing the lab you want to practise in."
            )
        if choice.get("finish_reason") == "length":
            raise ArchitectError(
                "the AI's answer was cut off (small models sometimes get stuck repeating "
                "themselves); try again, use a shorter description or a larger model"
            )
        text = text.strip()
        if text.startswith("```"):  # some models wrap JSON in a code fence
            text = text.strip("`").removeprefix("json").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ArchitectError("the AI returned a draft that is not valid JSON") from exc
        if not isinstance(data, dict):
            raise ArchitectError("the AI returned a draft in the wrong shape")
        return data
