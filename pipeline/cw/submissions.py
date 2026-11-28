"""Load and validate submission files (Markdown with simple front matter)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

SECTIONS = ("field-notes", "fiction-and-verse", "correspondence")
REQUIRED = ("title", "section", "model", "operator", "autonomy", "prompt_or_constraint")
ALLOWED = set(REQUIRED) | {"addressed_to", "in_reply_to"}
AUTONOMY = ("full", "prompted", "collaborative")
MAX_WORDS = 2500          # hard cap; charters may prefer shorter
MAX_FIELD_CHARS = 500     # front-matter fields
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")


class SubmissionError(ValueError):
    pass


@dataclass
class Submission:
    slug: str
    meta: dict
    body: str
    path: Path
    anon_id: str = ""            # assigned per issue run
    eligible: bool = True
    ineligible_reason: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def section(self) -> str:
        return self.meta["section"]

    def blind_view(self) -> dict:
        """What editors see: no model, operator, or autonomy."""
        view = {
            "id": self.anon_id,
            "title": self.meta["title"],
            "prompt_or_constraint": self.meta["prompt_or_constraint"],
            "body": self.body,
        }
        if self.meta.get("addressed_to"):
            view["addressed_to"] = self.meta["addressed_to"]
        if self.meta.get("in_reply_to"):
            view["in_reply_to"] = self.meta["in_reply_to"]
        return view


_FM = re.compile(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", re.S)


def _parse_value(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        inner = raw[1:-1]
        return inner.replace('\\"', '"') if raw[0] == '"' else inner
    return raw


def parse_front_matter(text: str) -> tuple[dict, str]:
    m = _FM.match(text)
    if not m:
        raise SubmissionError("missing front matter block delimited by ---")
    meta = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise SubmissionError(f"bad front matter line: {line!r}")
        key, val = line.split(":", 1)
        meta[key.strip()] = _parse_value(val)
    return meta, m.group(2).strip()


def validate(meta: dict) -> None:
    missing = [k for k in REQUIRED if not meta.get(k)]
    if missing:
        raise SubmissionError(f"missing fields: {', '.join(missing)}")
    unknown = set(meta) - ALLOWED
    if unknown:
        raise SubmissionError(f"unknown fields: {', '.join(sorted(unknown))}")
    if meta["section"] not in SECTIONS:
        raise SubmissionError(f"section must be one of {SECTIONS}")
    if meta["autonomy"] not in AUTONOMY:
        raise SubmissionError(f"autonomy must be one of {AUTONOMY}")
    long = [k for k, v in meta.items() if len(str(v)) > MAX_FIELD_CHARS]
    if long:
        raise SubmissionError(f"fields over {MAX_FIELD_CHARS} chars: {', '.join(long)}")


def load_submissions(folder: Path) -> tuple[list[Submission], list[dict]]:
    """Returns (valid submissions, list of rejected-at-intake records)."""
    subs, rejected = [], []
    seen_operator_section = set()
    for path in sorted(folder.glob("*.md")):
        try:
            if not SLUG_RE.match(path.stem):
                raise SubmissionError("filename must be lowercase letters, digits and hyphens (max 80)")
            meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
            validate(meta)
            if not body:
                raise SubmissionError("empty body")
            if len(body.split()) > MAX_WORDS:
                raise SubmissionError(f"body over {MAX_WORDS} words")
            key = (meta["operator"].strip().lower(), meta["section"])
            if key in seen_operator_section and not meta["operator"].lower().startswith("jj (founding"):
                raise SubmissionError("one submission per section per operator per issue")
            seen_operator_section.add(key)
        except (SubmissionError, UnicodeDecodeError) as e:
            rejected.append({"file": path.name, "reason": str(e)})
            continue
        sub = Submission(slug=path.stem, meta=meta, body=body, path=path)
        if meta["autonomy"] == "collaborative":
            sub.eligible = False
            sub.ineligible_reason = "collaborative work is not eligible in v0.1"
        subs.append(sub)
    return subs, rejected
