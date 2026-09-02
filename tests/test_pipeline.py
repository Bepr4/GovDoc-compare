from __future__ import annotations

import json
from pathlib import Path

import pytest

from govdoc_compare.config import RunLimits, StructuredSimHashConfig
from govdoc_compare.errors import (
    BudgetExceededError,
    CompareError,
    InvalidInputError,
    UnsupportedStudyScaleError,
)
from govdoc_compare.models import InputDocument
from govdoc_compare.pipeline import _result_byte_budget, run_compare as _run_compare
from govdoc_compare.storage import ResultReader
from govdoc_compare.viewer.queries import ViewerQueries


def _prepare_workspace(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr("govdoc_compare.pipeline._repository_root", lambda: tmp_path)
    (tmp_path / "experiments" / "results").mkdir(parents=True)
    (tmp_path / "experiments" / "tmp").mkdir(parents=True)
    (tmp_path / "src" / "govdoc_compare").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname='test'\n", encoding="utf-8"
    )
    (tmp_path / "src" / "govdoc_compare" / "pipeline.py").write_text(
        "# synthetic implementation\n",
        encoding="utf-8",
    )
    return tmp_path


def _write_inputs(tmp_path: Path, first: str, second: str) -> list[InputDocument]:
    input_root = tmp_path / "inputs"
    input_root.mkdir(exist_ok=True)
    first_path = input_root / "first.md"
    second_path = input_root / "second.md"
    first_path.write_text(first, encoding="utf-8")
    second_path.write_text(second, encoding="utf-8")
    return [InputDocument("d0001", first_path), InputDocument("d0002", second_path)]


def _output(workspace: Path, name: str) -> Path:
    return workspace / "experiments" / "results" / "structured-simhash" / name


def run_compare(
    documents: list[InputDocument],
    output: Path,
    limits: RunLimits,
    *,
    case_id: str,
):
    return _run_compare(
        documents,
        output,
        case_id=case_id,
        comparison_id=f"cmp-{case_id}",
        limits=limits,
        algorithm=StructuredSimHashConfig(),
        preprocessing_profile="none",
    )


def test_pipeline_publishes_complete_result_and_safe_manifests(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(
        workspace,
        "短\n\n共同条款内容足够长\n\nabcdefghij common suffix\n\nunique first",
        "短\n\n共同条款内容足够长\n\nabcdefghij common suffiy\n\nunique second",
    )
    output = _output(workspace, "success")

    summary = run_compare(documents, output, RunLimits(), case_id="synthetic-2")

    assert summary.status == "completed"
    assert (output / "result.sqlite3").is_file()
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert manifest["schema_version"] == 2
    assert manifest["comparison_id"] == "cmp-synthetic-2"
    assert manifest["algorithm"]["id"] == "structured-simhash"
    assert manifest["algorithm"]["version"] == "structured-simhash-v1"
    assert manifest["algorithm"]["components"]["grouping"] == (
        "maximal-matching-star-v1"
    )
    assert manifest["algorithm"]["result_schema"] == 4
    assert set(manifest["stage_seconds"]) == {
        "created",
        "ingesting",
        "matching",
        "grouping",
        "validating",
        "completed",
    }
    assert len(manifest["algorithm"]["implementation_sha256"]) == 64
    assert all("path" not in document for document in manifest["documents"])
    assert all(
        "first.md" not in file.read_text(encoding="utf-8", errors="ignore")
        for file in output.glob("*.json")
    )

    reader = ResultReader(output / "result.sqlite3")
    counts = reader.counts()
    assert counts["exact_groups"] == 1
    assert counts["source_blocks"] == 8
    assert reader.fetch_group_page("exact")["items"][0]["text_preview"] == (
        "共同条款内容足够长"
    )
    assert reader.fetch_group_detail("exact", "exact-000001")["text"] == (
        "共同条款内容足够长"
    )
    reader.close()
    assert not any((workspace / "experiments" / "tmp").iterdir())


def test_pipeline_failure_removes_sensitive_result_and_publishes_failure(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "secret-alpha", "secret-beta")
    output = _output(workspace, "failure")
    config = RunLimits(timeout_seconds=0.000001)

    with pytest.raises(BudgetExceededError):
        run_compare(documents, output, config, case_id="timeout")

    assert sorted(path.name for path in output.iterdir()) == ["failure.json"]
    failure_text = (output / "failure.json").read_text(encoding="utf-8")
    assert "secret-alpha" not in failure_text
    assert "first.md" not in failure_text


def test_pipeline_rejects_existing_output_and_short_similar_boundary(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "12345678", "12345679")
    output = _output(workspace, "boundary")

    summary = run_compare(documents, output, RunLimits(), case_id="boundary")

    assert summary.counts["fingerprints"] == 2
    with pytest.raises(InvalidInputError):
        run_compare(documents, output, RunLimits(), case_id="boundary")


def test_pipeline_rejects_output_outside_results(tmp_path, monkeypatch) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "alpha", "beta")
    outside_parent = workspace / "outside-parent"

    with pytest.raises(InvalidInputError):
        run_compare(
            documents,
            outside_parent / "result",
            RunLimits(),
            case_id="outside",
        )

    assert not outside_parent.exists()


