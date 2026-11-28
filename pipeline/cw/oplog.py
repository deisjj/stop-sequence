"""Append operator actions to the public OPERATOR_LOG.md (board rules §8.3)."""
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def log_action(action: str, category: str, detail: str) -> None:
    clean = lambda s: str(s).replace("|", "/").replace("\n", " ")
    line = f"| {datetime.now(timezone.utc).date()} | {clean(action)} | {clean(category)} | {clean(detail)} |\n"
    with (ROOT / "OPERATOR_LOG.md").open("a", encoding="utf-8") as f:
        f.write(line)
