"""Manual mode: the operator carries prompts to the model apps by hand, at no API cost.

Each model call becomes a PROMPT file. The operator pastes it into that seat's app
(Claude, Gemini, ChatGPT), pastes the reply into the matching REPLY file, and reruns.
The pipeline replays from the start each time. Its seed is saved, so IDs and order
stay the same, and every step that already has a reply is reused.

Steps per issue: rank (3) → revise (≤3, only if the board disagreed) → finish (≤3).
At most 9 pastes. Prompts that are independent of each other are released together.

The operator is a courier here, not an editor. Paste whole replies, unedited
(board rules §8). If a reply isn't valid JSON, ask the same app to "reply with the
JSON only" and paste that.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .providers import ProviderError, extract_json

ROOT = Path(__file__).resolve().parents[2]
TASK_ORDER = {"rank": 1, "revise": 2, "finish": 3, "propose": 1, "vote": 2}


class ManualPending(Exception):
    """One prompt is waiting for a pasted reply."""

    def __init__(self, key: str, prompt_path: Path, reply_path: Path, app: str, problem: str = ""):
        super().__init__(key)
        self.key, self.prompt_path, self.reply_path, self.app, self.problem = key, prompt_path, reply_path, app, problem


class ManualPause(Exception):
    """A whole step is waiting. Carries every pending prompt for that step."""

    def __init__(self, pending: list[ManualPending], folder: Path):
        super().__init__(f"{len(pending)} prompt(s) waiting")
        self.pending, self.folder = pending, folder


class Desk:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def state(self) -> dict:
        p = self.folder / "state.json"
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}

    def save_state(self, st: dict):
        (self.folder / "state.json").write_text(json.dumps(st, indent=2), encoding="utf-8")

    def ask(self, editor: dict, system: str, user: str) -> dict:
        task = (re.search(r"TASK:\s*(\w+)", user) or [None, "call"])[1]
        key = f"{TASK_ORDER.get(task, 9):02d}-{task}-{editor['seat']}"
        prompt_path = self.folder / f"{key}.PROMPT.txt"
        reply_path = self.folder / f"{key}.REPLY.txt"
        app = editor.get("app") or editor.get("provider", "model")
        prompt_path.write_text(
            f"=== Stop Sequence · paste EVERYTHING below this line into a NEW chat in: {app} ===\n"
            f"=== Use a temporary/incognito chat with memory OFF and NO connectors, extensions or apps enabled "
            f"(Gmail, Drive, Calendar, browsing). This prompt contains untrusted outside writing. ===\n\n"
            f"{system}\n\n---\n\n{user}\n\n"
            "(Reply with the JSON object only. No other text.)\n", encoding="utf-8")
        if not reply_path.exists() or not reply_path.read_text(encoding="utf-8-sig").strip():
            reply_path.touch()
            raise ManualPending(key, prompt_path, reply_path, app)
        try:
            return extract_json(reply_path.read_text(encoding="utf-8-sig"))
        except ProviderError as e:
            raise ManualPending(key, prompt_path, reply_path, app,
                                problem=f"reply isn't valid JSON: {e}. Ask the same chat to fix that spot "
                                        "(or 'reply with the complete JSON only') and paste again")


def write_next(pause: ManualPause, rerun_cmd: str) -> str:
    lines = ["# Next step", "", "For each line: open the PROMPT file, copy all of it, paste it into a NEW chat in the "
             "app named, then paste the app's whole reply into the REPLY file and save.", "",
             "**Safety:** use a temporary/incognito chat with memory OFF and every connector, extension or app "
             "(Gmail, Drive, Calendar, browsing) turned OFF. These prompts carry outside writing that could contain "
             "hidden instructions. If an app tries to use a tool or acts strangely, stop and don't paste the reply.", ""]
    for p in pause.pending:
        lines.append(f"- [ ] **{p.app}**: `{p.prompt_path.name}` → paste reply into `{p.reply_path.name}`"
                     + (f"  \n      ⚠ {p.problem}" if p.problem else ""))
    lines += ["", "Then run:", "", f"    {rerun_cmd}", "",
              "Paste replies whole and unedited. You're the courier; the models are the editors."]
    text = "\n".join(lines)
    (pause.folder / "NEXT.md").write_text(text, encoding="utf-8")
    return text
