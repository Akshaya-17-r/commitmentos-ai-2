"""When Gemini is over its free limit, the next Gemini model and then Groq answer instead."""
import json

import httpx

from app import ai
from app.config import get_settings


def _settings(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


def test_falls_back_to_other_gemini_model_then_groq(client, monkeypatch):
    _settings(monkeypatch, GEMINI_API_KEY="g", GROQ_API_KEY="q", GEMINI_FALLBACK_MODELS="gemini-2.0-flash-lite")
    seen = []

    def gem(req):
        seen.append(req.url.path.split("/")[-1])
        return httpx.Response(429, json={"error": {"message": "quota"}})

    def groq(req):
        body = json.loads(req.content)
        seen.append("groq:" + body["model"])
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    monkeypatch.setattr(ai, "transport", httpx.MockTransport(gem))
    monkeypatch.setattr(ai, "openai_transport", httpx.MockTransport(groq))
    assert ai.generate_json("hi", {"type": "object"}) == {"ok": True}
    assert seen[0].startswith("gemini-flash-latest") and seen[1].startswith("gemini-2.0-flash-lite") and seen[2].startswith("groq:")
    # busy models are rested: the next call goes straight to Groq
    seen.clear()
    assert ai.generate_json("hi", {"type": "object"}) == {"ok": True}
    assert seen == ["groq:llama-3.3-70b-versatile"]
    get_settings.cache_clear()


def test_groq_tool_chat(client, monkeypatch):
    _settings(monkeypatch, GEMINI_API_KEY="", GROQ_API_KEY="q")
    steps = iter([
        {"choices": [{"message": {"content": "", "tool_calls": [{"id": "c1", "type": "function",
                                                                  "function": {"name": "my_tasks", "arguments": "{}"}}]}}]},
        {"choices": [{"message": {"content": "You have 2 tasks."}}]},
    ])
    monkeypatch.setattr(ai, "openai_transport", httpx.MockTransport(lambda req: httpx.Response(200, json=next(steps))))
    reply, used = ai.tool_chat("sys", [{"role": "user", "text": "tasks?"}],
                               [{"name": "my_tasks", "description": "list", "parameters": {"type": "object", "properties": {}}}],
                               lambda n, a: {"count": 2})
    assert reply == "You have 2 tasks." and used == ["my_tasks"]
    get_settings.cache_clear()


def test_models_come_from_the_provider_list(client, monkeypatch):
    """A configured model that the provider no longer offers is skipped; listed ones are used."""
    _settings(monkeypatch, GEMINI_API_KEY="", GROQ_API_KEY="q", GROQ_MODELS="old-model-gone", AI_DISCOVER_MODELS="true")
    calls = []

    def groq(req):
        if req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "whisper-large-v3"}, {"id": "llama-9b-new"}, {"id": "big-120b-model"}]})
        calls.append(json.loads(req.content)["model"])
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": 1}'}}]})

    monkeypatch.setattr(ai, "openai_transport", httpx.MockTransport(groq))
    assert ai.generate_json("x", {"type": "object"}) == {"ok": 1}
    assert calls == ["big-120b-model"]  # largest available, the gone model and audio models skipped
    get_settings.cache_clear()
