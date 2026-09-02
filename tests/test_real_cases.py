from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import uuid

import pytest

from govdoc_compare import RunLimits, StructuredSimHashConfig, run_compare
from govdoc_compare.candidate import find_verified_edges
from govdoc_compare.models import CanonicalRecord, EvidenceEdge
from govdoc_compare.pipeline import _repository_root
from govdoc_compare.simhash import compute_simhash_reference, hamming_distance
from govdoc_compare.storage import ResultReader
from govdoc_compare.text import parse_legacy_blocks
from research.benchmark import CASES, EXPECTED_DOCUMENTS, discover_documents


DATA_ROOT = os.environ.get("GOVDOC_COMPARE_DATA_ROOT")


@pytest.mark.skipif(
    DATA_ROOT is None, reason="GOVDOC_COMPARE_DATA_ROOT is not configured"
)
@pytest.mark.parametrize("case_id", CASES)
def test_real_case_invariants_and_budgets(case_id: str) -> None:
    data_root = Path(DATA_ROOT or "")
    documents = discover_documents(data_root, case_id)
    assert len(documents) == EXPECTED_DOCUMENTS[case_id]
    output = (
        _repository_root()
        / "experiments"
        / "results"
        / "structured-simhash"
        / f"pytest-{case_id}-{uuid.uuid4().hex}"
    )

    try:
        summary = run_compare(
            documents,
            output,
            case_id=case_id,
            comparison_id=f"pytest-{case_id}-{uuid.uuid4().hex[:12]}",
            limits=RunLimits(),
            algorithm=StructuredSimHashConfig(),
            preprocessing_profile="none",
        )
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        assert summary.status == "completed"
        assert manifest["elapsed_seconds"] <= 300
        assert manifest["peak_rss_bytes"] <= 4 * 1024**3
        assert (
            manifest["sizes"]["result_bytes"]
            <= manifest["sizes"]["result_budget_bytes"]
        )
        reader = ResultReader(output / "result.sqlite3")
        try:
            assert reader.counts()["documents"] == EXPECTED_DOCUMENTS[case_id]
        finally:
            reader.close()
    finally:
        if output.exists():
            shutil.rmtree(output)


@pytest.mark.skipif(
    DATA_ROOT is None, reason="GOVDOC_COMPARE_DATA_ROOT is not configured"
)
def test_real_004_frozen_subset_matches_brute_force_oracle() -> None:
    documents = discover_documents(Path(DATA_ROOT or ""), "004-2")
    texts_by_document: dict[str, list[str]] = {}
    documents_by_text: dict[str, set[str]] = {}
    for document in documents:
        source = document.path.read_text(encoding="utf-8")
        texts = [block.canonical_text for block in parse_legacy_blocks(source).blocks]
        texts_by_document[document.document_id] = texts
        for text in texts:
            documents_by_text.setdefault(text, set()).add(document.document_id)

    records: list[CanonicalRecord] = []
    for document_id in sorted(texts_by_document):
        eligible = sorted(
            {
                text
                for text in texts_by_document[document_id]
                if len(text) >= 8 and len(documents_by_text[text]) == 1
            }
        )[:200]
        for text in eligible:
            records.append(
                CanonicalRecord(
                    string_id=len(records) + 1,
                    text=text,
                    document_id=document_id,
                    fingerprint=compute_simhash_reference(text),
                )
            )

    expected = {
        (left.string_id, right.string_id, distance)
        for right_index, right in enumerate(records)
        for left in records[:right_index]
        if left.document_id != right.document_id
        if (distance := hamming_distance(left.fingerprint, right.fingerprint)) <= 10
    }
    actual: list[EvidenceEdge] = []
    find_verified_edges(
        records,
        hamming_threshold=10,
        max_candidate_pairs=1_000_000,
        max_verified_edges=1_000_000,
        on_edge=actual.append,
    )

    assert {
        (edge.left_string_id, edge.right_string_id, edge.distance) for edge in actual
    } == expected
