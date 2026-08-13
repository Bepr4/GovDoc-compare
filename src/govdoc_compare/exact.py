"""Canonical-text exact grouping."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ExactGroupSpec:
    """One cross-document exact group in deterministic order."""

    canonical_string_id: int
    occurrence_ids: tuple[int, ...]


def build_exact_groups(
    canonical_occurrences: Mapping[int, Sequence[tuple[int, str]]],
) -> list[ExactGroupSpec]:
    """Group canonical strings present in at least two documents."""

    groups: list[ExactGroupSpec] = []
    for canonical_string_id, occurrences in canonical_occurrences.items():
        if len({document_id for _, document_id in occurrences}) < 2:
            continue
        groups.append(
            ExactGroupSpec(
                canonical_string_id=canonical_string_id,
                occurrence_ids=tuple(
                    sorted(occurrence_id for occurrence_id, _ in occurrences)
                ),
            )
        )
    groups.sort(key=lambda group: (group.occurrence_ids[0], group.canonical_string_id))
    return groups