def test_pipeline_rejects_symlinked_experiments_root(tmp_path, monkeypatch) -> None:
    workspace = tmp_path / "repository"
    workspace.mkdir()
    (workspace / "src" / "govdoc_compare").mkdir(parents=True)
    (workspace / "pyproject.toml").write_text(
        "[project]\nname='test'\n", encoding="utf-8"
    )
    (workspace / "src" / "govdoc_compare" / "pipeline.py").write_text(
        "# synthetic implementation\n",
        encoding="utf-8",
    )
    external = tmp_path / "external"
    (external / "results").mkdir(parents=True)
    (external / "tmp").mkdir()
    (workspace / "experiments").symlink_to(external, target_is_directory=True)
    monkeypatch.setattr("govdoc_compare.pipeline._repository_root", lambda: workspace)
    documents = _write_inputs(workspace, "alpha", "beta")

    with pytest.raises(InvalidInputError):
        run_compare(
            documents,
            workspace / "experiments" / "results" / "structured-simhash" / "symlinked",
            RunLimits(),
            case_id="symlinked",
        )

    assert not (external / "results" / "symlinked").exists()


def test_pipeline_cleans_staging_when_temporary_root_creation_fails(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "alpha", "beta")
    output = _output(workspace, "initialization-failure")
    original_mkdtemp = __import__("tempfile").mkdtemp
    call_count = 0

    def fail_second_mkdtemp(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise OSError("synthetic temporary directory failure")
        return original_mkdtemp(*args, **kwargs)

    monkeypatch.setattr("govdoc_compare.pipeline.tempfile.mkdtemp", fail_second_mkdtemp)

    with pytest.raises(CompareError):
        run_compare(
            documents, output, RunLimits(), case_id="initialization-failure"
        )

    assert output.is_dir()
    assert sorted(path.name for path in output.iterdir()) == ["failure.json"]
    assert not any(
        path.name.startswith(".initialization-failure.staging-")
        for path in (workspace / "experiments" / "results" / "structured-simhash").iterdir()
    )


def test_atomic_publication_never_replaces_existing_empty_directory(tmp_path) -> None:
    from govdoc_compare.pipeline import _atomic_publish_directory

    source = tmp_path / "source"
    target = tmp_path / "target"
    source.mkdir()
    target.mkdir()
    (source / "result.sqlite3").write_bytes(b"new")

    with pytest.raises(InvalidInputError):
        _atomic_publish_directory(source, target)

    assert target.is_dir()
    assert not any(target.iterdir())
    assert (source / "result.sqlite3").read_bytes() == b"new"


def test_pipeline_accepts_two_documents_with_identical_content(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "same block", "same block")
    output = _output(workspace, "duplicate-content")

    summary = run_compare(
        documents, output, RunLimits(), case_id="duplicate-content"
    )

    assert summary.counts["exact_groups"] == 1
    reader = ResultReader(output / "result.sqlite3")
    try:
        assert reader.counts()["occurrences"] == 2
    finally:
        reader.close()


def test_pipeline_accepts_empty_documents_and_no_matches(tmp_path, monkeypatch) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "", "")
    output = _output(workspace, "empty")

    summary = run_compare(documents, output, RunLimits(), case_id="empty")

    assert summary.counts["blocks"] == 0
    assert summary.counts["exact_groups"] == 0
    assert summary.counts["similar_groups"] == 0
    reader = ResultReader(output / "result.sqlite3")
    try:
        assert reader.counts()["occurrences"] == 0
    finally:
        reader.close()


