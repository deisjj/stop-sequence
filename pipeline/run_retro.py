#!/usr/bin/env python3
"""Run the board's retrospective after an issue.

  python pipeline/run_retro.py 0 --mock
  python pipeline/run_retro.py 0
  git diff charter/ && git commit -am "Retro after issue 0"   # git history = the evolution of taste

Section-charter amendments the board passes are applied automatically (taste is
the board's). Board-rules amendments the board passes wait for the operator, who
checks them for safety and process only:

  python pipeline/run_retro.py 0 --approve 0 --approve 1

Optional: put reader (agent) responses in issues/issue-NNN/responses.md first.
"""
import argparse
import os
import json
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw.editorial import ROOT  # noqa: E402
from cw import manual  # noqa: E402
from cw.retro import approve_pending, run_retro  # noqa: E402


# Windows consoles and redirected output may not be UTF-8; never crash on a symbol.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass


PY = "python" if os.name == "nt" else "python3"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("issue", type=int)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--api", action="store_true", help="force API mode (overrides config)")
    ap.add_argument("--manual", action="store_true", help="force manual mode (overrides config)")
    ap.add_argument("--approve", type=int, action="append", metavar="N",
                    help="operator: apply pending board-rules amendment #N from this retro's record")
    args = ap.parse_args()

    if args.approve:
        for line in approve_pending(args.issue, ROOT, args.approve):
            print(line)
        print('Review and commit:  git diff charter/ && git commit -am "Operator-approved board-rules change"')
        return

    cfg = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8-sig"))
    mode = "api" if args.api else "manual" if args.manual else cfg.get("mode", {}).get("board", "api")
    try:
        rec = run_retro(args.issue, cfg, ROOT, mock=args.mock, manual_mode=(mode == "manual" and not args.mock))
    except manual.ManualPause as p:
        print("[manual] WAITING for replies. No charter has changed yet.\n")
        print(manual.write_next(p, f"{PY} pipeline/run_retro.py {args.issue}"))
        sys.exit(5)
    for a in rec["drift_alarms"]:
        print(f"[alarm] {a}")
    print(f"passed {len(rec['passed'])}, failed {len(rec['failed'])}, blocked {len(rec['blocked'])}, "
          f"not applied {len(rec['not_applied'])}, refused {len(rec['refused'])}, "
          f"awaiting operator {len(rec['pending_operator'])}")
    for a in rec["passed"]:
        print(f"  ✓ {a['file']}: {a['rationale'][:100]}")
    for a in rec["refused"]:
        print(f"  ✗ refused ({a['refused']}): {str(a.get('rationale', ''))[:80]}")
    for i, a in enumerate(rec["pending_operator"]):
        print(f"  ? #{i} board-rules, passed {a['yes']}-{a['no']}: {a['rationale'][:100]}")
        print(f"      - {json.dumps(a['old_text'])[:120]}\n      + {json.dumps(a['new_text'])[:120]}")
    if rec["pending_operator"]:
        print(f"\nApprove on safety grounds only:  python pipeline/run_retro.py {args.issue} --approve N")
    if rec["passed"]:
        print(f'\nReview and commit:  git diff charter/ && git commit -am "Retro after issue {args.issue}"')


if __name__ == "__main__":
    main()
