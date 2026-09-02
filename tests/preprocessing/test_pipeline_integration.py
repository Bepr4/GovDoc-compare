from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest

from govdoc_compare.config import (
    HybridTableProseConfig,
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
)
from govdoc_compare.errors import InvalidInputError
from govdoc_compare.models import InputDocument
from govdoc_compare.pipeline import run_compare
import govdoc_compare.preprocessing.bundle as bundle_module
from govdoc_compare.preprocessing.bundle import prepare_documents
from govdoc_compare.preprocessing.profile import build_pipeline
from govdoc_compare.storage import PREPROCESSING_SCHEMA_VERSION, ResultReader
from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.queries import ViewerQueries


def test_one_bundle_feeds_all_algorithms_without_rerunning_mdpolish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_repository(tmp_path, monkeypatch)
    documents = _write_documents(tmp_path)
    bundle = prepare_documents(
        documents,
        case_id="synthetic-2",
        limits=RunLimits(),
        repository_root=tmp_path,
    )
    pipeline = build_pipeline()

    class ReuseOnlyPipeline:
        modifiers = pipeline.modifiers

        def transform(self, _markdown: str):
            raise AssertionError("Compare must consume the bundle without rerunning mdpolish")

    monkeypatch.setattr(bundle_module, "build_pipeline", ReuseOnlyPipeline)
    algorithms = (
        StructuredSimHashConfig(),
        _local_config(),
        HybridTableProseConfig(
            table=StructuredSimHashConfig(),
            prose=_local_config(stream_scope="prose"),
        ),
    )
    run_ids: list[str] = []

    for algorithm in algorithms:
        output = (
            tmp_path
            / "experiments"
            / "results"
            / algorithm.algorithm_id
            / f"v6-{algorithm.algorithm_id}"
        )
        summary = run_compare(
            None,
            output,
            case_id="synthetic-2",
            comparison_id="cmp-v6-synthetic",
            limits=RunLimits(),
            algorithm=algorithm,
            preprocessing_profile="govdoc-v1",
            prepared_bundle=bundle,
        )
        run_ids.append(f"{algorithm.algorithm_id}:{output.name}")

        assert summary.status == "completed"
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["algorithm"]["result_schema"] == PREPROCESSING_SCHEMA_VERSION
        assert manifest["preprocessing"]["bundle_id"] == bundle.bundle_id
        assert all("sha256" not in item for item in manifest["documents"])
        assert all("original_sha256" in item for item in manifest["documents"])
        assert all("prepared_sha256" in item for item in manifest["documents"])
        connection = sqlite3.connect(output / "result.sqlite3")
        try:
            assert connection.execute("PRAGMA user_version").fetchone() == (6,)
            assert connection.execute(
                "SELECT bundle_id FROM preprocessing_run"
            ).fetchone() == (bundle.bundle_id,)
            assert connection.execute(
                "SELECT COUNT(*) FROM preprocessing_documents"
            ).fetchone() == (2,)
            assert connection.execute(
                "SELECT COUNT(*) FROM preprocessing_modifiers"
            ).fetchone() == (9,)
            assert connection.execute(
                "SELECT COUNT(*) FROM preprocessing_map_segments"
            ).fetchone()[0] > 0
        finally:
            connection.close()
        reader = ResultReader(
            output / "result.sqlite3", schema_version=PREPROCESSING_SCHEMA_VERSION
        )
        try:
            assert reader.counts()["documents"] == 2
        finally:
            reader.close()
        if algorithm.algorithm_id == "structured-simhash":
            viewer = ViewerQueries(output / "result.sqlite3")
            try:
                page = viewer.fetch_group_page("exact", page_size=20)
                detail = viewer.fetch_group_detail(
                    "exact", page["items"][0]["group_id"]
                )
                span = detail["occurrences"][0]["source_spans"][0]
                assert span["coordinate_space"] == "prepared"
                assert "start" not in span and "end" not in span
                assert span["prepared_start"] < span["prepared_end"]
                assert span["original_spans"]
            finally:
                viewer.close()

    catalog = ResultCatalog(tmp_path / "experiments" / "results")
    records = [catalog.get_record(run_id) for run_id in run_ids]
    assert all(record.preprocessing_profile == "govdoc-v1" for record in records)
    assert {record.prepared_bundle_id for record in records} == {bundle.bundle_id}
    assert {
        item["run_id"] for item in catalog.comparison_runs(run_ids[0])
    } == set(run_ids)


def test_run_compare_rejects_mixed_raw_and_bundle_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_repository(tmp_path, monkeypatch)
    documents = _write_documents(tmp_path)
    bundle = prepare_documents(
        documents,
        case_id="synthetic-2",
        limits=RunLimits(),
        repository_root=tmp_path,
    )
    output = (
        tmp_path / "experiments" / "results" / "structured-simhash" / "invalid"
    )

    with pytest.raises(InvalidInputError, match="requires one bundle only"):
        run_compare(
            documents,
            output,
            case_id="synthetic-2",
            comparison_id="cmp-invalid",
            limits=RunLimits(),
            algorithm=StructuredSimHashConfig(),
            preprocessing_profile="govdoc-v1",
            prepared_bundle=bundle,
        )
    assert not output.exists()


def _prepare_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname='synthetic'\n", encoding="utf-8"
    )
    source_root = tmp_path / "src" / "govdoc_compare"
    source_root.mkdir(parents=True)
    (source_root / "pipeline.py").write_text(
        "# synthetic implementation\n", encoding="utf-8"
    )
    monkeypatch.setattr("govdoc_compare.pipeline._repository_root", lambda: tmp_path)
    monkeypatch.setattr(
        bundle_module,
        "_implementation_sha256",
        lambda _root: "a" * 64,
    )


def _write_documents(tmp_path: Path) -> list[InputDocument]:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    paths = (inputs / "first.md", inputs / "second.md")
    paths[0].write_text(
        "编号 A\\-1\n\n共同条款内容足够长\n\n第一份独有正文\n",
        encoding="utf-8",
        newline="",
    )
    paths[1].write_text(
        "编号 B\\-2\n\n共同条款内容足够长\n\n第二份独有正文\n",
        encoding="utf-8",
        newline="",
    )
    return [InputDocument(f"d{index:04d}", path) for index, path in enumerate(paths, 1)]


def _local_config(stream_scope: str = "all") -> LocalReuseConfig:
    return LocalReuseConfig(
        stream_scope=stream_scope,  # type: ignore[arg-type]
        kgram_chars=4,
        window_hashes=3,
        min_match_chars=8,
        max_seed_gap_chars=16,
        max_diagonal_drift_chars=8,
        alignment_band_chars=16,
        max_edit_ratio=0.25,
        max_seed_pair_product_per_key=1_000,
        max_seed_pairs=10_000,
        max_alignment_candidates=1_000,
    )
