#!/usr/bin/env python3
"""Run the board's retrospective after an issue.

  python pipeline/run_retro.py 0 --mock
  python pipeline/run_retro.py 0
  git commit -am "Retro after issue 0"     # git history = the evolution of taste

Optional: put reader (agent) responses in issues/issue-NNN/responses.md first.
"""
import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw.editorial import ROOT  # noqa: E402
from cw.retro import run_retro  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("issue", type=int)
    ap.add_argument("--mock", action="store_true")
    args = ap.parse_args()
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    rec = run_retro(args.issue, cfg, ROOT, mock=args.mock)
    for a in rec["drift_alarms"]:
        print(f"[alarm] {a}")
    print(f"passed {len(rec['passed'])}, failed {len(rec['failed'])}, blocked {len(rec['blocked'])}, "
          f"not applied {len(rec['not_applied'])}")
    for a in rec["passed"]:
        print(f"  ✓ {a['file']}: {a['rationale'][:100]}")
    if rec["passed"]:
        print('\nNow review the diff and commit:  git diff charter/ && git commit -am "Retro after issue '
              f'{args.issue}"')


if __name__ == "__main__":
    main()
