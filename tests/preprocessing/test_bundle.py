from __future__ import annotations

import json
from pathlib import Path

import pytest

from govdoc_compare.config import RunLimits
from govdoc_compare.errors import InvalidInputError, PreprocessingError
from govdoc_compare.models import InputDocument
import govdoc_compare.preprocessing.bundle as bundle_module
from govdoc_compare.preprocessing.bundle import load_prepared_bundle, prepare_documents
from govdoc_compare.preprocessing.profile import build_pipeline


def test_prepare_publishes_private_bundle_and_exact_source_map(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    documents = _workspace_documents(tmp_path, "编号 A\\-1\n", "普通正文\n")
    _freeze_implementation_digest(monkeypatch)

    bundle = prepare_documents(
        documents,
        case_id="synthetic-2",
        limits=RunLimits(),
        repository_root=tmp_path,
    )

    assert bundle.reused is False
    assert bundle.path == (
        tmp_path
        / "experiments"
        / "prepared"
        / "govdoc-v1"
        / "synthetic-2"
        / bundle.bundle_id
    )
    assert {item.name for item in bundle.path.iterdir()} == {
        "documents",
        "manifest.json",
        "provenance.sqlite3",
    }
    assert bundle.documents[0].path.read_text(encoding="utf-8") == "编号 A-1\n"
    assert bundle.documents[0].edit_count == 1
    assert bundle.documents[0].source_map.prepared_codepoints == len("编号 A-1\n")
    assert bundle.documents[0].path.stat().st_mode & 0o077 == 0
    manifest = json.loads((bundle.path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["profile"]["profile_id"] == "govdoc-v1"
    assert manifest["counts"] == {"documents": 2, "proposals": 1, "edits": 1}


def test_existing_valid_bundle_is_reused_without_transforming_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    documents = _workspace_documents(tmp_path, "编号 A\\-1\n", "普通正文\n")
    _freeze_implementation_digest(monkeypatch)
    pipeline = build_pipeline()
    transform_calls = 0

    class CountingPipeline:
        modifiers = pipeline.modifiers

        def transform(self, markdown: str):
            nonlocal transform_calls
            transform_calls += 1
            return pipeline.transform(markdown)

    monkeypatch.setattr(bundle_module, "build_pipeline", CountingPipeline)
    first = prepare_documents(
        documents,
        case_id="synthetic-2",
        limits=RunLimits(),
        repository_root=tmp_path,
    )
    assert transform_calls == 2

    class ReuseOnlyPipeline:
        modifiers = pipeline.modifiers

        def transform(self, _markdown: str):
            raise AssertionError("a valid bundle must not rerun mdpolish")

    monkeypatch.setattr(bundle_module, "build_pipeline", ReuseOnlyPipeline)
    second = prepare_documents(
        documents,
        case_id="synthetic-2",
        limits=RunLimits(),
        repository_root=tmp_path,
    )

    assert second.reused is True
    assert second.bundle_id == first.bundle_id
    assert transform_calls == 2


def test_corrupted_existing_bundle_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    documents = _workspace_documents(tmp_path, "编号 A\\-1\n", "普通正文\n")
    _freeze_implementation_digest(monkeypatch)
    bundle = prepare_documents(
        documents,
        case_id="synthetic-2",
        limits=RunLimits(),
        repository_root=tmp_path,
    )
    bundle.documents[0].path.write_text("tampered\n", encoding="utf-8")

    with pytest.raises(InvalidInputError, match="content does not match"):
        load_prepared_bundle(
            case_id="synthetic-2",
            bundle_id=bundle.bundle_id,
            repository_root=tmp_path,
        )


def test_transform_failure_publishes_no_partial_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    documents = _workspace_documents(tmp_path, "甲\n", "乙\n")
    _freeze_implementation_digest(monkeypatch)
    pipeline = build_pipeline()

    class FailingPipeline:
        modifiers = pipeline.modifiers

        def transform(self, _markdown: str):
            raise RuntimeError("synthetic secret failure")

    monkeypatch.setattr(bundle_module, "build_pipeline", FailingPipeline)

    with pytest.raises(PreprocessingError, match="d0001"):
        prepare_documents(
            documents,
            case_id="synthetic-2",
            limits=RunLimits(),
            repository_root=tmp_path,
        )

    case_root = (
        tmp_path / "experiments" / "prepared" / "govdoc-v1" / "synthetic-2"
    )
    assert case_root.is_dir()
    assert not tuple(case_root.iterdir())


def test_invalid_utf8_is_rejected_before_staging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    documents = _workspace_documents(tmp_path, "甲\n", "乙\n")
    documents[0].path.write_bytes(b"\xff")
    _freeze_implementation_digest(monkeypatch)

    with pytest.raises(InvalidInputError, match="d0001.*UTF-8"):
        prepare_documents(
            documents,
            case_id="synthetic-2",
            limits=RunLimits(),
            repository_root=tmp_path,
        )

    case_root = (
        tmp_path / "experiments" / "prepared" / "govdoc-v1" / "synthetic-2"
    )
    assert case_root.is_dir()
    assert not tuple(case_root.iterdir())


def test_loader_rejects_paths_disguised_as_bundle_ids(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match="bundle_id"):
        load_prepared_bundle(
            case_id="synthetic-2",
            bundle_id="../../arbitrary",
            repository_root=tmp_path,
        )


def _workspace_documents(tmp_path: Path, first: str, second: str) -> list[InputDocument]:
    (tmp_path / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    input_root = tmp_path / "inputs"
    input_root.mkdir()
    paths = (input_root / "first.md", input_root / "second.md")
    paths[0].write_text(first, encoding="utf-8", newline="")
    paths[1].write_text(second, encoding="utf-8", newline="")
    return [InputDocument(f"d{index:04d}", path) for index, path in enumerate(paths, 1)]


def _freeze_implementation_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bundle_module, "_implementation_sha256", lambda _root: "a" * 64)
