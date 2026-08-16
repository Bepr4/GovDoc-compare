"""Deterministic maximal-matching star partition."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from govdoc_compare.edge_spool import EdgeSpool
from govdoc_compare.errors import ResultInvariantError
from govdoc_compare.models import EvidenceEdge, SimilarGroupSpec


Priority = tuple[int | str, ...]


def build_star_groups(
    spool: EdgeSpool,
    priorities: Mapping[int, Priority],
) -> list[SimilarGroupSpec]:
    """Partition every edge-bearing vertex into one representative-centered group."""

    vertices = spool.vertices()
    if not vertices:
        return []
    if not vertices.issubset(priorities):
        raise ResultInvariantError("grouping priority is missing for an edge vertex")

    ordered_vertices = sorted(vertices, key=priorities.__getitem__)
    matched: set[int] = set()
    matching: list[tuple[int, int]] = []
    for vertex in ordered_vertices:
        if vertex in matched:
            continue
        available = [
            neighbor for neighbor in spool.neighbors(vertex) if neighbor not in matched
        ]
        if not available:
            continue
        neighbor = min(available, key=priorities.__getitem__)
        matching.append((vertex, neighbor))
        matched.add(vertex)
        matched.add(neighbor)

    endpoints = set(matched)
    assigned: dict[int, list[int]] = {endpoint: [] for endpoint in endpoints}
    for vertex in ordered_vertices:
        if vertex in matched:
            continue
        adjacent_endpoints = [
            neighbor for neighbor in spool.neighbors(vertex) if neighbor in endpoints
        ]
        if not adjacent_endpoints:
            raise ResultInvariantError("maximal matching left an unassignable vertex")
        endpoint = min(adjacent_endpoints, key=priorities.__getitem__)
        assigned[endpoint].append(vertex)

    group_pairs: list[tuple[int, set[int]]] = []
    for left, right in matching:
        left_leaves = assigned[left]
        right_leaves = assigned[right]
        if left_leaves and right_leaves:
            group_pairs.append((left, {left, *left_leaves}))
            group_pairs.append((right, {right, *right_leaves}))
        elif left_leaves:
            group_pairs.append((left, {left, right, *left_leaves}))
        elif right_leaves:
            group_pairs.append((right, {left, right, *right_leaves}))
        else:
            representative = min((left, right), key=priorities.__getitem__)
            group_pairs.append((representative, {left, right}))

    group_pairs.sort(key=lambda item: priorities[item[0]])
    groups = [
        SimilarGroupSpec(
            representative_string_id=representative,
            member_string_ids=(
                representative,
                *sorted(members - {representative}, key=priorities.__getitem__),
            ),
        )
        for representative, members in group_pairs
    ]
    _validate_partition(spool, groups, vertices)
    return groups


def representative_edges(
    spool: EdgeSpool, group: SimilarGroupSpec
) -> list[EvidenceEdge]:
    """Return the required direct evidence for every non-representative member."""

    return [
        spool.get_edge(group.representative_string_id, member)
        for member in group.member_string_ids
        if member != group.representative_string_id
    ]


def _validate_partition(
    spool: EdgeSpool,
    groups: Sequence[SimilarGroupSpec],
    vertices: set[int],
) -> None:
    seen: set[int] = set()
    for group in groups:
        if len(group.member_string_ids) < 2:
            raise ResultInvariantError("similar group has fewer than two members")
        for member in group.member_string_ids:
            if member in seen:
                raise ResultInvariantError(
                    "canonical string appears in multiple similar groups"
                )
            seen.add(member)
        representative_edges(spool, group)
    if seen != vertices:
        raise ResultInvariantError(
            "star partition does not cover the edge graph exactly"
        )
