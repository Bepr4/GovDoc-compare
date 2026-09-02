"""Algorithm-owned validators applied after the common schema validator."""

from __future__ import annotations

import sqlite3
from typing import Mapping

from govdoc_compare.errors import ResultInvariantError
from govdoc_compare.simhash import (
    compute_simhash_reference,
    hamming_distance,
)


def validate_structured_simhash(
    connection: sqlite3.Connection,
    *,
    compatibility_fingerprints: Mapping[int, int] | None = None,
    expected_threshold: int | None = None,
    item_kind_scope: bool = False,
) -> None:
    if not item_kind_scope:
        invalid_items = connection.execute(
            "SELECT COUNT(*) FROM match_items WHERE item_kind != 'structured_unit'"
        ).fetchone()[0]
        if invalid_items:
            raise ResultInvariantError("structured SimHash item kind is malformed")
    scope = "verifier = 'simhash-v1' AND " if item_kind_scope else ""
    invalid = connection.execute(
        f"""SELECT COUNT(*) FROM evidence_edges
        WHERE {scope}(verifier != 'simhash-v1'
           OR primary_metric != 'simhash_hamming'
           OR score_direction != 'lower'
           OR primary_value != CAST(primary_value AS INTEGER)
           OR threshold != CAST(threshold AS INTEGER)
           OR primary_value < 0 OR threshold < 0 OR threshold > 11)"""
    ).fetchone()[0]
    if invalid:
        raise ResultInvariantError("structured SimHash evidence is malformed")
    if expected_threshold is not None:
        wrong_threshold = connection.execute(
            """SELECT COUNT(*) FROM evidence_edges
            WHERE threshold != ?"""
            + (" AND verifier = 'simhash-v1'" if item_kind_scope else ""),
            (expected_threshold,),
        ).fetchone()[0]
        if wrong_threshold:
            raise ResultInvariantError("structured SimHash threshold is inconsistent")
    alignment_count = connection.execute(
        """SELECT COUNT(*) FROM alignment_ops ops
        JOIN evidence_edges e ON e.edge_id = ops.edge_id
        WHERE e.verifier = 'simhash-v1'"""
        if item_kind_scope
        else "SELECT COUNT(*) FROM alignment_ops"
    ).fetchone()[0]
    if alignment_count:
        raise ResultInvariantError("structured SimHash evidence has alignment operations")
    rows = connection.execute(
        """SELECT e.left_item_id, e.right_item_id, e.primary_value,
                  ls.text, rs.text
        FROM evidence_edges e
        JOIN match_items li ON li.item_id = e.left_item_id
        JOIN strings ls ON ls.string_id = li.canonical_string_id
        JOIN match_items ri ON ri.item_id = e.right_item_id
        JOIN strings rs ON rs.string_id = ri.canonical_string_id"""
        + (" WHERE e.verifier = 'simhash-v1'" if item_kind_scope else "")
    ).fetchall()
    fingerprints = compatibility_fingerprints or {}
    for left_id, right_id, value, left_text, right_text in rows:
        if int(left_id) in fingerprints and int(right_id) in fingerprints:
            actual = hamming_distance(
                fingerprints[int(left_id)], fingerprints[int(right_id)]
            )
        else:
            actual = hamming_distance(
                compute_simhash_reference(str(left_text)),
                compute_simhash_reference(str(right_text)),
            )
        if actual != int(value):
            raise ResultInvariantError("evidence distance does not match fingerprints")


