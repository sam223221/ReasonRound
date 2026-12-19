"""Plain-language summaries of the class-level activity analysis.

AI_PROVIDER:
  offline     rule-based text from the same metrics; no network (default without a key)
  ucloud      SDU UCloud's inference service through the OpenAI SDK (AI_MODEL, default
              DeepSeek-V4.1-Flash, reasoning off); needs UCLOUD_INFERENCE_TOK. Stays at SDU.
  openrouter  OpenRouter, one key for many models (AI_MODEL, default Claude Haiku 5.5);
              needs OPENROUTER_API_KEY. Asks OpenRouter to skip providers that keep or train on data.
  claude      Anthropic API directly; needs ANTHROPIC_API_KEY or an `ant auth login` profile
  local       an OpenAI-compatible endpoint (AI_LOCAL_URL), e.g. a model self-hosted on SDU UCloud

Only class-level aggregates and the exercise itself are sent. There is nothing about
individual students in the analysis, so there is nothing personal to send.
"""

import json
import logging

import httpx

from . import config, db

log = logging.getLogger("league.ai")

SYSTEM = """You help a university teacher of an introductory C# object-oriented programming course understand how their class worked on an exercise.
You receive class-level activity aggregates computed by the course platform: counts and distributions, never individual students. The signals are approximate: idle time can be thinking, a paste can be the student's own code.

Write for the teacher, in plain English, at most 150 words:
- 2 to 4 short bullet points on what the class found hard and the most likely misconception. Cite the numbers, line numbers, error messages or answer options that support each point.
- Then a line starting "In the lecture:" with one or two concrete things to show or explain to the whole class.

Talk about the class, never about individual students. Do not invent data that is not in the input."""


def _minutes(ms):
    return f"{ms / 60000:.1f} min" if ms else "—"


def context(analysis):
    ex = analysis["exercise"]
    hot = sorted(analysis["heat"], key=lambda l: -(l["edits"] + l["caret_ms"] / 1000 + l["rewrites"] * 50))[:6]
    return {
        "exercise": {k: ex.get(k) for k in ("title", "kind", "concept", "prompt", "code", "options", "answer", "tests", "hints")},
        "stats": analysis["stats"],
        "status": analysis["status"],
        "struggle_signals": analysis["signals"],
        "minutes_spent_histogram": analysis["time"],
        "busiest_lines": [
            {"line": l["n"], "code": l["text"], "edited_chars": l["edits"], "cursor_s": round(l["caret_ms"] / 1000), "pointer_s": round(l["pointer_ms"] / 1000), "rewrites": l["rewrites"]}
            for l in hot if l["edits"] or l["caret_ms"] or l["pointer_ms"]
        ],
        "attention": analysis["regions"],
        "compile_errors": analysis["errors"],
        "tests": analysis["tests"],
        "answers": analysis["answers"],
        "typing": analysis["typing"],
    }


def offline(analysis):
    s, ex = analysis["stats"], analysis["exercise"]
    out = [f"- {s['solved']} of {s['started']} students who started have solved it. Median time {_minutes(s['median_active_ms'])}."]
    if analysis["errors"]:
        e = analysis["errors"][0]
        out.append(f"- Most common compile error: “{e['message']}” ({e['count']}×, {e['students']} students).")
    hard = [t for t in analysis["tests"] if t["ran"]]
    if hard:
        t = min(hard, key=lambda t: t["passed"] / t["ran"])
        if t["passed"] < t["ran"]:
            out.append(f"- Hardest test: “{t['name']}”, passing for {t['passed']} of {t['ran']}.")
    if analysis["answers"]:
        wrong = max((a for a in analysis["answers"] if not a["correct"]), key=lambda a: a["first"], default=None)
        if wrong and wrong["first"]:
            out.append(f"- {wrong['first']} first answered “{wrong['option']}”, the most popular wrong answer.")
    rewritten = max(analysis["heat"], key=lambda l: l["rewrites"], default=None)
    if rewritten and rewritten["rewrites"] >= 2:
        out.append(f"- Line {rewritten['n']} was rewritten most ({rewritten['rewrites']}× across the class): `{rewritten['text'].strip()}`")
    if analysis["signals"]:
        top = analysis["signals"][0]
        out.append(f"- Most common struggle signal: {top['label'].lower()} ({top['students']} students).")
    out.append(f"\nIn the lecture: {ex.get('explanation') or 'walk through a correct solution step by step.'}")
    return "\n".join(out)


