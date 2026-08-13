from __future__ import annotations

import random

from govdoc_compare.edge_spool import EdgeSpool
from govdoc_compare.grouping import build_star_groups, representative_edges
from govdoc_compare.models import EvidenceEdge


def _build(tmp_path, edges: list[EvidenceEdge]):
    spool = EdgeSpool(
        tmp_path / f"edges-{random.random()}.sqlite3",
        max_bytes=10 * 1024**2,
        batch_size=2,
    )
    for edge in edges:
        spool.add(edge)
    spool.flush()
    priorities = {
        1: (-5, "b", 1),
        2: (-10, "a", 2),
        3: (-4, "c", 3),
        4: (-3, "d", 4),
    }
    groups = build_star_groups(spool, priorities)
    evidence = [representative_edges(spool, group) for group in groups]
    spool.close()
    return groups, evidence


def test_chain_uses_center_as_representative(tmp_path) -> None:
    groups, evidence = _build(
        tmp_path,
        [EvidenceEdge(1, 2, 4), EvidenceEdge(2, 3, 5)],
    )

    assert len(groups) == 1
    assert groups[0].representative_string_id == 2
    assert set(groups[0].member_string_ids) == {1, 2, 3}
    assert {(edge.left_string_id, edge.right_string_id) for edge in evidence[0]} == {
        (1, 2),
        (2, 3),
    }


def test_edge_insertion_order_does_not_change_partition(tmp_path) -> None:
    edges = [
        EvidenceEdge(1, 2, 1),
        EvidenceEdge(2, 3, 2),
        EvidenceEdge(2, 4, 3),
        EvidenceEdge(3, 4, 4),
    ]
    forward, _ = _build(tmp_path, edges)
    reverse, _ = _build(tmp_path, list(reversed(edges)))

    assert forward == reverse
    members = [member for group in forward for member in group.member_string_ids]
    assert len(members) == len(set(members)) == 4
