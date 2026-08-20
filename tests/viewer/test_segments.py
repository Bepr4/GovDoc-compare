from __future__ import annotations

import random

import pytest

from govdoc_compare.viewer.segments import (
    DisplayAtom,
    DisplayRelation,
    SegmentInvariantError,
    SegmentOccurrence,
    build_compressed_segment_index,
    build_segment_index,
)


def test_exact_atoms_form_one_maximal_prose_segment() -> None:
    atoms = [
        _atom("exact", index, index, group_id=f"exact-{index}")
        for index in range(3)
    ]

    index = build_segment_index(
        atoms,
        category="exact",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert len(index.segments) == 1
    segment = index.segments[0]
    assert [unit.group_id for unit in segment.tracks[0].units] == [
        "exact-0",
        "exact-1",
        "exact-2",
    ]
    assert segment.char_length == 30
    assert len(segment.tracks) == 1
    assert len(segment.tracks[0].locations) == 1


def test_gap_on_either_side_breaks_prose_segment() -> None:
    atoms = [
        _atom("exact", 0, 0, group_id="exact-0"),
        _atom("exact", 1, 2, group_id="exact-1"),
    ]

    index = build_segment_index(
        atoms,
        category="exact",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert [segment.unit_count for segment in index.segments] == [1, 1]


def test_table_rows_merge_only_inside_the_same_source_block() -> None:
    atoms = [
        _atom(
            "exact",
            0,
            0,
            group_id="exact-0",
            unit_kind="table_row",
            left_source_block="left-table-1",
            right_source_block="right-table-1",
            source_unit_index=0,
        ),
        _atom(
            "exact",
            0,
            0,
            group_id="exact-1",
            unit_kind="table_row",
            left_source_block="left-table-1",
            right_source_block="right-table-1",
            source_unit_index=1,
            occurrence_offset=10,
        ),
        _atom(
            "exact",
            1,
            1,
            group_id="exact-2",
            unit_kind="table_row",
            left_source_block="left-table-2",
            right_source_block="right-table-2",
            source_unit_index=0,
            occurrence_offset=20,
        ),
    ]

    index = build_segment_index(
        atoms,
        category="exact",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert [segment.unit_count for segment in index.segments] == [2, 1]


def test_repeated_evidence_sequence_keeps_both_location_pairs() -> None:
    atoms = [
        _atom("exact", 0, 0, group_id="exact-0"),
        _atom("exact", 1, 1, group_id="exact-1"),
        _atom("exact", 4, 7, group_id="exact-0", occurrence_offset=10),
        _atom("exact", 5, 8, group_id="exact-1", occurrence_offset=20),
    ]

    index = build_segment_index(
        atoms,
        category="exact",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert len(index.segments) == 1
    assert len(index.segments[0].tracks) == 1
    assert len(index.segments[0].tracks[0].locations) == 2
    detail = index.segments[0].detail(
        left_document_id="d0001",
        right_document_id="d0002",
        location_page=1,
        location_page_size=20,
    )
    assert detail["track_count"] == 1
    assert detail["active_track"]["locations"]["total"] == 2


def test_same_similar_group_sequence_forms_multiple_evidence_tracks() -> None:
    atoms = [
        _atom("similar", 0, 0, group_id="similar-0", edge_id=11, distance=2),
        _atom(
            "similar",
            1,
            1,
            group_id="similar-1",
            edge_id=12,
            distance=5,
            occurrence_offset=1,
        ),
        _atom(
            "similar",
            4,
            7,
            group_id="similar-0",
            edge_id=21,
            distance=3,
            occurrence_offset=10,
        ),
        _atom(
            "similar",
            5,
            8,
            group_id="similar-1",
            edge_id=22,
            distance=4,
            occurrence_offset=11,
        ),
    ]

    index = build_segment_index(
        atoms,
        category="similar",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert len(index.segments) == 1
    segment = index.segments[0]
    assert len(segment.tracks) == 2
    assert [[unit.edge_id for unit in track.units] for track in segment.tracks] == [
        [11, 12],
        [21, 22],
    ]
    assert segment.location_count == 2
    assert segment.worst_primary_value == 5
    indexed_atoms = [
        atom
        for track in segment.tracks
        for location in track.locations
        for atom in location.atoms
    ]
    assert len(indexed_atoms) == len(atoms)
    assert set(indexed_atoms) == set(atoms)
    first_detail = segment.detail(
        left_document_id="d0001",
        right_document_id="d0002",
        location_page=1,
        location_page_size=20,
    )
    second_detail = segment.detail(
        left_document_id="d0001",
        right_document_id="d0002",
        track_id=segment.tracks[1].track_id,
        location_page=1,
        location_page_size=20,
    )
    assert first_detail["track_count"] == 2
    assert [unit["edge_id"] for unit in second_detail["active_track"]["units"]] == [
        21,
        22,
    ]
    with pytest.raises(KeyError, match="missing-track"):
        segment.detail(
            left_document_id="d0001",
            right_document_id="d0002",
            track_id="missing-track",
            location_page=1,
            location_page_size=20,
        )


def test_different_group_order_stays_in_different_frames() -> None:
    atoms = [
        _atom("similar", 0, 0, group_id="similar-a", edge_id=11, distance=2),
        _atom(
            "similar",
            1,
            1,
            group_id="similar-b",
            edge_id=12,
            distance=3,
            occurrence_offset=1,
        ),
        _atom(
            "similar",
            4,
            7,
            group_id="similar-b",
            edge_id=21,
            distance=3,
            occurrence_offset=10,
        ),
        _atom(
            "similar",
            5,
            8,
            group_id="similar-a",
            edge_id=22,
            distance=2,
            occurrence_offset=11,
        ),
    ]

    index = build_segment_index(
        atoms,
        category="similar",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert len(index.segments) == 2


def test_similar_segment_preserves_each_direct_edge_and_worst_distance() -> None:
    atoms = [
        _atom(
            "similar",
            0,
            0,
            group_id="similar-0",
            edge_id=11,
            distance=2,
        ),
        _atom(
            "similar",
            1,
            1,
            group_id="similar-1",
            edge_id=12,
            distance=5,
            occurrence_offset=10,
        ),
    ]

    index = build_segment_index(
        atoms,
        category="similar",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    segment = index.segments[0]
    assert segment.worst_primary_value == 5
    assert [unit.edge_id for unit in segment.tracks[0].units] == [11, 12]


def test_cross_type_relation_is_retained_as_an_unmerged_singleton() -> None:
    atom = _atom("exact", 0, 0, group_id="exact-mixed")
    mixed = DisplayAtom(
        **{
            **atom.__dict__,
            "right": SegmentOccurrence(
                **{
                    **atom.right.__dict__,
                    "source_block_id": "right-table",
                    "unit_kind": "table_row",
                }
            ),
        }
    )

    index = build_segment_index(
        [mixed],
        category="exact",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    assert len(index.segments) == 1
    assert index.segments[0].unit_kind == "mixed"
    assert len(index.segments[0].tracks[0].units) == 1


def test_compressed_index_matches_eager_oracle_with_shared_similar_side() -> None:
    relations = (
        _relation("similar", "similar-a", 1, 11, edge_id=101, distance=2),
        _relation("similar", "similar-a", 1, 12, edge_id=102, distance=3),
        _relation("similar", "similar-b", 2, 13, edge_id=103, distance=4),
    )
    occurrences = (
        _occurrence(1, 1, "d0001", 0),
        _occurrence(2, 2, "d0001", 1),
        _occurrence(11, 11, "d0002", 0),
        _occurrence(12, 12, "d0002", 3),
        _occurrence(13, 13, "d0002", 1),
    )

    _assert_compressed_matches_eager(relations, occurrences, "similar")


def test_compressed_index_matches_eager_oracle_for_mixed_exact_grid() -> None:
    relation = _relation("exact", "exact-a", 1, 1)
    occurrences = (
        _occurrence(1, 1, "d0001", 0),
        _occurrence(
            2,
            1,
            "d0001",
            2,
            unit_kind="table_row",
            source_block_id="left-table",
            source_unit_index=0,
        ),
        _occurrence(11, 1, "d0002", 0),
        _occurrence(
            12,
            1,
            "d0002",
            2,
            unit_kind="table_row",
            source_block_id="right-table",
            source_unit_index=0,
        ),
    )

    _assert_compressed_matches_eager((relation,), occurrences, "exact")


def test_compressed_locations_are_counted_and_paged_without_product_storage() -> None:
    relation = _relation("exact", "exact-repeat", 1, 1)
    occurrences = tuple(
        [
            _occurrence(index + 1, 1, "d0001", index * 2)
            for index in range(3)
        ]
        + [
            _occurrence(index + 101, 1, "d0002", index * 2)
            for index in range(4)
        ]
    )

    index = build_compressed_segment_index(
        (relation,),
        occurrences,
        category="exact",
        left_document_id="d0001",
        right_document_id="d0002",
    )

    segment = index.segments[0]
    assert index.relation_cell_count == 12
    assert segment.location_count == 12
    detail = segment.detail(
        left_document_id="d0001",
        right_document_id="d0002",
        location_page=2,
        location_page_size=5,
    )
    assert detail["active_track"]["locations"]["total"] == 12
    assert [
        location["location_ordinal"]
        for location in detail["active_track"]["locations"]["items"]
    ] == [6, 7, 8, 9, 10]


def test_compressed_index_enforces_chain_cell_budget() -> None:
    relation = _relation("exact", "exact-repeat", 1, 1)
    occurrences = (
        _occurrence(1, 1, "d0001", 0),
        _occurrence(2, 1, "d0001", 2),
        _occurrence(11, 1, "d0002", 0),
        _occurrence(12, 1, "d0002", 2),
    )

    with pytest.raises(SegmentInvariantError, match="4 exceeds budget 3"):
        build_compressed_segment_index(
            (relation,),
            occurrences,
            category="exact",
            left_document_id="d0001",
            right_document_id="d0002",
            max_chain_cells=3,
        )


def test_compressed_index_matches_eager_oracle_on_random_small_graphs() -> None:
    generator = random.Random(20260819)
    for _ in range(40):
        left_items = [generator.randrange(1, 4) for _ in range(6)]
        right_items = [generator.randrange(11, 14) for _ in range(7)]
        item_pairs = {
            (left_item, right_item)
            for left_item in set(left_items)
            for right_item in set(right_items)
            if generator.random() < 0.55
        }
        if not item_pairs:
            item_pairs.add((left_items[0], right_items[0]))
        relations = tuple(
            _relation(
                "similar",
                f"similar-{(left_item + right_item) % 3}",
                left_item,
                right_item,
                edge_id=index + 1,
                distance=(left_item + right_item) % 11,
            )
            for index, (left_item, right_item) in enumerate(sorted(item_pairs))
        )
        occurrences = tuple(
            [
                _occurrence(index + 1, item_id, "d0001", index)
                for index, item_id in enumerate(left_items)
            ]
            + [
                _occurrence(index + 101, item_id, "d0002", index)
                for index, item_id in enumerate(right_items)
            ]
        )

        _assert_compressed_matches_eager(relations, occurrences, "similar")


def _assert_compressed_matches_eager(
    relations: tuple[DisplayRelation, ...],
    occurrences: tuple[SegmentOccurrence, ...],
    category: str,
) -> None:
    eager = build_segment_index(
        _expand_atoms(relations, occurrences),
        category=category,  # type: ignore[arg-type]
        left_document_id="d0001",
        right_document_id="d0002",
    )
    compressed = build_compressed_segment_index(
        relations,
        occurrences,
        category=category,  # type: ignore[arg-type]
        left_document_id="d0001",
        right_document_id="d0002",
    )
    assert compressed.page(
        page=1,
        page_size=100,
        min_length=0,
        sort="source",
        preview_chars=320,
    ) == eager.page(
        page=1,
        page_size=100,
        min_length=0,
        sort="source",
        preview_chars=320,
    )
    for eager_segment in eager.segments:
        compressed_segment = compressed.get(eager_segment.segment_id)
        assert [track.track_id for track in compressed_segment.tracks] == [
            track.track_id for track in eager_segment.tracks
        ]
        for eager_track in eager_segment.tracks:
            assert compressed_segment.detail(
                left_document_id="d0001",
                right_document_id="d0002",
                track_id=eager_track.track_id,
                location_page=1,
                location_page_size=100,
            ) == eager_segment.detail(
                left_document_id="d0001",
                right_document_id="d0002",
                track_id=eager_track.track_id,
                location_page=1,
                location_page_size=100,
            )


def _expand_atoms(
    relations: tuple[DisplayRelation, ...],
    occurrences: tuple[SegmentOccurrence, ...],
) -> list[DisplayAtom]:
    left_by_item: dict[int, list[SegmentOccurrence]] = {}
    right_by_item: dict[int, list[SegmentOccurrence]] = {}
    for occurrence in occurrences:
        target = left_by_item if occurrence.document_id == "d0001" else right_by_item
        target.setdefault(occurrence.item_id, []).append(occurrence)
    return [
        relation.atom(left, right)
        for relation in relations
        for left in left_by_item.get(relation.left_item_id, [])
        for right in right_by_item.get(relation.right_item_id, [])
    ]


def _relation(
    category: str,
    group_id: str,
    left_item_id: int,
    right_item_id: int,
    *,
    edge_id: int | None = None,
    distance: int | None = None,
) -> DisplayRelation:
    return DisplayRelation(
        category=category,  # type: ignore[arg-type]
        group_id=group_id,
        left_item_id=left_item_id,
        right_item_id=right_item_id,
        left_text=f"left text {left_item_id}",
        right_text=f"right text {right_item_id}",
        left_char_length=10,
        right_char_length=10,
        edge_id=edge_id,
        verifier="simhash-v1" if category == "similar" else None,
        primary_metric="simhash_hamming" if category == "similar" else None,
        primary_value=float(distance) if distance is not None else None,
        threshold=10.0 if category == "similar" else None,
        score_direction="lower" if category == "similar" else None,
    )


def _occurrence(
    occurrence_id: int,
    item_id: int,
    document_id: str,
    source_block_index: int,
    *,
    unit_kind: str = "prose",
    source_block_id: str | None = None,
    source_unit_index: int = 0,
) -> SegmentOccurrence:
    return SegmentOccurrence(
        occurrence_id=occurrence_id,
        item_id=item_id,
        document_id=document_id,
        block_id=f"{document_id}-b{source_block_index}",
        block_index=source_block_index,
        source_block_id=(
            source_block_id or f"{document_id}-source-{source_block_index}"
        ),
        source_block_index=source_block_index,
        source_unit_index=source_unit_index,
        unit_kind=unit_kind,  # type: ignore[arg-type]
    )


def _atom(
    category: str,
    left_block: int,
    right_block: int,
    *,
    group_id: str,
    unit_kind: str = "prose",
    left_source_block: str | None = None,
    right_source_block: str | None = None,
    source_unit_index: int = 0,
    occurrence_offset: int = 0,
    edge_id: int | None = None,
    distance: int | None = None,
) -> DisplayAtom:
    left_id = 100 + occurrence_offset
    right_id = 200 + occurrence_offset
    return DisplayAtom(
        category=category,  # type: ignore[arg-type]
        group_id=group_id,
        left=SegmentOccurrence(
            occurrence_id=left_id,
            item_id=left_id,
            document_id="d0001",
            block_id=f"left-{left_id}",
            block_index=left_block,
            source_block_id=left_source_block or f"left-source-{left_block}",
            source_block_index=left_block,
            source_unit_index=source_unit_index,
            unit_kind=unit_kind,  # type: ignore[arg-type]
        ),
        right=SegmentOccurrence(
            occurrence_id=right_id,
            item_id=right_id,
            document_id="d0002",
            block_id=f"right-{right_id}",
            block_index=right_block,
            source_block_id=right_source_block or f"right-source-{right_block}",
            source_block_index=right_block,
            source_unit_index=source_unit_index,
            unit_kind=unit_kind,  # type: ignore[arg-type]
        ),
        left_text=f"left text {group_id}",
        right_text=f"right text {group_id}",
        left_char_length=10,
        right_char_length=10,
        edge_id=edge_id,
        verifier="simhash-v1" if category == "similar" else None,
        primary_metric="simhash_hamming" if category == "similar" else None,
        primary_value=float(distance) if distance is not None else None,
        threshold=10.0 if category == "similar" else None,
        score_direction="lower" if category == "similar" else None,
    )
