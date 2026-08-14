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
    connection.execute("PRAGMA user_version = 3")
    connection.commit()
    connection.close()

    catalog = ResultCatalog(results)
    page = catalog.list_runs(page_size=20)

    assert len(page["items"]) == 1
    assert page["items"][0]["available"] is False
    assert page["items"][0]["error"] == "不支持的结果 schema: 3"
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
