"""Pre-flight cost planning: decide, before any paid call, which submissions fit the budget.

Submissions are admitted in arrival order (first git commit of the file, falling back
to file mtime). Once the next piece would push ANY model's worst-case spend over the
per-model cap, intake stops there: that piece and everything after it are over budget.
The run then pauses for the operator unless told what to do (--defer-overflow / --cap).
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .providers import est_tokens
from .screen import SCREEN_SYSTEM


def arrival_ts(path: Path) -> float:
    try:
        out = subprocess.run(["git", "log", "--diff-filter=A", "--follow", "--format=%ct", "--", path.name],
                             cwd=path.parent, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10).stdout.split()
        if out:
            return float(out[-1])
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return path.stat().st_mtime


def _price(e):
    return e.get("price_in_per_mtok"), e.get("price_out_per_mtok")


def worst_case(subs, cfg: dict, system_chars: int) -> dict[str, float]:
    """Worst-case USD per model for one issue run (+ the retro that follows) over `subs`."""
    max_out = cfg.get("pipeline", {}).get("max_tokens", 4000)
    editors = cfg["editors"]
    pieces_tok = sum(est_tokens(s.body) + 200 for s in subs)
    by_sec = {}
    for s in subs:
        by_sec.setdefault(s.section, []).append(s)
    biggest = max((est_tokens(s.body) + 200 for s in subs), default=0)
    sys_tok = system_chars // 4
    out = {}
    for e in editors:
        pin, pout = _price(e)
        if pin is None or pout is None:
            out[f"{e['provider']}/{e['model']}"] = float("inf")
            continue
        slots = cfg["sections"][e["seat"]]["slots"]
        reviews = min(slots + 1, len(by_sec.get(e["seat"], [])))      # +1 wildcard
        calls_in = [sys_tok + pieces_tok] * 2                          # rank + revise
        calls_in += [sys_tok + biggest + 1500] * reviews               # reviews
        calls_in += [sys_tok + biggest + 1500] * 3                     # dissent (seat rotates; assume yes)
        calls_in += [sys_tok + pieces_tok * 2 + 4000] * 2              # retro propose + vote
        n_calls = len(calls_in)
        usd = (sum(calls_in) * pin + n_calls * max_out * pout) / 1_000_000
        out[f"{e['provider']}/{e['model']}"] = usd
    sc = cfg.get("screener")
    if sc:
        pin, pout = _price(sc)
        key = f"{sc['provider']}/{sc['model']}"
        if pin is None or pout is None:
            out[key] = float("inf")
        else:
            tin = sum(est_tokens(SCREEN_SYSTEM) + est_tokens(s.body) + 100 for s in subs)
            out[key] = (tin * pin + len(subs) * 600 * pout) / 1_000_000
    return out


def plan_intake(subs, cfg: dict, system_chars: int, cap: float) -> dict:
    ordered = sorted(subs, key=lambda s: arrival_ts(s.path))
    admitted, over = [], []
    for s in ordered:
        if over:
            over.append(s)
            continue
        trial = admitted + [s]
        if all(v <= cap for v in worst_case(trial, cfg, system_chars).values()):
            admitted.append(s)
        else:
            over.append(s)
    projected = worst_case(admitted, cfg, system_chars)
    needed = worst_case(ordered, cfg, system_chars)
    return {
        "cap_per_model_usd": cap,
        "admitted": [s.slug for s in admitted],
        "over_budget": [s.slug for s in over],
        "projected_worst_case_usd": {k: round(v, 2) for k, v in projected.items()},
        "cap_needed_for_all_usd": round(max(needed.values(), default=0), 2),
        "planned_at": datetime.now(timezone.utc).isoformat(),
    }
