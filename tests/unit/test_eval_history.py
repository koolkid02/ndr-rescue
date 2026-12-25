"""evals/history.py: one totals-only line per run, no invented scores, and it can be switched off."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.console import ai_health
from evals import history

RULES = {"en": 93.3, "hi": 93.2, "hinglish": 95.2, "ta": 91.5, "ALL": 93.5}
MODEL = {"en": 97.8, "hi": 100.0, "hinglish": 97.6, "ta": 97.9, "ALL": 98.2}


def test_a_run_appends_one_line_with_totals_only(tmp_path: Path) -> None:
    path = tmp_path / "h.jsonl"
    assert history.append_run(
        "samples", 279, RULES, MODEL, model="gemini-x", prompt_version="ab12cd34", path=path
    )
    assert history.append_run(
        "heldout", 59, RULES, None, model="gemini-x", prompt_version="ab12cd34", path=path
    )
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(lines) == 2
    first, second = lines
    assert set(first) == {
        "date",
        "commit",
        "dirty",
        "model",
        "prompt_version",
        "dataset",
        "n",
        "rules_only",
        "with_model",
    }
    assert (
        first["model"] == "gemini-x"
        and first["prompt_version"] == "ab12cd34"
        and first["with_model"]["ALL"] == 98.2
    )
    assert (
        second["with_model"] is None and second["model"] == "none" and second["prompt_version"] == "-"
    )  # a rules-only run
    assert first["commit"] and datetime.fromisoformat(first["date"]).tzinfo is not None


def test_the_console_reads_what_the_scripts_wrote(tmp_path: Path) -> None:
    path = tmp_path / "h.jsonl"
    history.append_run("samples", 279, RULES, MODEL, model="m", prompt_version="p", path=path)
    runs = ai_health.scores(path)["runs"]
    assert runs[0]["dataset"] == "samples" and runs[0]["rules_only"]["en"] == 93.3 and runs[0]["n"] == 279


def test_it_can_be_switched_off_and_then_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "h.jsonl"
    monkeypatch.setenv("EVAL_HISTORY", "off")
    assert history.append_run("samples", 1, RULES, None, path=path) is False and not path.exists()


def test_the_row_helper_is_deterministic_for_a_given_time() -> None:
    r = history.row(
        "samples",
        3,
        RULES,
        None,
        model="m",
        prompt_version="p",
        now=datetime(2026, 12, 24, 9, 30, 15, tzinfo=UTC),
    )
    assert r["date"] == "2026-12-24T09:30:15+00:00" and r["with_model"] is None


def test_dirty_ignores_the_history_file_but_not_other_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    from evals.history import _dirty

    def git(*a: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "history.jsonl").write_text("a\n")
    (tmp_path / "code.py").write_text("x = 1\n")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "start")
    monkeypatch.chdir(tmp_path)
    assert _dirty() is False
    (tmp_path / "evals" / "history.jsonl").write_text("a\nb\n")  # an earlier run appended a line
    assert _dirty() is False
    (tmp_path / "code.py").write_text("x = 2\n")  # a real change still counts
    assert _dirty() is True
