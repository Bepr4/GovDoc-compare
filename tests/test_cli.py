from __future__ import annotations

import json
from pathlib import Path

import pytest

from govdoc_compare.config import (
    HybridTableProseConfig,
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
)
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
        "--algorithm",
        "structured-simhash",
        "--comparison-id",
        "cmp-synthetic-2",
        "--input",
        f"d0001={tmp_path / 'first.md'}",
        "--input",
        f"d0002={tmp_path / 'second.md'}",
        "--output",
        str(tmp_path / "experiments" / "results" / "structured-simhash" / "output"),
    ]


def test_cli_prints_safe_completion_summary(tmp_path, monkeypatch, capsys) -> None:
    output = tmp_path / "experiments" / "results" / "structured-simhash" / "output"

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
        "comparison_id": "cmp-synthetic-2",
        "algorithm_id": "structured-simhash",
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
            "--algorithm",
            "structured-simhash",
            "--comparison-id",
            "cmp-synthetic-2",
            "--input",
            "missing-separator",
            "--output",
            "experiments/results/output",
        ]
    )

    assert exit_code == 2
    assert "DOCUMENT_ID=PATH" in capsys.readouterr().err


def test_cli_requires_algorithm_and_comparison_id(tmp_path, capsys) -> None:
    with pytest.raises(SystemExit, match="2"):
        main(
            [
                "run",
                "--case-id",
                "synthetic-2",
                "--input",
                f"d0001={tmp_path / 'first.md'}",
                "--output",
                "experiments/results/output",
            ]
        )

    stderr = capsys.readouterr().err
    assert "--algorithm" in stderr
    assert "--comparison-id" in stderr


def test_cli_local_reuse_requires_every_parameter_and_rejects_hamming(
    tmp_path, capsys
) -> None:
    arguments = _arguments(tmp_path)
    algorithm_index = arguments.index("structured-simhash")
    arguments[algorithm_index] = "local-reuse"

    with pytest.raises(SystemExit, match="2"):
        main(arguments)
    assert "requires explicit parameters" in capsys.readouterr().err

    arguments.extend(
        [
            "--hamming-threshold",
            "10",
            "--stream-scope",
            "all",
            "--kgram-chars",
            "4",
            "--window-hashes",
            "3",
            "--min-match-chars",
            "12",
            "--max-seed-gap-chars",
            "24",
            "--max-diagonal-drift-chars",
            "8",
            "--alignment-band-chars",
            "24",
            "--max-edit-ratio",
            "0.25",
            "--max-seed-pair-product-per-key",
            "100",
            "--max-seed-pairs",
            "10000",
            "--max-alignment-candidates",
            "1000",
        ]
    )
    with pytest.raises(SystemExit, match="2"):
        main(arguments)
    assert "hamming" in capsys.readouterr().err


def test_cli_passes_the_complete_local_configuration(tmp_path, monkeypatch) -> None:
    arguments = _arguments(tmp_path)
    arguments[arguments.index("structured-simhash")] = "local-reuse"
    output_index = arguments.index("--output") + 1
    output = tmp_path / "experiments" / "results" / "local-reuse" / "output"
    arguments[output_index] = str(output)
    values = {
        "stream_scope": "prose",
        "kgram_chars": 4,
        "window_hashes": 3,
        "min_match_chars": 12,
        "max_seed_gap_chars": 24,
        "max_diagonal_drift_chars": 8,
        "alignment_band_chars": 24,
        "max_edit_ratio": 0.25,
        "max_seed_pair_product_per_key": 100,
        "max_seed_pairs": 10_000,
        "max_alignment_candidates": 1_000,
    }
    for name, value in values.items():
        arguments.extend([f"--{name.replace('_', '-')}", str(value)])
    captured: dict[str, object] = {}

    def complete(*args, **kwargs):
        captured.update(kwargs)
        return RunSummary("synthetic-2", output, "completed", {"documents": 2})

    monkeypatch.setattr("govdoc_compare.cli.run_compare", complete)

    assert main(arguments) == 0
    assert captured["algorithm"] == LocalReuseConfig(**values)


def test_cli_passes_hybrid_configuration_without_stream_scope(
    tmp_path, monkeypatch, capsys
) -> None:
    arguments = _arguments(tmp_path)
    arguments[arguments.index("structured-simhash")] = "hybrid-table-prose"
    output = tmp_path / "experiments" / "results" / "hybrid-table-prose" / "output"
    arguments[arguments.index("--output") + 1] = str(output)
    local_values = {
        "kgram_chars": 4,
        "window_hashes": 3,
        "min_match_chars": 12,
        "max_seed_gap_chars": 24,
        "max_diagonal_drift_chars": 8,
        "alignment_band_chars": 24,
        "max_edit_ratio": 0.25,
        "max_seed_pair_product_per_key": 100,
        "max_seed_pairs": 10_000,
        "max_alignment_candidates": 1_000,
    }
    arguments.extend(["--hamming-threshold", "9"])
    for name, value in local_values.items():
        arguments.extend([f"--{name.replace('_', '-')}", str(value)])
    captured: dict[str, object] = {}

    def complete(*args, **kwargs):
        captured.update(kwargs)
        return RunSummary("synthetic-2", output, "completed", {"documents": 2})

    monkeypatch.setattr("govdoc_compare.cli.run_compare", complete)

    assert main(arguments) == 0
    assert captured["algorithm"] == HybridTableProseConfig(
        table=StructuredSimHashConfig(hamming_threshold=9),
        prose=LocalReuseConfig(stream_scope="prose", **local_values),
    )

    arguments.extend(["--stream-scope", "prose"])
    with pytest.raises(SystemExit, match="2"):
        main(arguments)
    assert "stream-scope" in capsys.readouterr().err


def test_cli_passes_explicit_unbounded_run_limits(tmp_path, monkeypatch) -> None:
    arguments = _arguments(tmp_path)
    arguments.extend(
        ["--no-timeout", "--no-result-byte-limit", "--max-blocks", "120000"]
    )
    captured: dict[str, object] = {}

    def complete(*args, **kwargs):
        captured.update(kwargs)
        return RunSummary(
            "synthetic-2",
            Path(arguments[arguments.index("--output") + 1]),
            "completed",
            {"documents": 2},
        )

    monkeypatch.setattr("govdoc_compare.cli.run_compare", complete)

    assert main(arguments) == 0
    assert captured["limits"] == RunLimits(
        max_blocks=120_000,
        max_result_bytes=None,
        timeout_seconds=None,
    )


def test_cli_rejects_timeout_value_with_no_timeout(tmp_path) -> None:
    arguments = _arguments(tmp_path)
    arguments.extend(["--timeout-seconds", "10", "--no-timeout"])

    with pytest.raises(SystemExit, match="2"):
        main(arguments)
