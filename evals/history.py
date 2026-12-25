"""The committed record of eval runs: evals/history.jsonl, one line per run, totals only.

Each eval script calls append_run() when it finishes, so the AI health tab can show what was last measured,
and when. A line holds the date, the git commit, the model, the prompt version, the dataset and the scores by
language, with and without the model. It never holds a customer message, an id of one or a label. A run
without a model records `with_model: null`, which the console shows as "not run": no score is filled in for a
run that did not happen. Set EVAL_HISTORY=off to skip the write (a trial run you do not want on record).
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HISTORY = Path(__file__).with_name("history.jsonl")


def _git(*args: str) -> str:
    try:
        out = subprocess.run(["git", *args], capture_output=True, text=True, timeout=10, check=False)  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def _dirty() -> bool:
    """Uncommitted changes, not counting the history file itself: a run appends to it, so the first run would
    otherwise mark every later run of the same session as dirty."""
    return bool(
        _git("status", "--porcelain", "--untracked-files=no", "--", ":(top,exclude)evals/history.jsonl")
    )


def row(
    dataset: str, n: int, rules_only: dict[str, float], with_model: dict[str, float] | None, *,
    model: str, prompt_version: str, now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    return {
        "date": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        "commit": _git("rev-parse", "--short", "HEAD") or "unknown",
        "dirty": _dirty(),  # scored with uncommitted changes
        "model": model if with_model is not None else "none",
        "prompt_version": prompt_version if with_model is not None else "-",
        "dataset": dataset,
        "n": n,
        "rules_only": rules_only,
        "with_model": with_model,
    }


def append_run(
    dataset: str, n: int, rules_only: dict[str, float], with_model: dict[str, float] | None, *,
    model: str = "none", prompt_version: str = "-", path: Path = HISTORY,
) -> bool:  # fmt: skip
    """Add one line to the history. Returns False (and writes nothing) if EVAL_HISTORY=off."""
    if os.environ.get("EVAL_HISTORY", "on").strip().lower() in ("off", "0", "false", "no"):
        return False
    line = row(dataset, n, rules_only, with_model, model=model, prompt_version=prompt_version)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, sort_keys=True) + "\n")
    return True
