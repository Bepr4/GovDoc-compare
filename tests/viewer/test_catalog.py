from __future__ import annotations

import json
import sqlite3

import pytest

from govdoc_compare.viewer.catalog import CatalogError, ResultCatalog
from tests.viewer.support import create_completed_run


def test_catalog_lists_only_completed_runs_and_returns_safe_manifest(tmp_path) -> None:
    results = tmp_path / "results"
    run = create_completed_run(results)
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["counts"]["candidate_pairs"] = "/customer/private/path"
    manifest["counts"]["unexpected"] = "sensitive"
    manifest["started_at"] = "/customer/private/path"
    manifest["algorithms"]["simhash"] = "/customer/private/path"
    manifest["git"]["commit"] = "/customer/private/path"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (results / ".staging").mkdir()
    failed = results / "failed"
    failed.mkdir()
    (failed / "manifest.json").write_text(
        json.dumps({"status": "failed"}), encoding="utf-8"
    )

    catalog = ResultCatalog(results)
    page = catalog.list_runs(page_size=20)

    assert page["total"] == 1
    assert page["items"][0]["run_id"] == "sample-run"
    assert page["items"][0]["available"] is True
    assert page["items"][0]["document_count"] == 2
    safe_manifest = catalog.read_safe_manifest("sample-run")
    serialized = json.dumps(safe_manifest)
    assert "secret-document-digest" not in serialized
    assert "physical_memory_bytes" not in serialized
    assert "/customer/private/path" not in serialized
    assert "unexpected" not in serialized
    assert page["items"][0]["started_at"] is None
    assert page["items"][0]["git_commit"] is None
    assert catalog.resolve_run("sample-run") == run.resolve()


def test_catalog_rejects_symlink_and_unknown_schema(tmp_path) -> None:
    results = tmp_path / "results"
    run = create_completed_run(results)
    outside = tmp_path / "outside"
    outside.mkdir()
    (results / "linked").symlink_to(outside, target_is_directory=True)
    connection = sqlite3.connect(run / "result.sqlite3")
    connection.execute("PRAGMA user_version = 5")
    connection.commit()
    connection.close()

    catalog = ResultCatalog(results)
    page = catalog.list_runs(page_size=20)

    assert len(page["items"]) == 1
    assert page["items"][0]["available"] is False
    assert page["items"][0]["error"] == "不支持的结果 schema: 5"
    with pytest.raises(CatalogError):
        catalog.resolve_run("../outside")
    with pytest.raises(CatalogError):
        catalog.resolve_run("linked")


def test_catalog_rejects_symlinked_results_root(tmp_path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(real, target_is_directory=True)

    with pytest.raises(CatalogError, match="symlink"):
        ResultCatalog(linked)


def test_catalog_exposes_structured_run_coordinates(tmp_path) -> None:
    results = tmp_path / "results"
    create_completed_run(
        results,
        run_id="full-v4-20260813T113833Z-001-2-r3",
    )

    record = ResultCatalog(results).list_runs(page_size=20)["items"][0]

    assert record["run_date"] == "2026-08-13"
    assert record["case_sequence"] == "001"
    assert record["version"] == 4
    assert record["series"] == "full"
    assert record["repeat"] == 3


def test_catalog_discovers_two_level_runs_and_links_only_verified_siblings(
    tmp_path,
) -> None:
    results = tmp_path / "results"
    structured = create_completed_run(
        results / "structured-simhash", run_id="study-v1-20260816T010203Z-001-2-r1"
    )
    local = create_completed_run(
        results / "local-reuse", run_id="study-v1-20260816T010203Z-001-2-r1"
    )
    mismatch = create_completed_run(
        results / "local-reuse", run_id="study-v1-20260816T010203Z-001-2-r2"
    )
    _write_v2_manifest(structured, "structured-simhash", "cmp-study-001")
    _write_v2_manifest(local, "local-reuse", "cmp-study-001")
    _write_v2_manifest(
        mismatch,
        "local-reuse",
        "cmp-study-001",
        first_digest="f" * 64,
    )

    catalog = ResultCatalog(results)
    page = catalog.list_runs(page_size=20)

    assert page["total"] == 3
    assert {
        record["algorithm_id"] for record in page["items"] if record["available"]
    } == {"structured-simhash", "local-reuse"}
    siblings = catalog.comparison_runs(
        "structured-simhash:study-v1-20260816T010203Z-001-2-r1"
    )
    assert [record["run_id"] for record in siblings] == [
        "local-reuse:study-v1-20260816T010203Z-001-2-r1",
        "structured-simhash:study-v1-20260816T010203Z-001-2-r1",
    ]


def _write_v2_manifest(
    run_dir,
    algorithm_id: str,
    comparison_id: str,
    *,
    first_digest: str | None = None,
) -> None:
    path = run_dir / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["schema_version"] = 2
    manifest["comparison_id"] = comparison_id
    manifest["algorithm"] = {
        "id": algorithm_id,
        "version": f"{algorithm_id}-v1",
        "result_schema": 4,
    }
    manifest["config"] = {"algorithm": {}, "limits": {}}
    manifest.pop("algorithms", None)
    manifest["documents"][0]["sha256"] = "a" * 64
    manifest["documents"][1]["sha256"] = "b" * 64
    if first_digest is not None:
        manifest["documents"][0]["sha256"] = first_digest
    path.write_text(json.dumps(manifest), encoding="utf-8")
