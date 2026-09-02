from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from research import benchmark


def test_benchmark_continues_after_failure_and_keeps_only_safe_diagnostics(
    tmp_path, monkeypatch
) -> None:
    uploads = tmp_path / "data" / "001-2" / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "first.md").write_text("first", encoding="utf-8")
    (uploads / "second.md").write_text("second", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        output = Path(command[command.index("--output") + 1])
        output.mkdir(parents=True)
        if len(calls) == 1:
            (output / "failure.json").write_text(
                json.dumps(
                    {
                        "schema_version": 3,
                        "error_type": "BudgetExceededError",
                        "elapsed_seconds": 300.0,
                        "stage_seconds": {"matching": 299.0},
                        "component_seconds": {"alignment": 290.0},
                        "counts": {
                            "alignment_cells": 123,
                            "/customer/private/path": 456,
                        },
                        "sizes": {"input_bytes": 789},
                        "peak_rss_bytes": 1024,
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=4)
        (output / "manifest.json").write_text(
            json.dumps(
                {
                    "status": "completed",
                    "elapsed_seconds": 1.0,
                    "peak_rss_bytes": 2048,
                    "counts": {"documents": 2},
                    "sizes": {"input_bytes": 10},
                    "stage_seconds": {"matching": 0.5},
                    "component_seconds": {"alignment": 0.25},
                    "algorithm": {"implementation_sha256": "a" * 64},
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(benchmark.subprocess, "run", fake_run)
    result = benchmark.main(
        [
            "--data-root",
            str(tmp_path / "data"),
            "--case",
            "001-2",
            "--runs",
            "1",
            "--output-prefix",
            "diagnostic",
            "--preprocessing-profile",
            "none",
            "--algorithm",
            "structured-simhash",
            "--algorithm",
            "local-reuse",
            "--stream-scope",
            "all",
            "--kgram-chars",
            "16",
            "--window-hashes",
            "8",
            "--min-match-chars",
            "48",
            "--max-seed-gap-chars",
            "256",
            "--max-diagonal-drift-chars",
            "64",
            "--alignment-band-chars",
            "96",
            "--max-edit-ratio",
            "0.2",
            "--max-seed-pair-product-per-key",
            "100000",
            "--max-seed-pairs",
            "5000000",
            "--max-alignment-candidates",
            "250000",
        ],
        repository_root=tmp_path,
        timestamp="20260816T120000Z",
    )

    assert result == 1
    assert len(calls) == 2
    summary = json.loads(
        (
            tmp_path
            / "experiments"
            / "results"
            / "diagnostic-20260816T120000Z-benchmark-summary.json"
        ).read_text(encoding="utf-8")
    )
    assert summary["schema_version"] == 3
    assert summary["preparations"] == []
    assert [record["status"] for record in summary["runs"]] == [
        "failed",
        "completed",
    ]
    assert summary["runs"][0]["counts"] == {"alignment_cells": 123}
    assert summary["runs"][1]["component_seconds"] == {"alignment": 0.25}
    assert calls[0][calls[0].index("--timeout-seconds") + 1] == "300.0"
    assert calls[0][calls[0].index("--max-blocks") + 1] == "100000"
    assert "--no-timeout" not in calls[0]
    assert "--no-result-byte-limit" not in calls[0]
    assert calls[1][calls[1].index("--stream-scope") + 1] == "all"


def test_benchmark_forwards_explicit_unbounded_run_limits(
    tmp_path, monkeypatch
) -> None:
    uploads = tmp_path / "data" / "001-2" / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "first.md").write_text("first", encoding="utf-8")
    (uploads / "second.md").write_text("second", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        output = Path(command[command.index("--output") + 1])
        output.mkdir(parents=True)
        (output / "manifest.json").write_text(
            json.dumps(
                {
                    "status": "completed",
                    "elapsed_seconds": 1.0,
                    "peak_rss_bytes": 2048,
                    "counts": {"documents": 2},
                    "sizes": {"input_bytes": 10, "result_bytes": 20},
                    "stage_seconds": {"matching": 0.5},
                    "component_seconds": {"alignment": 0.25},
                    "algorithm": {"implementation_sha256": "a" * 64},
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(benchmark.subprocess, "run", fake_run)

    result = benchmark.main(
        [
            "--data-root",
            str(tmp_path / "data"),
            "--case",
            "001-2",
            "--runs",
            "1",
            "--output-prefix",
            "unbounded",
            "--preprocessing-profile",
            "none",
            "--algorithm",
            "structured-simhash",
            "--no-timeout",
            "--no-result-byte-limit",
            "--max-blocks",
            "120000",
        ],
        repository_root=tmp_path,
        timestamp="20260817T010000Z",
    )

    assert result == 0
    assert len(calls) == 1
    command = calls[0]
    assert "--no-timeout" in command
    assert "--no-result-byte-limit" in command
    assert command[command.index("--max-blocks") + 1] == "120000"
    assert "--timeout-seconds" not in command


def test_benchmark_forwards_hybrid_parameters_without_stream_scope(
    tmp_path, monkeypatch
) -> None:
    uploads = tmp_path / "data" / "001-2" / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "first.md").write_text("first", encoding="utf-8")
    (uploads / "second.md").write_text("second", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        output = Path(command[command.index("--output") + 1])
        output.mkdir(parents=True)
        (output / "manifest.json").write_text(
            json.dumps(
                {
                    "status": "completed",
                    "elapsed_seconds": 1.0,
                    "peak_rss_bytes": 2048,
                    "counts": {"documents": 2},
                    "sizes": {"input_bytes": 10},
                    "stage_seconds": {"matching": 0.5},
                    "component_seconds": {"prose_alignment": 0.25},
                    "algorithm": {"implementation_sha256": "a" * 64},
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(benchmark.subprocess, "run", fake_run)
    result = benchmark.main(
        [
            "--data-root", str(tmp_path / "data"),
            "--case", "001-2",
            "--runs", "1",
            "--output-prefix", "hybrid",
            "--preprocessing-profile", "none",
            "--algorithm", "hybrid-table-prose",
            "--hamming-threshold", "10",
            "--kgram-chars", "16",
            "--window-hashes", "8",
            "--min-match-chars", "48",
            "--max-seed-gap-chars", "256",
            "--max-diagonal-drift-chars", "64",
            "--alignment-band-chars", "96",
            "--max-edit-ratio", "0.2",
            "--max-seed-pair-product-per-key", "100000",
            "--max-seed-pairs", "5000000",
            "--max-alignment-candidates", "250000",
        ],
        repository_root=tmp_path,
        timestamp="20260819T010000Z",
    )

    assert result == 0
    command = calls[0]
    assert command[command.index("--algorithm") + 1] == "hybrid-table-prose"
    assert command[command.index("--hamming-threshold") + 1] == "10"
    assert "--stream-scope" not in command
    assert command[command.index("--max-edit-ratio") + 1] == "0.2"


def test_benchmark_prepares_case_once_and_reuses_bundle_for_all_algorithms(
    tmp_path, monkeypatch
) -> None:
    uploads = tmp_path / "data" / "001-2" / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "first.md").write_text("first", encoding="utf-8")
    (uploads / "second.md").write_text("second", encoding="utf-8")
    calls: list[list[str]] = []
    bundle_id = "b" * 64

    def fake_run(command, **_kwargs):
        calls.append(command)
        if "prepare" in command:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "status": "completed",
                        "bundle_id": bundle_id,
                        "prepare_elapsed_seconds": 2.5,
                    }
                ),
            )
        output = Path(command[command.index("--output") + 1])
        output.mkdir(parents=True)
        (output / "manifest.json").write_text(
            json.dumps(
                {
                    "status": "completed",
                    "elapsed_seconds": 1.0,
                    "peak_rss_bytes": 2048,
                    "counts": {"documents": 2},
                    "sizes": {"input_bytes": 10},
                    "stage_seconds": {"matching": 0.5},
                    "component_seconds": {},
                    "algorithm": {"implementation_sha256": "a" * 64},
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(benchmark.subprocess, "run", fake_run)
    result = benchmark.main(
        [
            "--data-root",
            str(tmp_path / "data"),
            "--case",
            "001-2",
            "--runs",
            "1",
            "--output-prefix",
            "prepared",
            "--preprocessing-profile",
            "govdoc-v1",
            "--algorithm",
            "structured-simhash",
            "--algorithm",
            "local-reuse",
            "--stream-scope",
            "all",
            "--kgram-chars",
            "16",
            "--window-hashes",
            "8",
            "--min-match-chars",
            "48",
            "--max-seed-gap-chars",
            "256",
            "--max-diagonal-drift-chars",
            "64",
            "--alignment-band-chars",
            "96",
            "--max-edit-ratio",
            "0.2",
            "--max-seed-pair-product-per-key",
            "100000",
            "--max-seed-pairs",
            "5000000",
            "--max-alignment-candidates",
            "250000",
        ],
        repository_root=tmp_path,
        timestamp="20260830T120000Z",
    )

    assert result == 0
    assert len(calls) == 3
    assert "prepare" in calls[0]
    for command in calls[1:]:
        assert command[command.index("--prepared-bundle") + 1] == bundle_id
        assert command[command.index("--preprocessing-profile") + 1] == "govdoc-v1"
        assert "--input" not in command
    summary = json.loads(
        (
            tmp_path
            / "experiments"
            / "results"
            / "prepared-20260830T120000Z-benchmark-summary.json"
        ).read_text(encoding="utf-8")
    )
    assert summary["preparations"] == [
        {
            "event": "prepare_finished",
            "case_id": "001-2",
            "status": "completed",
            "bundle_id": bundle_id,
            "prepare_elapsed_seconds": 2.5,
        }
    ]
    assert {record["prepared_bundle_id"] for record in summary["runs"]} == {
        bundle_id
    }
