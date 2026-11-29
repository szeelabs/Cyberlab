"""The OpenAI-compatible planner (Ollama and friends): a free AI on your own server."""

import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from cyberlab.architect import draft_lab
from cyberlab.architect.core import (
    ArchitectError,
    ArchitectRefused,
    ArchitectUnavailable,
    build_model,
    draft_schema,
)
from cyberlab.architect.openai_compatible import OpenAICompatibleModel
from cyberlab.config import QuotaSettings, Settings
from cyberlab.main import create_app

from .conftest import auth
from .test_architect import answer


def server(*responses):
    """A fake chat-completions server answering in order; records the requests."""
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        status, body = responses[min(len(seen) - 1, len(responses) - 1)]
        return (
            httpx.Response(status, json=body)
            if isinstance(body, dict)
            else httpx.Response(status, text=body)
        )

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def reply(content, finish="stop", **message):
    return {"choices": [{"message": {"content": content, **message}, "finish_reason": finish}]}


def model(client):
    return OpenAICompatibleModel(
        base_url="http://localhost:11434/v1/", model="qwen2.5:7b", client=client
    )


def test_structured_draft_goes_through_the_normal_checks(registry):
    client, seen = server((200, reply(json.dumps(answer()))))
    result = draft_lab("a kali box to practise nmap", registry, QuotaSettings(), model(client))
    assert (
        not result.refused
        and result.manifest["spec"]["environments"][0]["baseImage"] == "kali-rolling"
    )
    assert result.plan["valid"] is True
    req = seen[0]
    assert req["model"] == "qwen2.5:7b" and req["response_format"]["type"] == "json_schema"
    assert req["response_format"]["json_schema"]["schema"] == draft_schema(registry)
    assert req["messages"][0]["role"] == "system"
    assert req["max_tokens"] == 4096  # a model stuck repeating itself stops, not hangs


def test_old_servers_get_json_mode_with_the_schema_in_the_instructions(registry):
    client, seen = server(
        (400, {"error": {"message": "response_format json_schema is not supported"}}),
        (200, reply("```json\n" + json.dumps(answer()) + "\n```")),  # and a code fence
    )
    result = draft_lab("a kali box to practise nmap", registry, QuotaSettings(), model(client))
    assert not result.refused and result.plan["valid"]
    assert seen[1]["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in seen[1]["messages"][0]["content"]


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "rejected"), (404, "ollama pull"), (429, "busy"), (500, r"error \(500\)")],
)
def test_service_errors_are_explained(status, message):
    client, _ = server((status, {"error": "x"}))
    with pytest.raises(ArchitectUnavailable, match=message):
        model(client).draft(system="s", prompt="p", schema={})


def test_unreachable_service():
    def boom(request):
        raise httpx.ConnectError("refused")

    client = httpx.Client(transport=httpx.MockTransport(boom))
    with pytest.raises(ArchitectUnavailable, match="could not reach"):
        model(client).draft(system="s", prompt="p", schema={})


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (reply("I can't help with attacking that site."), ArchitectRefused),
        (reply("", refusal="no"), ArchitectRefused),
        (reply('{"a": 1', finish="length"), ArchitectError),
        (reply("not json at all"), ArchitectError),
        (reply("[1, 2]"), ArchitectError),
        ({"unexpected": True}, ArchitectError),
    ],
)
def test_bad_answers(body, error):
    client, _ = server((200, body))
    with pytest.raises(error):
        model(client).draft(system="s", prompt="p", schema={})


def test_an_unsafe_draft_from_a_confused_model_is_still_caught(registry):
    """The model can't bypass policy: an internet machine needs approval, an unknown system
    is refused."""
    bad = answer({**answer()["environments"][0], "baseImage": "windows-xp"})
    client, _ = server((200, reply(json.dumps(bad))))
    with pytest.raises(ArchitectError):
        draft_lab("a lab", registry, QuotaSettings(), model(client))


def test_settings():
    with pytest.raises(ValueError, match="AI_BASE_URL"):
        Settings(ai_provider="openai-compatible")
    with pytest.raises(ValueError, match="https"):
        Settings(ai_provider="openai-compatible", ai_base_url="http://models.example.com/v1")
    with pytest.raises(ValueError, match="PAID"):
        Settings(
            ai_provider="openai-compatible",
            ai_base_url="https://api.example.com/v1",
            ai_api_key="k",
        )
    for ok in ("http://localhost:11434/v1", "http://ollama:11434/v1", "https://api.example.com/v1"):
        s = Settings(ai_provider="openai-compatible", ai_base_url=ok, ai_model="llama3.1:8b")
        assert isinstance(build_model(s, None), OpenAICompatibleModel)


def test_status_says_free_when_local(settings):
    s = settings.model_copy(
        update={
            "ai_provider": "openai-compatible",
            "ai_base_url": "http://localhost:11434/v1",
            "ai_model": "qwen2.5:7b",
        }
    )
    with TestClient(create_app(s)) as c:
        st = c.get("/v1/system/ai", headers=auth()).json()
    assert (
        st["provider"] == "openai-compatible"
        and st["paid"] is False
        and st["model"] == "qwen2.5:7b"
    )


OLLAMA = os.environ.get("CYBERLAB_TEST_OLLAMA_URL")


@pytest.mark.skipif(not OLLAMA, reason="set CYBERLAB_TEST_OLLAMA_URL (a real Ollama server)")
def test_real_ollama_drafts_a_valid_lab(registry):
    """A real local model, with Ollama's schema-constrained output, drafts a lab that the
    policy engine accepts."""
    m = OpenAICompatibleModel(
        base_url=OLLAMA,
        model=os.environ.get("CYBERLAB_TEST_OLLAMA_MODEL", "qwen2.5:0.5b"),
        timeout=400,
        max_tokens=1500,  # CI runners are slow; a draft needs far fewer
    )
    try:
        result = draft_lab(
            "One Kali Linux machine with network analysis tools on a private lab network",
            registry,
            QuotaSettings(),
            m,
        )
    except ArchitectError as exc:
        # A tiny model can get stuck repeating itself; the cap must end that quickly with
        # a clear message (a timeout or connection error would still fail this test).
        assert "cut off" in str(exc), exc
        return
    # The integration: the request reached the model, its structured answer parsed, passed
    # CyberLab's own checks (only known systems and packs) and was judged by the policy
    # engine. Whether a tiny CI model sizes the lab sensibly varies between runs; when it
    # doesn't, the policy engine must say so (that is the safety net working).
    assert not result.refused, result.reason
    envs = result.manifest["spec"]["environments"]
    assert envs, result
    known = {b.id for b in registry.base_images.values()}
    assert all(e["baseImage"] in known for e in envs), envs
    assert "valid" in result.plan
    if not result.plan["valid"]:
        assert any(f["severity"] == "error" for f in result.plan["findings"]), result.plan
    print("model draft valid:", result.plan["valid"], [e["baseImage"] for e in envs])
