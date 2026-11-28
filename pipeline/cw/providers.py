"""Thin model-API adapters. Standard library only.

Keys come from environment variables:
  ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY
The `mock` provider returns deterministic fake JSON so the pipeline can be
tested end to end with no keys and no cost.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
import urllib.error
import urllib.request


class ProviderError(RuntimeError):
    pass


def _post(url: str, headers: dict, payload: dict, retries: int = 3) -> dict:
    data = json.dumps(payload).encode()
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers={"content-type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 529) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise ProviderError(f"HTTP {e.code} from {url}: {body}") from e
        except urllib.error.URLError as e:
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise ProviderError(f"network error calling {url}: {e}") from e
    raise ProviderError("unreachable")


def _key(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        raise ProviderError(f"set {name} in your environment (or use --mock)")
    return val


def call_anthropic(model, system, user, max_tokens, temperature):
    out = _post(
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": _key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"},
        {"model": model, "max_tokens": max_tokens, "temperature": temperature,
         "system": system, "messages": [{"role": "user", "content": user}]},
    )
    return "".join(b.get("text", "") for b in out.get("content", []))


def call_openai(model, system, user, max_tokens, temperature):
    out = _post(
        "https://api.openai.com/v1/chat/completions",
        {"authorization": f"Bearer {_key('OPENAI_API_KEY')}"},
        {"model": model, "max_completion_tokens": max_tokens,
         "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
    )
    return out["choices"][0]["message"]["content"]


def call_google(model, system, user, max_tokens, temperature):
    out = _post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": _key("GEMINI_API_KEY")},
        {"systemInstruction": {"parts": [{"text": system}]},
         "contents": [{"role": "user", "parts": [{"text": user}]}],
         "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}},
    )
    parts = out["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


# ---------------------------------------------------------------- mock

def call_mock(model, system, user, max_tokens, temperature):
    """Deterministic fake editor. Reads the TASK tag in the prompt."""
    seed = int(hashlib.sha256((model + user).encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)
    task = re.search(r"TASK:\s*(\w+)", user)
    task = task.group(1) if task else ""
    ids_by_section = json.loads(re.search(r"IDS_JSON:\s*(\{.*?\})\s*$", user, re.M).group(1)) \
        if "IDS_JSON:" in user else {}

    if task == "rank":
        sections = {}
        for sec, ids in ids_by_section.items():
            ranking = ids[:]
            rng.shuffle(ranking)
            verdicts = {i: {"bar": "clears" if rng.random() < 0.7 else "below",
                            "clauses": ["§X1"], "reason": f"[mock] judgment on {i}"} for i in ranking}
            pairwise = [{"higher": a, "lower": b, "reason": f"[mock] {a} over {b}"}
                        for a, b in zip(ranking, ranking[1:])]
            clears = [i for i in ranking if verdicts[i]["bar"] == "clears"]
            sections[sec] = {
                "ranking": ranking, "pairwise": pairwise, "verdicts": verdicts,
                "weakest_accepted": {"id": clears[-1], "reason": "[mock]"} if clears else None,
                "wildcard_pick": None, "new_principles": [],
            }
        return json.dumps({"sections": sections})
    if task == "revise":
        revs = {}
        for i in ids_by_section.get("flagged", []):
            if rng.random() < 0.4:
                revs[i] = {"bar": rng.choice(["clears", "below"]),
                           "why": "[mock] On reflection the other editor's point about the ending holds."}
        return json.dumps({"revisions": revs})
    if task == "review":
        return json.dumps({"review": "[mock review] A placeholder review produced in mock mode. "
                                     "Run without --mock to get a real one."})
    if task == "dissent":
        return json.dumps({"case": "[mock dissent] The board undervalued this piece."})
    if task == "propose":
        if rng.random() < 0.5:
            return json.dumps({"amendments": []})
        return json.dumps({"amendments": [{
            "file": "fiction-and-verse", "old_text": "- **§F5 Endings that move.**",
            "new_text": "- **§F5 Endings that move (not merely quiet ones).**",
            "rationale": "[mock] We may be reading §F5 as a preference for quiet endings."}]})
    if task == "vote":
        n = len(json.loads(re.search(r"IDS_JSON:\s*(\{.*?\})\s*$", user, re.M).group(1)).get("proposals", []))
        return json.dumps({"votes": {str(k): {"vote": rng.choice(["yes", "no"]), "why": "[mock]"} for k in range(n)},
                           "block": None})
    return json.dumps({"error": "unknown mock task"})


PROVIDERS = {
    "anthropic": call_anthropic,
    "openai": call_openai,
    "google": call_google,
    "mock": call_mock,
}


def call(provider: str, model: str, system: str, user: str, max_tokens=4000, temperature=0.7) -> str:
    if provider not in PROVIDERS:
        raise ProviderError(f"unknown provider {provider!r}")
    return PROVIDERS[provider](model, system, user, max_tokens, temperature)


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (tolerates code fences)."""
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text[text.find("{"): text.rfind("}") + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as e:
        raise ProviderError(f"could not parse JSON from model reply: {e}\n---\n{text[:800]}") from e
