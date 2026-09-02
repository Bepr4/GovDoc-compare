from __future__ import annotations

import hashlib
from pathlib import Path
import sqlite3

from research.compare_preprocessing_ab import (
    compare_signature_sets,
    semantic_result_sets,
)


def test_semantic_result_sets_compare_content_without_exporting_digests(
    tmp_path: Path,
) -> None:
    raw_path = tmp_path / "raw.sqlite3"
    clean_path = tmp_path / "clean.sqlite3"
    _write_result(raw_path, schema=4, include_clean_only=False)
    _write_result(clean_path, schema=6, include_clean_only=True)

    raw_schema, raw = semantic_result_sets(raw_path)
    clean_schema, clean = semantic_result_sets(clean_path)
    exact = compare_signature_sets(raw["exact_all"], clean["exact_all"])
    evidence = compare_signature_sets(
        raw["evidence_all"], clean["evidence_all"]
    )

    assert raw_schema == 4
    assert clean_schema == 6
    assert exact == {
        "raw": 1,
        "clean": 2,
        "intersection": 1,
        "raw_only": 0,
        "clean_only": 1,
        "jaccard": 0.5,
    }
    assert evidence["raw"] == evidence["clean"] == 1
    assert evidence["jaccard"] == 1.0
    assert raw["exact_prose"] == clean["exact_prose"] == set()
    assert len(clean["exact_table"]) == 2
    assert all(
        set(values) == {
            "raw",
            "clean",
            "intersection",
            "raw_only",
            "clean_only",
            "jaccard",
        }
        for values in (exact, evidence)
    )


def _write_result(
    path: Path,
    *,
    schema: int,
    include_clean_only: bool,
) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        f"""
        PRAGMA user_version = {schema};
        CREATE TABLE strings (
            string_id INTEGER PRIMARY KEY,
            sha256 BLOB NOT NULL
        );
        CREATE TABLE match_items (
            item_id INTEGER PRIMARY KEY,
            item_kind TEXT NOT NULL,
            canonical_string_id INTEGER NOT NULL
        );
        CREATE TABLE occurrences (
            occurrence_id INTEGER PRIMARY KEY,
            item_id INTEGER NOT NULL,
            document_id TEXT NOT NULL
        );
        CREATE TABLE match_groups (
            group_id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            representative_item_id INTEGER NOT NULL
        );
        CREATE TABLE group_members (
            group_id TEXT NOT NULL,
            item_id INTEGER NOT NULL
        );
        CREATE TABLE evidence_edges (
            edge_id INTEGER PRIMARY KEY,
            left_item_id INTEGER NOT NULL,
            right_item_id INTEGER NOT NULL,
            verifier TEXT NOT NULL,
            primary_metric TEXT NOT NULL,
            primary_value REAL NOT NULL,
            threshold REAL NOT NULL,
            score_direction TEXT NOT NULL
        );
        CREATE TABLE edge_metrics (
            edge_id INTEGER NOT NULL,
            metric TEXT NOT NULL,
            value REAL NOT NULL
        );
        CREATE TABLE alignment_ops (
            edge_id INTEGER NOT NULL,
            ordinal INTEGER NOT NULL,
            op TEXT NOT NULL,
            left_start INTEGER NOT NULL,
            left_end INTEGER NOT NULL,
            right_start INTEGER NOT NULL,
            right_end INTEGER NOT NULL
        );
        """
    )
    texts = ("exact", "left", "right", "clean-only")
    for string_id, text in enumerate(texts, start=1):
        connection.execute(
            "INSERT INTO strings VALUES (?, ?)",
            (string_id, hashlib.sha256(text.encode()).digest()),
        )
    connection.executemany(
        "INSERT INTO match_items VALUES (?, 'structured_unit', ?)",
        ((1, 1), (2, 2), (3, 3)),
    )
    connection.executemany(
        "INSERT INTO occurrences VALUES (?, ?, ?)",
        ((1, 1, "d0001"), (2, 1, "d0002")),
    )
    connection.executemany(
        "INSERT INTO match_groups VALUES (?, ?, ?)",
        (("exact-1", "exact", 1), ("similar-1", "similar", 2)),
    )
    connection.executemany(
        "INSERT INTO group_members VALUES (?, ?)",
        (("exact-1", 1), ("similar-1", 2), ("similar-1", 3)),
    )
    connection.execute(
        "INSERT INTO evidence_edges VALUES (1, 2, 3, 'simhash', 'simhash_hamming', 2, 10, 'lower')"
    )
    connection.execute(
        "INSERT INTO edge_metrics VALUES (1, 'simhash_hamming', 2)"
    )
    if include_clean_only:
        connection.execute(
            "INSERT INTO match_items VALUES (4, 'structured_unit', 4)"
        )
        connection.executemany(
            "INSERT INTO occurrences VALUES (?, 4, ?)",
            ((3, "d0001"), (4, "d0002")),
        )
        connection.execute(
            "INSERT INTO match_groups VALUES ('exact-2', 'exact', 4)"
        )
        connection.execute(
            "INSERT INTO group_members VALUES ('exact-2', 4)"
        )
    connection.commit()
    connection.close()
