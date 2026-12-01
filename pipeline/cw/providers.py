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
    u = out.get("usage", {})
    return "".join(b.get("text", "") for b in out.get("content", [])), (u.get("input_tokens"), u.get("output_tokens"))


def call_openai(model, system, user, max_tokens, temperature):
    out = _post(
        "https://api.openai.com/v1/chat/completions",
        {"authorization": f"Bearer {_key('OPENAI_API_KEY')}"},
        {"model": model, "max_completion_tokens": max_tokens,
         "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
    )
    u = out.get("usage", {})
    return out["choices"][0]["message"]["content"], (u.get("prompt_tokens"), u.get("completion_tokens"))


def call_google(model, system, user, max_tokens, temperature):
    out = _post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        {"x-goog-api-key": _key("GEMINI_API_KEY")},
        {"systemInstruction": {"parts": [{"text": system}]},
         "contents": [{"role": "user", "parts": [{"text": user}]}],
         "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}},
    )
    parts = out["candidates"][0]["content"]["parts"]
    u = out.get("usageMetadata", {})
    return "".join(p.get("text", "") for p in parts), (u.get("promptTokenCount"), u.get("candidatesTokenCount"))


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
    if task == "finish":
        ids = json.loads(re.search(r"IDS_JSON:\s*(\{.*\})\s*$", user, re.M).group(1))
        return json.dumps({"reviews": {i: "[mock review] Placeholder written in mock mode." for i in ids["review"]},
                           "dissents": {i: "[mock dissent] The board undervalued this piece." for i in ids["dissent"]}})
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


class BudgetPause(RuntimeError):
    """Raised before a call that could push a model past its spending cap."""


def est_tokens(text: str) -> int:
    return len(text) // 4 + 1   # rough: ~4 characters per token


class Meter:
    """Tracks spend per model and refuses any call whose worst case would break the cap.

    Worst case = estimated input + the full max_tokens of output, so the cap
    holds even if every reply runs long. Real usage from the API replaces the
    estimate once a call returns.
    """

    def __init__(self):
        self.cap_usd = None
        self.prices = {}      # "provider/model" -> (usd per M input, usd per M output)
        self.spent = {}       # "provider/model" -> usd
        self.calls = []

    def configure(self, cfg: dict, cap_override: float | None = None):
        b = cfg.get("budget", {})
        self.cap_usd = cap_override if cap_override is not None else b.get("per_model_usd")
        for e in cfg.get("editors", []) + ([cfg["screener"]] if cfg.get("screener") else []):
            if "price_in_per_mtok" in e and "price_out_per_mtok" in e:
                self.prices[f"{e['provider']}/{e['model']}"] = (e["price_in_per_mtok"], e["price_out_per_mtok"])

    def cost(self, key, tin, tout):
        pin, pout = self.prices.get(key, (0.0, 0.0))
        return (tin * pin + tout * pout) / 1_000_000

    def check(self, provider, model, system, user, max_tokens):
        if provider == "mock" or self.cap_usd is None:
            return
        key = f"{provider}/{model}"
        if key not in self.prices:
            raise BudgetPause(f"no price set for {key} in config.toml; refusing to spend without a cap")
        worst = self.cost(key, est_tokens(system + user), max_tokens)
        if self.spent.get(key, 0) + worst > self.cap_usd:
            raise BudgetPause(f"{key}: spent ${self.spent.get(key, 0):.2f}, next call could cost up to ${worst:.2f}, "
                              f"cap is ${self.cap_usd:.2f}")

    def record(self, provider, model, system, user, reply, usage):
        key = f"{provider}/{model}"
        tin, tout = usage if usage and all(isinstance(x, int) for x in usage) else (est_tokens(system + user), est_tokens(reply))
        c = self.cost(key, tin, tout) if provider != "mock" else 0.0
        self.spent[key] = self.spent.get(key, 0) + c
        self.calls.append({"model": key, "in": tin, "out": tout, "usd": round(c, 4)})

    def summary(self) -> dict:
        return {"cap_per_model_usd": self.cap_usd, "spent_usd": {k: round(v, 4) for k, v in self.spent.items()},
                "calls": len(self.calls)}


METER = Meter()


def call(provider: str, model: str, system: str, user: str, max_tokens=4000, temperature=0.7) -> str:
    if provider not in PROVIDERS:
        raise ProviderError(f"unknown provider {provider!r}")
    METER.check(provider, model, system, user, max_tokens)
    out = PROVIDERS[provider](model, system, user, max_tokens, temperature)
    text, usage = out if isinstance(out, tuple) else (out, None)
    METER.record(provider, model, system, user, text, usage)
    return text


def _escape_inner_quotes(s: str) -> str:
    """Escape quotes inside strings that a model forgot to escape, e.g. "the "director" title".
    A quote ends a string only if the next non-space character is one of : , } ]"""
    out, in_str, i, n = [], False, 0, len(s)
    while i < n:
        c = s[i]
        if not in_str:
            out.append(c)
            if c == '"':
                in_str = True
        elif c == "\\":
            out.append(s[i:i + 2]); i += 1
        elif c == '"':
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j >= n or s[j] in ":,}]":
                out.append(c); in_str = False
            else:
                out.append('\\"')
        elif c in "\n\r\t":
            out.append({"\n": "\\n", "\r": "\\r", "\t": "\\t"}[c])
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _strip_comments(s: str) -> str:
    out, in_str, i = [], False, 0
    while i < len(s):
        c = s[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(s[i + 1:i + 2]); i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True; out.append(c)
        elif s.startswith("//", i):
            while i < len(s) and s[i] != "\n":
                i += 1
            continue
        elif s.startswith("/*", i):
            end = s.find("*/", i + 2)
            i = len(s) if end < 0 else end + 2
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out)


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply, forgiving common model slip-ups:
    chatter or code fences around it, trailing commas, // comments, curly quotes used as
    delimiters, unescaped quotes inside strings, raw newlines inside strings."""
    text = text.lstrip("\ufeff")
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    first, last = text.find("{"), text.rfind("}")
    if first < 0:
        raise ProviderError("no JSON object found in the reply (no '{' at all)")
    base = fenced.group(1) if fenced else (text[first:last + 1] if last > first else text[first:])
    # Copy buttons in some chat apps escape Markdown characters: \[ \] \_ \* \# ... JSON only allows
    # \" \\ \/ \b \f \n \r \t \uXXXX, so drop the backslash before anything else.
    base = re.sub(r"\\(.)", lambda m: m.group(0) if m.group(1) in '"\\/bfnrtu' else m.group(1), base, flags=re.S)
    attempts = [base]
    no_comments = _strip_comments(base)
    no_trailing = re.sub(r",\s*([}\]])", r"\1", no_comments)
    attempts += [no_comments, no_trailing]
    if '"' not in base:  # whole reply uses curly quotes as delimiters
        attempts.append(re.sub(r",\s*([}\]])", r"\1", base.replace("\u201c", '"').replace("\u201d", '"')))
    attempts.append(_escape_inner_quotes(no_trailing))
    first_err = None
    for cand in attempts:
        try:
            obj, _ = json.JSONDecoder().raw_decode(cand)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError as e:
            first_err = first_err or (e, cand)
    e, cand = first_err
    snippet = cand[max(0, e.pos - 60): e.pos + 60].replace("\n", " ")
    hint = ""
    if cand.count("{") > cand.count("}"):
        hint = " The reply looks CUT OFF (more { than }). Ask the app to continue, or to resend the complete JSON."
    raise ProviderError(f"{e.msg} at character {e.pos} of {len(cand)}, near: ...{snippet}...{hint}") from e