def validate_local_reuse(
    connection: sqlite3.Connection,
    *,
    expected_threshold: float | None = None,
    item_kind_scope: bool = False,
) -> None:
    if not item_kind_scope:
        invalid_items = connection.execute(
            "SELECT COUNT(*) FROM match_items WHERE item_kind != 'aligned_region'"
        ).fetchone()[0]
        if invalid_items:
            raise ResultInvariantError("local reuse item kind is malformed")
    scope = "verifier = 'banded-local-edit-v1' AND " if item_kind_scope else ""
    invalid = connection.execute(
        f"""SELECT COUNT(*) FROM evidence_edges
        WHERE {scope}(verifier != 'banded-local-edit-v1'
           OR primary_metric != 'edit_ratio'
           OR score_direction != 'lower'
           OR primary_value < 0 OR primary_value > 0.5
           OR threshold < 0 OR threshold > 0.5)"""
    ).fetchone()[0]
    if invalid:
        raise ResultInvariantError("local reuse evidence is malformed")
    if expected_threshold is not None:
        wrong_threshold = connection.execute(
            """SELECT COUNT(*) FROM evidence_edges
            WHERE ABS(threshold - ?) > 1e-12"""
            + (
                " AND verifier = 'banded-local-edit-v1'"
                if item_kind_scope
                else ""
            ),
            (expected_threshold,),
        ).fetchone()[0]
        if wrong_threshold:
            raise ResultInvariantError("local reuse threshold is inconsistent")
    rows = connection.execute(
        """SELECT e.edge_id, e.primary_value, ls.text, rs.text,
                  edit.value AS persisted_edit_count
        FROM evidence_edges e
        JOIN match_items li ON li.item_id = e.left_item_id
        JOIN strings ls ON ls.string_id = li.canonical_string_id
        JOIN match_items ri ON ri.item_id = e.right_item_id
        JOIN strings rs ON rs.string_id = ri.canonical_string_id
        LEFT JOIN edge_metrics edit
          ON edit.edge_id = e.edge_id AND edit.metric = 'edit_count'"""
        + (
            " WHERE e.verifier = 'banded-local-edit-v1'"
            if item_kind_scope
            else ""
        )
    ).fetchall()
    for edge_id, value, left_text, right_text, persisted_edit_count in rows:
        ops = connection.execute(
            """SELECT op, left_start, left_end, right_start, right_end
            FROM alignment_ops WHERE edge_id = ? ORDER BY ordinal""",
            (edge_id,),
        ).fetchall()
        if not ops:
            raise ResultInvariantError("local evidence lacks alignment operations")
        left_cursor = right_cursor = edits = 0
        for op, left_start, left_end, right_start, right_end in ops:
            left_start = int(left_start)
            left_end = int(left_end)
            right_start = int(right_start)
            right_end = int(right_end)
            if left_start != left_cursor or right_start != right_cursor:
                raise ResultInvariantError("alignment operations are not contiguous")
            left_part = str(left_text)[left_start:left_end]
            right_part = str(right_text)[right_start:right_end]
            if op == "equal":
                if not left_part or left_part != right_part:
                    raise ResultInvariantError("equal alignment operation is malformed")
            elif op == "replace":
                if not left_part or not right_part or left_part == right_part:
                    raise ResultInvariantError("replace alignment operation is malformed")
            elif op == "insert":
                if left_part or not right_part:
                    raise ResultInvariantError("insert alignment operation is malformed")
            elif op == "delete":
                if not left_part or right_part:
                    raise ResultInvariantError("delete alignment operation is malformed")
            else:
                raise ResultInvariantError("alignment operation is unknown")
            if op != "equal":
                edits += max(len(left_part), len(right_part))
            left_cursor, right_cursor = left_end, right_end
        if left_cursor != len(str(left_text)) or right_cursor != len(str(right_text)):
            raise ResultInvariantError("alignment operations do not cover item text")
        ratio = edits / max(left_cursor, right_cursor, 1)
        if abs(ratio - float(value)) > 1e-9:
            raise ResultInvariantError("local evidence metric is inconsistent")
        if persisted_edit_count is None or int(persisted_edit_count) != edits:
            raise ResultInvariantError("local edit count is inconsistent")


def validate_hybrid_table_prose(
    connection: sqlite3.Connection,
    *,
    expected_hamming_threshold: int | None = None,
    expected_edit_threshold: float | None = None,
) -> None:
    """Validate metric ownership and group namespaces in a hybrid result."""

    if int(connection.execute("PRAGMA user_version").fetchone()[0]) not in {5, 6}:
        raise ResultInvariantError("hybrid result requires schema v5 or v6")
    invalid_edges = connection.execute(
        """SELECT COUNT(*) FROM evidence_edges e
        JOIN match_items li ON li.item_id = e.left_item_id
        JOIN match_items ri ON ri.item_id = e.right_item_id
        WHERE li.item_kind != ri.item_kind
           OR (li.item_kind = 'structured_unit' AND e.verifier != 'simhash-v1')
           OR (li.item_kind = 'aligned_region'
               AND e.verifier != 'banded-local-edit-v1')"""
    ).fetchone()[0]
    invalid_groups = connection.execute(
        """SELECT COUNT(*) FROM match_groups g
        JOIN match_items i ON i.item_id = g.representative_item_id
        WHERE (i.item_kind = 'structured_unit'
               AND g.group_id NOT LIKE 'table-%')
           OR (i.item_kind = 'aligned_region'
               AND g.group_id NOT LIKE 'prose-%')"""
    ).fetchone()[0]
    if invalid_edges or invalid_groups:
        raise ResultInvariantError("hybrid evidence ownership is malformed")
    validate_structured_simhash(
        connection,
        expected_threshold=expected_hamming_threshold,
        item_kind_scope=True,
    )
    validate_local_reuse(
        connection,
        expected_threshold=expected_edit_threshold,
        item_kind_scope=True,
    )