# ---- providers ---------------------------------------------------------------


class SummaryError(Exception):
    pass


# Short calls in a live lecture: a small fast model by default, no retries, a hard timeout.
CLAUDE_MODEL = "claude-haiku-5-5"


def _claude(system, user, max_tokens, timeout):
    import anthropic

    client = anthropic.Anthropic(timeout=timeout, max_retries=0)
    model = config.AI_MODEL or CLAUDE_MODEL
    # Haiku: no thinking, so a short max_tokens is all answer. Server-side refusal fallbacks exist
    # only for the larger models.
    extra = {"thinking": {"type": "disabled"}} if "haiku" in model else {
        "extra_headers": {"anthropic-beta": "server-side-fallback-2026-07-01"}, "extra_body": {"fallbacks": "default"},
    }
    try:
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": "low"},
            **extra,
        )
    except anthropic.AuthenticationError as e:
        raise SummaryError("The Claude API key was rejected. Check ANTHROPIC_API_KEY.") from e
    except anthropic.RateLimitError as e:
        raise SummaryError("Claude is rate-limited right now. Try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise SummaryError(f"Claude returned an error ({e.status_code}).") from e
    except anthropic.APITimeoutError as e:
        raise SummaryError("Claude took too long to answer.") from e
    except anthropic.APIConnectionError as e:
        raise SummaryError("Couldn't reach the Claude API.") from e
    if response.stop_reason == "refusal":
        raise SummaryError("Claude declined to answer this.")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise SummaryError("Claude returned an empty answer.")
    return text, f"Claude ({response.model})"


def _chat(url, body, headers=None, timeout=15.0):
    """One OpenAI-style chat completion. Returns the text, or raises httpx/KeyError/ValueError."""
    r = httpx.post(url.rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    if data.get("error"):
        raise ValueError(data["error"].get("message", "error"))
    return (data["choices"][0]["message"]["content"] or "").strip(), data


def _messages(system, user):
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _local(system, user, max_tokens, timeout):
    try:
        text, _ = _chat(
            config.AI_LOCAL_URL,
            {"model": config.AI_MODEL or "default", "messages": _messages(system, user), "max_tokens": max_tokens, "temperature": 0.2},
            timeout=timeout,
        )
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise SummaryError(f"Couldn't get an answer from the local model at {config.AI_LOCAL_URL}.") from e
    return text, f"Local model ({config.AI_MODEL or config.AI_LOCAL_URL})"


_UCLOUD_ERRORS = {
    401: "UCloud rejected the token. Check UCLOUD_INFERENCE_TOK.",
    403: "UCloud refused this request. Check that the token may use this model.",
    404: "UCloud has no such model. Check AI_MODEL.",
    429: "UCloud is rate-limited right now. Try again in a minute.",
}


def _ucloud(system, user, max_tokens, timeout):
    import openai

    if not config.UCLOUD_INFERENCE_TOK:
        raise SummaryError("UCLOUD_INFERENCE_TOK isn't set.")
    client = openai.OpenAI(base_url=config.UCLOUD_URL, api_key=config.UCLOUD_INFERENCE_TOK, timeout=timeout, max_retries=0)
    model = config.AI_MODEL or config.UCLOUD_MODEL
    try:
        response = client.chat.completions.create(
            model=model,
            messages=_messages(system, user),
            max_tokens=max_tokens,
            temperature=0.2,
            reasoning_effort=config.UCLOUD_REASONING_EFFORT,
        )
    except openai.APITimeoutError as e:
        raise SummaryError("UCloud took too long to answer.") from e
    except openai.APIConnectionError as e:
        raise SummaryError("Couldn't reach UCloud.") from e
    except openai.APIStatusError as e:
        raise SummaryError(_UCLOUD_ERRORS.get(e.status_code, f"UCloud returned an error ({e.status_code}).")) from e
    text = (response.choices[0].message.content or "").strip() if response.choices else ""
    if not text:
        raise SummaryError("The model returned an empty answer.")
    return text, f"UCloud ({response.model or model})"


_OPENROUTER_ERRORS = {
    401: "OpenRouter rejected the API key. Check OPENROUTER_API_KEY.",
    402: "The OpenRouter account is out of credits.",
    403: "OpenRouter blocked this request (moderation).",
    404: "OpenRouter has no provider for this model that meets the privacy setting. Try another AI_MODEL.",
    408: "OpenRouter timed out. Try again.",
    429: "OpenRouter is rate-limited right now. Try again in a minute.",
}


def _openrouter(system, user, max_tokens, timeout):
    if not config.OPENROUTER_API_KEY:
        raise SummaryError("OPENROUTER_API_KEY isn't set.")
    model = config.AI_MODEL or config.OPENROUTER_MODEL
    body = {
        "model": model,
        "messages": _messages(system, user),
        "max_tokens": max_tokens,
        "temperature": 0.2,
        # Only route to providers that neither store nor train on what we send.
        "provider": {"data_collection": "deny"},
    }
    if model.startswith("anthropic/"):
        # Claude's reasoning counts against max_tokens: left on, it cut the answers off (a grouping came back
        # as half a JSON object and fell back offline). Other models may not allow turning it off.
        body["reasoning"] = {"enabled": False}
    try:
        text, data = _chat(
            config.OPENROUTER_URL,
            body,
            headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}", "X-Title": "AITA"},
            timeout=timeout,
        )
    except httpx.HTTPStatusError as e:
        raise SummaryError(_OPENROUTER_ERRORS.get(e.response.status_code, f"OpenRouter returned an error ({e.response.status_code}).")) from e
    except httpx.TimeoutException as e:
        raise SummaryError("OpenRouter took too long to answer.") from e
    except httpx.HTTPError as e:
        raise SummaryError("Couldn't reach OpenRouter.") from e
    except (KeyError, IndexError, ValueError) as e:
        raise SummaryError("OpenRouter's answer wasn't readable. Try again.") from e
    if not text:
        raise SummaryError("The model returned an empty answer.")
    return text, f"OpenRouter ({data.get('model') or model})"


PROVIDERS = {"ucloud": _ucloud, "openrouter": _openrouter, "claude": _claude, "local": _local}


def available() -> bool:
    if config.AI_PROVIDER == "ucloud":
        return bool(config.UCLOUD_INFERENCE_TOK)
    if config.AI_PROVIDER == "openrouter":
        return bool(config.OPENROUTER_API_KEY)
    return config.AI_PROVIDER in PROVIDERS


NOT_SET_UP = "AI isn't set up on this server. Set UCLOUD_INFERENCE_TOK or OPENROUTER_API_KEY (or AI_PROVIDER to claude or local)."


# Seconds an AI call may take before the feature falls back to its offline answer. A request
# thread waits this long at most, so a slow provider can't freeze the room.
TIMEOUT = 15.0  # default: feedback, hints, explanations, help drafts
TIMEOUT_MODERATION = 5.0
TIMEOUT_LONG = 30.0  # summaries, the lecture note, grouping answers


def complete(system: str, user: str, max_tokens: int = 600, timeout: float = TIMEOUT) -> str:
    """One answer from the configured provider. Raises SummaryError when there is none."""
    if not available():
        raise SummaryError(NOT_SET_UP)
    return PROVIDERS[config.AI_PROVIDER](system, user, max_tokens, timeout)[0]


def summarise(conn, scope_key, analysis):
    if analysis.get("too_few"):
        raise SummaryError(f"A summary needs at least {analysis['min_group']} students to have started.")
    if available():
        user = json.dumps(context(analysis), ensure_ascii=False)
        text, label = PROVIDERS[config.AI_PROVIDER](SYSTEM, user, 600, TIMEOUT_LONG)
    else:
        text, label = offline(analysis), "Offline summary (no AI configured)"
    created = db.now()
    conn.execute("INSERT INTO summaries (scope, provider, text, created_at) VALUES (?, ?, ?, ?)", (scope_key, label, text, created))
    return {"text": text, "provider": label, "created_at": created}


def latest(conn, scope_key):
    row = conn.execute(
        "SELECT provider, text, created_at FROM summaries WHERE scope = ? ORDER BY created_at DESC LIMIT 1",
        (scope_key,),
    ).fetchone()
    return dict(row) if row else None
