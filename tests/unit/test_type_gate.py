"""Model calls accept only SafeText, and only the guard can make one."""

from __future__ import annotations

import ast
import copy
import pickle
from pathlib import Path

import pytest

from app.llm.gate import complete, require_safe
from app.privacy.masker import mask
from app.privacy.safe_text import SafeText

ROOT = Path(__file__).resolve().parents[2]


def test_safe_text_cannot_be_built_directly() -> None:
    with pytest.raises(TypeError):
        SafeText("hello")


def test_plain_string_is_refused_at_runtime() -> None:
    with pytest.raises(TypeError):
        require_safe("hello")
    with pytest.raises(TypeError):
        complete("hello")  # type: ignore[arg-type]


def test_guard_output_passes_the_gate() -> None:
    safe = mask("Haan sahi hai", None)
    assert require_safe(safe) is safe
    with pytest.raises(NotImplementedError):  # past the gate, no model is wired in yet
        complete(safe)


def test_concatenating_safe_text_gives_a_plain_string() -> None:
    assert type(mask("ok", None) + " more") is str


def test_copy_and_pickle_stay_safe_text() -> None:
    safe = mask("Haan sahi hai", None)
    assert type(copy.copy(safe)) is SafeText
    assert type(pickle.loads(pickle.dumps(safe))) is SafeText  # noqa: S301


def test_nothing_outside_the_privacy_package_can_issue_safe_text() -> None:
    offenders: list[str] = []
    for path in list((ROOT / "app").rglob("*.py")) + list((ROOT / "tests").rglob("*.py")):
        if "privacy" in path.parts or path.name == "test_type_gate.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = {getattr(node, "id", None), getattr(node, "attr", None)}
            names |= {a.name for a in getattr(node, "names", []) if hasattr(a, "name")}
            if names & {"_issue", "_TOKEN"}:
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_mypy_rejects_a_plain_string_prompt(tmp_path: Path) -> None:
    from mypy import api

    snippet = tmp_path / "snippet.py"
    snippet.write_text("from app.llm.gate import complete\ncomplete('plain str')\n")
    stdout, _, status = api.run(["--config-file", str(ROOT / "pyproject.toml"), "--strict", str(snippet)])
    assert status != 0 and "arg-type" in stdout