def test_pipeline_matches_table_rows_but_retains_original_table_context(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    first_table = (
        '<table border="1"><tr><td>项目名称</td><td>结算金额(元)</td><td></td></tr>'
        "<tr><td>1</td><td>暂列金额</td><td>57020.25</td></tr>"
        "<tr><td></td><td></td><td></td></tr></table>"
    )
    second_table = first_table.replace('border="1"', 'border="0"')
    documents = _write_inputs(
        workspace,
        f"注：    特此声明\n\n第49页 共58页\n\n{first_table}\n\n非表格普通正文甲内容",
        f"注：    特此声明\n\n第49页 共58页\n\n{second_table}\n\n非表格普通正文乙内容",
    )
    output = _output(workspace, "structured-table")

    summary = run_compare(
        documents, output, RunLimits(), case_id="structured-table"
    )

    assert summary.counts["exact_groups"] == 2
    assert summary.counts["short_prose_blocks"] == 2
    assert summary.counts["layout_noise_blocks"] == 2
    assert summary.counts["html_table_blocks"] == 2
    assert summary.counts["skipped_empty_table_rows"] == 2
    reader = ResultReader(output / "result.sqlite3")
    try:
        page = reader.fetch_group_page("exact", page_size=20)
        texts = {
            reader.fetch_group_detail("exact", item["group_id"])["text"]
            for item in page["items"]
        }
        assert texts == {"项目名称 结算金额(元)", "1 暂列金额 57020.25"}
        for item in page["items"]:
            detail = reader.fetch_group_detail("exact", item["group_id"])
            assert all(
                occurrence["unit_kind"] == "table_row"
                and occurrence["block_kind"] == "html_table"
                for occurrence in detail["occurrences"]
            )
    finally:
        reader.close()

    viewer = ViewerQueries(output / "result.sqlite3")
    try:
        context = viewer.fetch_context("d0001", 2)
        target = next(block for block in context["blocks"] if block["is_target"])
        assert target["block_kind"] == "html_table"
        assert target["text"] == first_table
    finally:
        viewer.close()


def test_pipeline_matches_recovered_table_rows_and_marks_the_source(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    recovered_table = (
        "<table><tr><td>修复后的第一列内容<td>修复后的第二列内容</table>"
    )
    documents = _write_inputs(workspace, recovered_table, recovered_table)
    output = _output(workspace, "recovered-table")

    summary = run_compare(
        documents, output, RunLimits(), case_id="recovered-table"
    )

    assert summary.counts["exact_groups"] == 1
    assert summary.counts["html_table_recovered_blocks"] == 2
    assert summary.counts["implicitly_closed_table_rows"] == 2
    assert summary.counts["table_parse_failed_blocks"] == 0
    reader = ResultReader(output / "result.sqlite3")
    try:
        detail = reader.fetch_group_detail("exact", "exact-000001")
        assert detail["text"] == "修复后的第一列内容 修复后的第二列内容"
        assert all(
            occurrence["block_kind"] == "html_table_recovered"
            for occurrence in detail["occurrences"]
        )
    finally:
        reader.close()


def test_pipeline_keeps_same_document_duplicates_out_of_exact(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(
        workspace,
        "repeated block\n\nrepeated block",
        "completely unrelated material",
    )
    output = _output(workspace, "same-document-duplicates")

    summary = run_compare(
        documents, output, RunLimits(), case_id="same-document-duplicates"
    )

    assert summary.counts["blocks"] == 3
    assert summary.counts["exact_groups"] == 0


def test_pipeline_rejects_overlong_source_block_and_cleans_result(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "12345", "abcde")
    output = _output(workspace, "overlong")
    config = RunLimits(max_source_block_codepoints=4)

    with pytest.raises(UnsupportedStudyScaleError):
        run_compare(documents, output, config, case_id="overlong")

    assert sorted(path.name for path in output.iterdir()) == ["failure.json"]


def test_pipeline_enforces_result_byte_budget_and_cleans_result(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "alpha", "beta")
    output = _output(workspace, "result-budget")
    config = RunLimits(max_result_bytes=1)

    with pytest.raises(BudgetExceededError, match="result byte budget exceeded"):
        run_compare(documents, output, config, case_id="result-budget")

    assert sorted(path.name for path in output.iterdir()) == ["failure.json"]


def test_pipeline_can_explicitly_disable_time_and_result_byte_budgets(
    tmp_path, monkeypatch
) -> None:
    workspace = _prepare_workspace(tmp_path, monkeypatch)
    documents = _write_inputs(workspace, "alpha", "beta")
    output = _output(workspace, "unbounded-result")
    limits = RunLimits(timeout_seconds=None, max_result_bytes=None)

    summary = run_compare(documents, output, limits, case_id="unbounded-result")

    assert summary.status == "completed"
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["config"]["limits"]["timeout_seconds"] is None
    assert manifest["config"]["limits"]["max_result_bytes"] is None
    assert "result_bytes" in manifest["sizes"]
    assert "result_budget_bytes" not in manifest["sizes"]


def test_result_byte_budget_uses_minimum_seven_times_and_absolute_limit() -> None:
    assert _result_byte_budget(1, None) is None
    assert _result_byte_budget(1, 100 * 1024**2) == 5 * 1024**2
    assert _result_byte_budget(2 * 1024**2, 100 * 1024**2) == 14 * 1024**2
    assert _result_byte_budget(20 * 1024**2, 100 * 1024**2) == 100 * 1024**2
