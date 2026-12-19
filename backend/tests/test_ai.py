import types

import httpx
import pytest

from backend import ai, config


@pytest.fixture()
def openrouter(monkeypatch):
    monkeypatch.setattr(config, "AI_PROVIDER", "openrouter")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(config, "AI_MODEL", "")
    sent = {}

    def reply(status=200, body=None):
        def post(url, json, headers, timeout):
            sent.update(url=url, body=json, headers=headers)
            return httpx.Response(status, json=body, request=httpx.Request("POST", url))

        monkeypatch.setattr(ai.httpx, "post", post)

    return sent, reply


def test_openrouter_sends_the_key_the_model_and_the_privacy_setting(openrouter):
    sent, reply = openrouter
    reply(body={"model": "anthropic/claude-haiku-5.5", "choices": [{"message": {"content": " A hint. "}}]})
    assert ai.available()
    assert ai.complete("system", "user", 200) == "A hint."
    assert sent["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer sk-or-test"
    assert sent["body"]["model"] == config.OPENROUTER_MODEL
    assert sent["body"]["provider"] == {"data_collection": "deny"}
    assert sent["body"]["messages"][0] == {"role": "system", "content": "system"}


def test_openrouter_errors_say_what_to_do(openrouter):
    _, reply = openrouter
    reply(402, {"error": {"code": 402, "message": "Insufficient credits"}})
    with pytest.raises(ai.SummaryError, match="out of credits"):
        ai.complete("s", "u")
    reply(200, {"error": {"code": 502, "message": "upstream"}})
    with pytest.raises(ai.SummaryError, match="wasn't readable"):
        ai.complete("s", "u")


def test_openrouter_turns_claude_reasoning_off_so_it_cannot_use_up_the_answer(openrouter, monkeypatch):
    # Haiku on OpenRouter spent 450-700 reasoning tokens of max_tokens, so groupings came back cut off.
    sent, reply = openrouter
    reply(body={"choices": [{"message": {"content": "ok"}}]})
    ai.complete("s", "u", 900)
    assert sent["body"]["reasoning"] == {"enabled": False}
    # Other models may not allow turning it off: they're sent as they are.
    monkeypatch.setattr(config, "AI_MODEL", "openai/gpt-oss-120b")
    ai.complete("s", "u", 900)
    assert "reasoning" not in sent["body"]


def test_no_key_means_no_ai(monkeypatch):
    monkeypatch.setattr(config, "AI_PROVIDER", "openrouter")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "")
    assert not ai.available()
    with pytest.raises(ai.SummaryError, match="OPENROUTER_API_KEY"):
        ai.complete("s", "u")


@pytest.fixture()
def ucloud(monkeypatch):
    """SDU UCloud through the OpenAI SDK, with the client replaced by a fake."""
    import openai

    monkeypatch.setattr(config, "AI_PROVIDER", "ucloud")
    monkeypatch.setattr(config, "UCLOUD_INFERENCE_TOK", "uc-test")
    monkeypatch.setattr(config, "AI_MODEL", "")
    seen = {}

    def reply(content="", error=None):
        def create(**kw):
            seen["create"] = kw
            if error:
                raise error
            message = types.SimpleNamespace(content=content)
            return types.SimpleNamespace(model=kw["model"], choices=[types.SimpleNamespace(message=message, finish_reason="stop")])

        class Client:
            def __init__(self, **kw):
                seen["client"] = kw
                self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=create))

        monkeypatch.setattr(openai, "OpenAI", Client)

    return seen, reply


def test_ucloud_uses_the_openai_sdk_with_the_token_the_fast_model_and_no_reasoning(ucloud):
    seen, reply = ucloud
    reply(" A hint. ")
    assert ai.available()
    assert ai.complete("system", "user", 200, timeout=5) == "A hint."
    assert seen["client"] == {"base_url": "https://ai.cloud.sdu.dk/v1", "api_key": "uc-test", "timeout": 5, "max_retries": 0}
    kw = seen["create"]
    assert kw["model"] == "deepseek-ai/DeepSeek-V4.1-Flash-1017"
    assert kw["max_tokens"] == 200
    assert kw["reasoning_effort"] == "none"
    assert kw["messages"] == [{"role": "system", "content": "system"}, {"role": "user", "content": "user"}]


def test_ucloud_errors_say_what_to_do(ucloud):
    import httpx2
    import openai

    _, reply = ucloud
    request = httpx2.Request("POST", "https://ai.cloud.sdu.dk/v1/chat/completions")
    reply(error=openai.AuthenticationError("no", response=httpx2.Response(401, request=request), body=None))
    with pytest.raises(ai.SummaryError, match="UCLOUD_INFERENCE_TOK"):
        ai.complete("s", "u")
    reply(error=openai.APITimeoutError(request=request))
    with pytest.raises(ai.SummaryError, match="too long"):
        ai.complete("s", "u")
    reply("")
    with pytest.raises(ai.SummaryError, match="empty"):
        ai.complete("s", "u")


def test_no_ucloud_token_means_no_ai(monkeypatch):
    monkeypatch.setattr(config, "AI_PROVIDER", "ucloud")
    monkeypatch.setattr(config, "UCLOUD_INFERENCE_TOK", "")
    assert not ai.available()
    with pytest.raises(ai.SummaryError, match="UCLOUD_INFERENCE_TOK"):
        ai.complete("s", "u")
