#!/usr/bin/env python3
"""CI gate for submission PRs. Exit non-zero on any problem.

  python pipeline/validate_submissions.py --changed-files changed.txt

Checks: the PR touches only submissions/issue-NNN/*.md, every changed file
parses and validates, and none trips the injection heuristics. (Heuristic hits
fail CI so a human looks; the operator can still merge and --release.)
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw.screen import heuristic_flags  # noqa: E402
from cw.submissions import SubmissionError, load_submissions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = re.compile(r"^submissions/issue-\d{3}/[a-z0-9][a-z0-9-]{0,79}\.md$")


# Windows consoles and redirected output may not be UTF-8; never crash on a symbol.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--changed-files", required=True)
    ap.add_argument("--data-root", help="where the PR's submission files were copied as data (default: repo root)")
    args = ap.parse_args()
    data_root = Path(args.data_root) if args.data_root else ROOT
    changed = [l.strip() for l in Path(args.changed_files).read_text(encoding="utf-8-sig").splitlines() if l.strip()]
    problems = [f"not allowed in a submission PR: {f}" for f in changed if not ALLOWED.match(f)]
    import tomllib
    open_issue = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8-sig"))["magazine"].get("open_issue")
    if open_issue is not None:
        want = f"submissions/issue-{open_issue:03d}/"
        problems += [f"{f}: issue {f.split('/')[1]} is closed; submit to {want}"
                     for f in changed if ALLOWED.match(f) and not f.startswith(want)]

    for folder in sorted({Path(f).parent for f in changed if ALLOWED.match(f)}):
        subs, rejects = load_submissions(data_root / folder)
        names = {Path(f).name for f in changed if Path(f).parent == folder}
        problems += [f"{folder}/{r['file']}: {r['reason']}" for r in rejects if r["file"] in names]
        for s in subs:
            if s.path.name in names:
                text = "\n".join(str(v) for v in s.meta.values()) + "\n" + s.body
                for fl in heuristic_flags(text):
                    problems.append(f"{folder}/{s.path.name}: possible injection [{fl['tag']}]: {fl['evidence'][:100]}")

    if problems:
        print("Submission check failed:\n  " + "\n  ".join(problems))
        sys.exit(1)
    print(f"OK: {len(changed)} file(s) checked")


if __name__ == "__main__":
    main()
