"""Exact-recall multi-index hashing for 64-bit fingerprints."""

from __future__ import annotations

from array import array
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import combinations

from govdoc_compare.errors import BudgetExceededError
from govdoc_compare.models import CanonicalRecord, EvidenceEdge
from govdoc_compare.simhash import hamming_distance


@dataclass(frozen=True)
class CandidateStats:
    """Counts from candidate retrieval and full-distance verification."""

    candidate_pairs: int
    verified_pairs: int
    verified_edges: int


def generate_xor_masks(radius: int) -> tuple[int, ...]:
    """Generate stable masks for all 16-bit values within a radius."""

    if not 0 <= radius <= 16:
        raise ValueError("radius must be between 0 and 16")
    masks: list[int] = []
    for distance in range(radius + 1):
        for bits in combinations(range(16), distance):
            mask = 0
            for bit in bits:
                mask |= 1 << bit
            masks.append(mask)
    return tuple(masks)


class MihIndex:
    """Four-part 16-bit index with a pigeonhole exact-recall guarantee."""

    def __init__(self, hamming_threshold: int) -> None:
        if not 0 <= hamming_threshold <= 11:
            raise ValueError("hamming_threshold must be between 0 and 11")
        self._masks = generate_xor_masks(hamming_threshold // 4)
        self._parts: list[dict[int, array[int]]] = [{}, {}, {}, {}]

    @staticmethod
    def _partition(fingerprint: int, part: int) -> int:
        return (fingerprint >> (16 * part)) & 0xFFFF

    def query(self, fingerprint: int) -> set[int]:
        candidate_ids: set[int] = set()
        for part, buckets in enumerate(self._parts):
            value = self._partition(fingerprint, part)
            for mask in self._masks:
                bucket = buckets.get(value ^ mask)
                if bucket is not None:
                    candidate_ids.update(bucket)
        return candidate_ids

    def insert(self, string_id: int, fingerprint: int) -> None:
        for part, buckets in enumerate(self._parts):
            value = self._partition(fingerprint, part)
            buckets.setdefault(value, array("Q")).append(string_id)


def find_verified_edges(
    records: Iterable[CanonicalRecord],
    *,
    hamming_threshold: int,
    max_candidate_pairs: int,
    max_verified_edges: int,
    on_edge: Callable[[EvidenceEdge], None],
    check_deadline: Callable[[], None] | None = None,
) -> CandidateStats:
    """Retrieve, deduplicate, verify, and emit all passing cross-file pairs."""

    ordered_records = sorted(records, key=lambda record: record.string_id)
    records_by_id: dict[int, CanonicalRecord] = {}
    index = MihIndex(hamming_threshold)
    candidate_pairs = 0
    verified_pairs = 0
    verified_edges = 0

    for current in ordered_records:
        candidate_ids = index.query(current.fingerprint)
        for candidate_id in sorted(candidate_ids):
            previous = records_by_id[candidate_id]
            if previous.document_id == current.document_id:
                continue
            candidate_pairs += 1
            if candidate_pairs > max_candidate_pairs:
                raise BudgetExceededError("candidate pair budget exceeded")
            distance = hamming_distance(previous.fingerprint, current.fingerprint)
            verified_pairs += 1
            if distance <= hamming_threshold:
                verified_edges += 1
                if verified_edges > max_verified_edges:
                    raise BudgetExceededError("verified edge budget exceeded")
                on_edge(
                    EvidenceEdge(
                        left_string_id=previous.string_id,
                        right_string_id=current.string_id,
                        distance=distance,
                    )
                )
            if check_deadline is not None and candidate_pairs % 10_000 == 0:
                check_deadline()
        index.insert(current.string_id, current.fingerprint)
        records_by_id[current.string_id] = current
        if check_deadline is not None:
            check_deadline()

    return CandidateStats(
        candidate_pairs=candidate_pairs,
        verified_pairs=verified_pairs,
        verified_edges=verified_edges,
    )
