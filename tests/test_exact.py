from govdoc_compare.exact import build_exact_groups


def test_exact_groups_require_two_documents_and_keep_all_occurrences() -> None:
    groups = build_exact_groups(
        {
            10: [(1, "d0001"), (2, "d0001"), (4, "d0002")],
            20: [(3, "d0001"), (5, "d0001")],
            30: [(6, "d0002"), (7, "d0003")],
        }
    )

    assert [(group.canonical_string_id, group.occurrence_ids) for group in groups] == [
        (10, (1, 2, 4)),
        (30, (6, 7)),
    ]


def test_short_exact_text_is_not_filtered() -> None:
    groups = build_exact_groups({1: [(1, "d0001"), (2, "d0002")]})

    assert groups[0].occurrence_ids == (1, 2)
