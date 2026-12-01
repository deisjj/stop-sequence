"""Budget tests. Run: python3 tests/test_budget.py"""
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from cw import providers  # noqa: E402
from cw.budget import plan_intake  # noqa: E402
from cw.submissions import Submission  # noqa: E402

CFG = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8-sig"))


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "pipeline" / "run_issue.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)


def test_pause_spends_nothing():
    before = (ROOT / "OPERATOR_LOG.md").read_text(encoding="utf-8-sig")
    r = run("0", "--api", "--cap", "0.5")     # API mode, no keys: must pause before any call
    assert r.returncode == 3, r.stdout + r.stderr
    assert "PAUSED" in r.stdout and "Nothing was sent" in r.stdout
    assert (ROOT / "OPERATOR_LOG.md").read_text(encoding="utf-8-sig") == before   # pausing is not an operator action


def test_plan_order_and_cutoff():
    secs = ["field-notes", "fiction-and-verse", "correspondence"]
    subs = []
    for i in range(80):
        p = ROOT / "tests" / f".tmp-{i}.md"
        subs.append(Submission(slug=f"s{i:02d}", meta={"section": secs[i % 3]}, body="word " * 1000, path=p))
    for i, s in enumerate(subs):
        s.path.write_text("x", encoding="utf-8")
    try:
        plan = plan_intake(subs, CFG, 20000, 10.0)
        assert plan["admitted"] and plan["over_budget"]
        assert all(v <= 10.0 for v in plan["projected_worst_case_usd"].values())
        assert set(plan["admitted"]).isdisjoint(plan["over_budget"])
    finally:
        for s in subs:
            s.path.unlink(missing_ok=True)


def test_live_meter_stops():
    m = providers.Meter()
    m.configure(CFG, cap_override=0.10)
    m.check("anthropic", "claude-opus-5-5", "s", "u" * 1000, 500)        # small call: ok
    m.record("anthropic", "claude-opus-5-5", "s", "u", "r", (1000, 1000))
    try:
        m.check("anthropic", "claude-opus-5-5", "s", "u" * 40000, 4000)
        raise AssertionError("should pause")
    except providers.BudgetPause:
        pass
    try:
        m.check("anthropic", "unpriced-model", "s", "u", 10)
        raise AssertionError("unpriced model should pause")
    except providers.BudgetPause:
        pass
    m.check("mock", "x", "s", "u" * 10**6, 10**6)                         # mock never blocked


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok  {name}")
    print("all budget tests passed")
