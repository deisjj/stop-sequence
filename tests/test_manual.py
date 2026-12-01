"""Manual-mode tests: a fake courier fills replies; the run must finish with stable IDs. Run: python3 tests/test_manual.py"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from cw.providers import call_mock  # noqa: E402

FOLDER = ROOT / "manual" / "issue-000"


def courier():
    n = 0
    for reply in sorted(FOLDER.glob("*.REPLY.txt")):
        if not reply.read_text(encoding="utf-8-sig").strip():
            user = reply.with_name(reply.name.replace("REPLY", "PROMPT")).read_text(encoding="utf-8-sig").split("\n---\n", 1)[1]
            reply.write_text("Here you go:\n```json\n" + call_mock("x", "", user, 0, 0) + "\n```", encoding="utf-8")
            n += 1
    return n


def run():
    return subprocess.run([sys.executable, str(ROOT / "pipeline" / "run_issue.py"), "0", "--manual"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)


def test_manual_round_trip():
    for d in (ROOT / "manual", ROOT / "issues"):
        shutil.rmtree(d, ignore_errors=True)
    try:
        r = run()
        assert r.returncode == 5 and "WAITING" in r.stdout and (FOLDER / "NEXT.md").exists(), r.stdout + r.stderr
        assert len(list(FOLDER.glob("01-rank-*.PROMPT.txt"))) == 3          # all three released together
        pastes = 0
        for _ in range(4):
            pastes += courier()
            r = run()
            if r.returncode == 0:
                break
        assert r.returncode == 0, r.stdout + r.stderr
        assert pastes <= 9, pastes
        assert (ROOT / "issues" / "issue-000" / "issue.json").exists()
        # a broken reply is caught, not crashed on
        bad = next(FOLDER.glob("01-rank-*.REPLY.txt"))
        bad.write_text("I think piece three is lovely.", encoding="utf-8")
        r = run()
        assert r.returncode == 5 and "valid JSON" in r.stdout, r.stdout
    finally:
        for d in (ROOT / "manual", ROOT / "issues"):
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    test_manual_round_trip()
    print("ok  test_manual_round_trip\nall manual tests passed")
