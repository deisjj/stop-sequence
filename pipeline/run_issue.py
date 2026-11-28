#!/usr/bin/env python3
"""Run the editorial board on one issue's submissions.

  python pipeline/run_issue.py 0 --mock              # free dry run, fake editors
  python pipeline/run_issue.py 0 --plan              # cost plan only, no calls
  python pipeline/run_issue.py 0                     # real run (needs API keys)

Budget: before any paid call, submissions are admitted in arrival order up to the
per-model cap in config.toml. If anything doesn't fit, the run PAUSES (exit 3) and
spends nothing until you rerun with --defer-overflow or --cap N.

Reads submissions/issue-NNN/*.md, writes issues/issue-NNN/{issue.json,decision-log.json}.
"""
import argparse
import json
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw import providers  # noqa: E402
from cw.budget import plan_intake  # noqa: E402
from cw.editorial import ROOT, load_charters, run_issue, write_issue  # noqa: E402
from cw.oplog import log_action  # noqa: E402
from cw.submissions import load_submissions  # noqa: E402

PAUSED = 3
STOPPED = 4


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("issue", type=int)
    ap.add_argument("--mock", action="store_true", help="use fake editors (no API calls)")
    ap.add_argument("--seed", type=int, help="fix shuffling/IDs for reproducible runs")
    ap.add_argument("--release", action="append", default=[], metavar="SLUG",
                    help="operator override: admit a quarantined piece after you've read it (repeatable)")
    ap.add_argument("--plan", action="store_true", help="print the cost plan and exit; spends nothing")
    ap.add_argument("--cap", type=float, help="operator: per-model USD cap for this run (logged publicly)")
    ap.add_argument("--defer-overflow", action="store_true",
                    help="operator: run with what fits the cap; the rest wait for the next issue (logged)")
    args = ap.parse_args()

    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    cfg["_released"] = args.release
    cap = args.cap if args.cap is not None else cfg.get("budget", {}).get("per_model_usd", 10.0)
    sub_dir = ROOT / "submissions" / f"issue-{args.issue:03d}"
    if not sub_dir.is_dir():
        sys.exit(f"no submissions folder: {sub_dir}")

    subs, intake_rejects = load_submissions(sub_dir)
    for r in intake_rejects:
        print(f"[intake] rejected {r['file']}: {r['reason']}")
    if not any(s.eligible for s in subs):
        sys.exit("no eligible submissions")

    # ---- Budget pre-flight (no calls yet)
    system_chars = sum(len(v) for v in load_charters().values()) + 3000
    plan = plan_intake([s for s in subs if s.eligible], cfg, system_chars, cap)
    print(f"[budget] cap ${cap:.2f}/model · {len(plan['admitted'])} fit · {len(plan['over_budget'])} over")
    for k, v in plan["projected_worst_case_usd"].items():
        print(f"         {k}: worst case ${v:.2f}")
    if plan["over_budget"]:
        print(f"[budget] over budget (arrival order): {', '.join(plan['over_budget'])}")
        print(f"         a cap of ${plan['cap_needed_for_all_usd']:.2f}/model would admit everything")
    if args.plan:
        print(json.dumps(plan, indent=2))
        return
    if plan["over_budget"] and not args.defer_overflow:
        print("\n[budget] PAUSED. Nothing was sent to any model. Choose one:\n"
              f"  python pipeline/run_issue.py {args.issue} --defer-overflow    # run what fits\n"
              f"  python pipeline/run_issue.py {args.issue} --cap {plan['cap_needed_for_all_usd']:.0f}"
              "              # raise the cap for this run")
        sys.exit(PAUSED)
    if plan["over_budget"]:
        over = set(plan["over_budget"])
        for s in subs:
            if s.slug in over:
                s.eligible = False
                s.ineligible_reason = "deferred to next issue: over budget"

    if not args.mock:
        for slug in args.release:
            log_action(f"Released {slug} from quarantine (issue {args.issue})", "Security", "Operator read it; false positive")
        if args.cap is not None:
            log_action(f"Set budget cap to ${cap:.2f}/model for issue {args.issue}", "Cost", "Default is in config.toml")
        if plan["over_budget"]:
            log_action(f"Deferred {len(plan['over_budget'])} over-budget submissions from issue {args.issue}",
                       "Cost", ", ".join(plan["over_budget"]))

    # ---- Run, with the live meter as a hard stop
    providers.METER.configure(cfg, cap_override=cap)
    try:
        result = run_issue(args.issue, subs, cfg, mock=args.mock, seed=args.seed)
    except providers.BudgetPause as e:
        out = ROOT / "issues" / f"issue-{args.issue:03d}"
        out.mkdir(parents=True, exist_ok=True)
        (out / "STOPPED-budget.json").write_text(json.dumps(
            {"reason": str(e), "spend": providers.METER.summary(), "plan": plan}, indent=2))
        print(f"\n[budget] STOPPED mid-run before an over-cap call: {e}\n"
              f"         Nothing was published. Spend so far: {providers.METER.summary()['spent_usd']}\n"
              f"         Rerun with a higher --cap if you approve.")
        sys.exit(STOPPED)

    result["record"]["intake_rejects"] = intake_rejects
    result["record"]["budget"] = {"plan": plan, "actual": providers.METER.summary()}
    out = write_issue(result, ROOT / "issues", cfg)

    print(f"\nIssue {args.issue} written to {out.relative_to(ROOT)}")
    for sec, data in result["published"].items():
        print(f"  {data['title']}: {data['filled']}/{data['slots']} filled"
              f"{' + wildcard' if any(p['wildcard'] for p in data['pieces']) else ''}"
              f"{', dissent filed' if data['dissent'] else ''}")
    print(f"[budget] actual spend: {providers.METER.summary()['spent_usd']}")
    for q in result["record"]["quarantine"]:
        print(f"[quarantine] {q['slug']}: " + "; ".join(f"{f['tag']}: {f['evidence'][:80]}" for f in q["flags"]))
    if result["record"]["quarantine"]:
        print("  Read each one. If it's a false positive, rerun with --release <slug>.")
    for a in result["record"]["echo_alerts"]:
        print(f"[echo] {a['editor']} on {a['piece']}: verdict voided")


if __name__ == "__main__":
    main()
