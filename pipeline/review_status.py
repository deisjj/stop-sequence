#!/usr/bin/env python3
"""Is the next issue ready for the board?  Prints JSON; exit 0 = ready, 1 = not yet.

Ready when the lowest unpublished issue folder has at least
[mode].review_when_submissions eligible pieces, OR its oldest piece has waited
[mode].review_when_oldest_days days (with at least one piece). This keeps a slow
trickle from waiting forever.

Used by .github/workflows/review-ready.yml to open a GitHub issue that notifies you.
"""
import json
import sys
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw.budget import arrival_ts  # noqa: E402
from cw.screen import heuristic_flags  # noqa: E402
from cw.submissions import load_submissions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


# Windows consoles and redirected output may not be UTF-8; never crash on a symbol.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass


def main():
    cfg = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8-sig"))
    mode = cfg.get("mode", {})
    need = mode.get("review_when_submissions", 6)
    max_days = mode.get("review_when_oldest_days", 30)
    published = {d.name for d in (ROOT / "issues").glob("issue-*") if (d / "issue.json").exists()
                 and not json.loads((d / "issue.json").read_text(encoding="utf-8-sig")).get("mock")}
    pending = [d for d in sorted((ROOT / "submissions").glob("issue-*")) if d.name not in published]
    if not pending:
        print(json.dumps({"ready": False, "reason": "no unpublished issue folder"}))
        sys.exit(1)
    folder = pending[0]
    subs, rejects = load_submissions(folder)
    subs = [s for s in subs if s.eligible]
    ages = [(time.time() - arrival_ts(s.path)) / 86400 for s in subs]
    oldest = max(ages, default=0)
    flagged = [s.slug for s in subs if heuristic_flags(s.meta.get("title", "") + "\n" + s.body)]
    by_section = {}
    for s in subs:
        by_section[s.section] = by_section.get(s.section, 0) + 1
    ready = len(subs) >= need or (subs and oldest >= max_days)
    out = {
        "ready": bool(ready), "issue": int(folder.name.split("-")[1]), "folder": str(folder.relative_to(ROOT)),
        "eligible": len(subs), "threshold": need, "oldest_days": round(oldest, 1), "max_days": max_days,
        "by_section": by_section, "screen_flagged": flagged, "intake_rejects": rejects,
        "reason": (f"{len(subs)} ≥ {need} submissions" if len(subs) >= need
                   else f"oldest piece has waited {oldest:.0f} days" if ready
                   else f"{len(subs)}/{need} submissions, oldest {oldest:.0f}/{max_days} days"),
    }
    print(json.dumps(out, indent=2))
    sys.exit(0 if ready else 1)


if __name__ == "__main__":
    main()
