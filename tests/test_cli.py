from __future__ import annotations

import json

import pytest

from govdoc_compare.cli import main
from govdoc_compare.errors import (
    BudgetExceededError,
    CompareError,
    InvalidInputError,
    UnsupportedStudyScaleError,
)
from govdoc_compare.models import RunSummary


def _arguments(tmp_path) -> list[str]:
    return [
        "run",
        "--case-id",
        "synthetic-2",
        "--input",
        f"d0001={tmp_path / 'first.md'}",
        "--input",
        f"d0002={tmp_path / 'second.md'}",
        "--output",
        str(tmp_path / "experiments" / "results" / "output"),
    ]


def test_cli_prints_safe_completion_summary(tmp_path, monkeypatch, capsys) -> None:
    output = tmp_path / "experiments" / "results" / "output"

    def complete(*args, **kwargs):
        return RunSummary(
            case_id="synthetic-2",
            output_dir=output,
            status="completed",
            counts={"documents": 2},
        )

    monkeypatch.setattr("govdoc_compare.cli.run_compare", complete)

    assert main(_arguments(tmp_path)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "case_id": "synthetic-2",
        "status": "completed",
        "output": str(output),
        "counts": {"documents": 2},
    }


@pytest.mark.parametrize(
    ("error", "exit_code"),
    [
        (InvalidInputError("invalid input"), 2),
        (UnsupportedStudyScaleError("unsupported scale"), 3),
        (BudgetExceededError("budget exceeded"), 4),
        (CompareError("internal failure"), 5),
    ],
)
def test_cli_maps_named_failures_to_stable_exit_codes(
    tmp_path,
    monkeypatch,
    capsys,
    error: CompareError,
    exit_code: int,
) -> None:
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr("govdoc_compare.cli.run_compare", fail)

    assert main(_arguments(tmp_path)) == exit_code
    stderr = capsys.readouterr().err
    assert type(error).__name__ in stderr
    assert str(error) in stderr


def test_cli_rejects_malformed_document_mapping(capsys) -> None:
    exit_code = main(
        [
            "run",
            "--case-id",
            "synthetic-2",
            "--input",
            "missing-separator",
            "--output",
            "experiments/results/output",
        ]
    )

    assert exit_code == 2
    assert "DOCUMENT_ID=PATH" in capsys.readouterr().err
