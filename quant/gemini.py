"""Talks to Google's Gemini through its web API (free key from aistudio.google.com)."""
import time

import requests

from quant.config import gemini_key

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
# Tried in order; the first one the key can use is remembered
MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]  # 2.5 Flash was retired for new users
# Newer models "think" before answering, which is slow; keep it low. 2.5 uses a budget instead.
THINKING = {}  # per-model thinking settings, if a model ever needs its own
DEFAULT_THINKING = {"thinkingLevel": "low"}
_working_model = None
last_calls = []  # what happened on the last generate(): one entry per request (model, result, seconds)


class GeminiError(Exception):
    """A problem worth showing to the user in plain words."""


def model_name():
    return _working_model or MODELS[0]


def generate(contents, system="", tools=None, json_schema=None, temperature=0.2, models=None, thinking=None,
             timeout=90):
    """Sends one request and returns Gemini's reply content: {"role": "model", "parts": [...]}.

    contents:    the conversation so far, as Gemini "contents"
    tools:       function declarations the model may ask to call
    json_schema: if given, the reply is JSON in this shape
    models:      the models to try, in order (default MODELS, starting with the one that worked last)
    thinking:    thinking setting for the newer models (default "low")
    timeout:     seconds to wait for an answer before moving on to the next model
    """
    global _working_model
    key = gemini_key()
    if not key:
        raise GeminiError("Quant AI needs a free Gemini API key. Get one at aistudio.google.com, paste it "
                          "between the quotes after \"gemini_api_key\" in config.json, and restart Quant AI.")
    body = {"contents": contents, "generationConfig": {"temperature": temperature}}
    if system:
        body["system_instruction"] = {"parts": [{"text": system}]}
    if tools:
        body["tools"] = [{"functionDeclarations": tools}]
    if json_schema:
        body["generationConfig"]["responseMimeType"] = "application/json"
        body["generationConfig"]["responseSchema"] = json_schema

    # Start with the model that worked last time, but fall back to the others if it is busy
    if models:
        order = list(models)
    else:
        order = [_working_model] + [m for m in MODELS if m != _working_model] if _working_model else MODELS
    del last_calls[:]
    busy = limited = slow = False
    for model in order:
        with_thinking = dict(body, generationConfig=dict(
            body["generationConfig"], thinkingConfig=THINKING.get(model, thinking or DEFAULT_THINKING)))
        reply = None
        for attempt in range(2):  # a busy model often answers on the second try
            started = time.time()
            try:
                reply = _post(model, with_thinking, key, timeout)
                if reply.status_code == 400 and "thinking" in reply.text.lower():
                    reply = _post(model, body, key, timeout)  # this model does not accept the thinking setting
            except requests.Timeout:
                # A stuck request rarely recovers: move straight on to the next model instead of waiting again
                last_calls.append({"model": model, "result": f"no answer within {timeout}s", "seconds": time.time() - started})
                slow, reply = True, None
                break
            except requests.RequestException:
                last_calls.append({"model": model, "result": "connection dropped", "seconds": time.time() - started})
                if attempt == 0:  # dropped connections are usually a one-off: try once more
                    time.sleep(3)
                    continue
                raise GeminiError("Could not reach Gemini. Check your internet connection.")
            last_calls.append({"model": model, "result": {200: "ok", 429: "free limit reached", 500: "server error",
                               503: "busy"}.get(reply.status_code, f"error {reply.status_code}"),
                               "seconds": time.time() - started,
                               **({"detail": reply.text[:300]} if reply.status_code != 200 else {})})
            if reply.status_code in (500, 503) and attempt == 0:
                time.sleep(1)
                continue
            break
        if reply is None:
            continue
        if reply.status_code == 404:
            continue  # this model is not available to the key; try the next one
        if reply.status_code in (500, 503):
            busy = True
            continue  # Google's servers are overloaded for this model; try the next one
        if reply.status_code == 429:
            limited = True
            continue  # the free limit is per model, so another model may still have some left
        if reply.status_code in (400, 401, 403):
            raise GeminiError(f"Gemini refused the request ({reply.status_code}). Check the API key in "
                              f"config.json. Details: {reply.text[:200]}")
        if reply.status_code != 200:
            raise GeminiError(f"Gemini answered with an error ({reply.status_code}): {reply.text[:200]}")
        if not models:
            _working_model = model
        candidates = reply.json().get("candidates") or []
        if not candidates or "content" not in candidates[0]:
            raise GeminiError("Gemini sent back an empty answer. Try asking again in different words.")
        content = candidates[0]["content"]
        content.setdefault("role", "model")
        content.setdefault("parts", [])
        return content
    if slow and not (busy or limited):
        raise GeminiError("Gemini is answering very slowly right now (no reply within "
                          f"{timeout} seconds). This is on Google's side; try again in a minute.")
    if busy:
        raise GeminiError("Google's Gemini servers are very busy right now (error 503). This is on Google's "
                          "side and usually passes within a few minutes. Try again shortly.")
    if limited:
        raise GeminiError("You have reached Gemini's free limit for now. Wait a minute "
                          "(or until tomorrow for the daily limit) and try again.")
    raise GeminiError("None of the Gemini models in quant/gemini.py are available to your key. "
                      "Check the current model names at ai.google.dev/gemini-api/docs/models.")


def _post(model, body, key, timeout=90):
    return requests.post(f"{BASE}/{model}:generateContent", headers={"x-goog-api-key": key},
                         json=body, timeout=(10, timeout))


def text_of(content):
    """The plain text parts of a reply (skipping hidden thought parts)."""
    return "".join(p.get("text", "") for p in content.get("parts", []) if not p.get("thought"))


def image_part(data, mime_type="image/jpeg"):
    """A picture (or PDF) to send to Gemini, from its raw bytes."""
    import base64
    return {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(data).decode()}}
