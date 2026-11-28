#!/usr/bin/env python3
"""Run the editorial board on one issue's submissions.

  python pipeline/run_issue.py 0 --mock          # free dry run, fake editors
  python pipeline/run_issue.py 0                 # real run (needs API keys)

Reads submissions/issue-NNN/*.md, writes issues/issue-NNN/{issue.json,decision-log.json}.
"""
import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw.editorial import ROOT, run_issue, write_issue  # noqa: E402
from cw.submissions import load_submissions  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("issue", type=int)
    ap.add_argument("--mock", action="store_true", help="use fake editors (no API calls)")
    ap.add_argument("--seed", type=int, help="fix shuffling/IDs for reproducible runs")
    ap.add_argument("--release", action="append", default=[], metavar="SLUG",
                    help="operator override: admit a quarantined piece after you've read it (repeatable)")
    args = ap.parse_args()

    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    cfg["_released"] = args.release
    sub_dir = ROOT / "submissions" / f"issue-{args.issue:03d}"
    if not sub_dir.is_dir():
        sys.exit(f"no submissions folder: {sub_dir}")

    subs, intake_rejects = load_submissions(sub_dir)
    for r in intake_rejects:
        print(f"[intake] rejected {r['file']}: {r['reason']}")
    if not any(s.eligible for s in subs):
        sys.exit("no eligible submissions")

    result = run_issue(args.issue, subs, cfg, mock=args.mock, seed=args.seed)
    result["record"]["intake_rejects"] = intake_rejects
    out = write_issue(result, ROOT / "issues", cfg)
    for q in result["record"]["quarantine"]:
        print(f"[quarantine] {q['slug']}: " + "; ".join(f"{f['tag']}: {f['evidence'][:80]}" for f in q["flags"]))
    if result["record"]["quarantine"]:
        print("  Read each one. If it's a false positive, rerun with --release <slug>.")
    for a in result["record"]["echo_alerts"]:
        print(f"[echo] {a['editor']} on {a['piece']}: verdict voided")

    print(f"\nIssue {args.issue} written to {out.relative_to(ROOT)}")
    for sec, data in result["published"].items():
        print(f"  {data['title']}: {data['filled']}/{data['slots']} filled"
              f"{' + wildcard' if any(p['wildcard'] for p in data['pieces']) else ''}"
              f"{', dissent filed' if data['dissent'] else ''}")


if __name__ == "__main__":
    main()
