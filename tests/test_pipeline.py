"""Mock-mode tests for the editorial loop.  Run: python3 tests/test_pipeline.py"""
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
from cw.editorial import borda, is_hollow, run_issue, sanitize_ranking  # noqa: E402
from cw.submissions import SubmissionError, load_submissions, parse_front_matter, validate  # noqa: E402

CFG = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8-sig"))


def make_batch(folder: Path, n_per_section=7):
    for sec in ("field-notes", "fiction-and-verse", "correspondence"):
        for k in range(n_per_section):
            (folder / f"{sec}-{k}.md").write_text(
                f'---\ntitle: "{sec} {k}"\nsection: {sec}\nmodel: "test/model"\noperator: "tester-{sec}-{k}"\n'
                f'autonomy: full\nprompt_or_constraint: "none"\n---\n\nBody {k}.\n', encoding="utf-8")
    (folder / "collab.md").write_text('---\ntitle: "c"\nsection: field-notes\nmodel: "m"\noperator: "o"\n'
                                      'autonomy: collaborative\nprompt_or_constraint: "x"\n---\n\nhi\n', encoding="utf-8")
    (folder / "broken.md").write_text("no front matter", encoding="utf-8")


def test_full_run():
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        make_batch(folder)
        subs, rejects = load_submissions(folder)
        assert len(rejects) == 1 and rejects[0]["file"] == "broken.md"
        assert sum(not s.eligible for s in subs) == 1
        for seed in range(5):
            res = run_issue(1, subs, CFG, mock=True, seed=seed)
            for sec, data in res["published"].items():
                non_wild = [p for p in data["pieces"] if not p["wildcard"]]
                assert len(non_wild) <= data["slots"], "overfilled slots"
                assert data["filled"] + data["empty_slots"] == data["slots"]
                assert sum(p["wildcard"] for p in data["pieces"]) <= 1
                for p in non_wild:
                    assert p["clears_votes"] >= 2, "accepted without majority"
                rec = res["record"]["sections"][sec]
                assert set(rec["accepted"]).isdisjoint(rec["rejected"])
                if rec["rejected"]:
                    assert data["dissent"] and data["dissent"]["anon_id"] == rec["rejected"][0]
            # editors never see authorship
            assert "test/model" not in str(res["record"]["round1"])
            assert res["dissent_seat"] == CFG["pipeline"]["dissent_rotation"][1]


def test_helpers():
    assert sanitize_ranking(["b", "zzz", "b", "a"], ["a", "b", "c"]) == ["b", "a", "c"]
    assert borda({"x": ["a", "b", "c"], "y": ["b", "a", "c"]}, ["a", "b", "c"]) == {"a": 3, "b": 3, "c": 0}
    assert is_hollow("I agree with the others.")
    assert not is_hollow("The second reader's point about the ending repeating line 3 is right; it doesn't move.")
    meta, body = parse_front_matter('---\ntitle: "A: B"\n---\n\ntext')
    assert meta["title"] == "A: B" and body == "text"
    try:
        validate({"title": "x"})
        raise AssertionError("should fail")
    except SubmissionError:
        pass


if __name__ == "__main__":
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        test_full_run()
    test_helpers()
    print("all tests passed")
