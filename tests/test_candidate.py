from __future__ import annotations

import random

import pytest

from govdoc_compare.candidate import MihIndex, find_verified_edges, generate_xor_masks
from govdoc_compare.models import CanonicalRecord, EvidenceEdge
from govdoc_compare.simhash import hamming_distance


def _edge_key(edge: EvidenceEdge) -> tuple[int, int, int]:
    return (edge.left_string_id, edge.right_string_id, edge.distance)


@pytest.mark.parametrize("threshold", range(12))
def test_mih_matches_brute_force_for_all_approved_thresholds(threshold: int) -> None:
    generator = random.Random(20260813 + threshold)
    records = [
        CanonicalRecord(
            string_id=index + 1,
            text=f"text-{index}",
            document_id=f"d{index % 4 + 1:04d}",
            fingerprint=generator.getrandbits(64),
        )
        for index in range(100)
    ]
    expected: set[tuple[int, int, int]] = set()
    for right_index, right in enumerate(records):
        for left in records[:right_index]:
            if left.document_id == right.document_id:
                continue
            distance = hamming_distance(left.fingerprint, right.fingerprint)
            if distance <= threshold:
                expected.add((left.string_id, right.string_id, distance))

    actual: list[EvidenceEdge] = []
    stats = find_verified_edges(
        records,
        hamming_threshold=threshold,
        max_candidate_pairs=1_000_000,
        max_verified_edges=1_000_000,
        on_edge=actual.append,
    )

    assert {_edge_key(edge) for edge in actual} == expected
    assert stats.verified_edges == len(expected)
    assert stats.candidate_pairs == stats.verified_pairs


def test_mih_boundary_distribution_and_mask_counts() -> None:
    distance_10 = sum(1 << bit for bit in [0, 1, 2, 16, 17, 18, 32, 33, 48, 49])
    distance_11 = distance_10 | (1 << 50)
    distance_12 = distance_11 | (1 << 34)
    records = [
        CanonicalRecord(1, "a", "d0001", 0),
        CanonicalRecord(2, "b", "d0002", distance_10),
        CanonicalRecord(3, "c", "d0003", distance_11),
        CanonicalRecord(4, "d", "d0004", distance_12),
    ]
    edges: list[EvidenceEdge] = []

    find_verified_edges(
        records,
        hamming_threshold=10,
        max_candidate_pairs=100,
        max_verified_edges=100,
        on_edge=edges.append,
    )

    assert (1, 2, 10) in {_edge_key(edge) for edge in edges}
    assert (1, 3, 11) not in {_edge_key(edge) for edge in edges}
    assert len(generate_xor_masks(0)) == 1
    assert len(generate_xor_masks(1)) == 17
    assert len(generate_xor_masks(2)) == 137


def test_mih_matches_brute_force_for_dense_near_neighbors() -> None:
    generator = random.Random(42)
    records: list[CanonicalRecord] = []
    for cluster in range(20):
        base = generator.getrandbits(64)
        for variant in range(5):
            flipped_bits = generator.sample(range(64), variant * 2)
            fingerprint = base
            for bit in flipped_bits:
                fingerprint ^= 1 << bit
            string_id = len(records) + 1
            records.append(
                CanonicalRecord(
                    string_id,
                    f"text-{string_id}",
                    f"d{variant + 1:04d}",
                    fingerprint,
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
        max_candidate_pairs=100_000,
        max_verified_edges=100_000,
        on_edge=actual.append,
    )

    assert expected
    assert {_edge_key(edge) for edge in actual} == expected


def test_mih_query_returns_each_string_id_once_across_partitions() -> None:
    index = MihIndex(hamming_threshold=10)
    index.insert(1, 0)

    assert index.query(0) == {1}


def test_candidate_search_excludes_same_document_pairs() -> None:
    records = [
        CanonicalRecord(1, "first", "d0001", 0),
        CanonicalRecord(2, "second", "d0001", 0),
    ]
    edges: list[EvidenceEdge] = []

    stats = find_verified_edges(
        records,
        hamming_threshold=10,
        max_candidate_pairs=10,
        max_verified_edges=10,
        on_edge=edges.append,
    )

    assert stats.candidate_pairs == 0
    assert stats.verified_pairs == 0
    assert stats.verified_edges == 0
    assert edges == []
