"""SQLite single-source result storage and paged reads."""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
from pathlib import Path
import sqlite3
from typing import Any

from govdoc_compare.errors import ResultInvariantError
from govdoc_compare.models import EvidenceEdge, SourceSpan
from govdoc_compare.simhash import (
    fingerprint_from_blob,
    fingerprint_to_blob,
    hamming_distance,
)


SCHEMA_VERSION = 3
SUPPORTED_SCHEMA_VERSIONS = (1, 2, 3)
VIEW_PREVIEW_CHARS = 200


_SCHEMA = """
CREATE TABLE documents (
    document_id TEXT PRIMARY KEY,
    ordinal INTEGER NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    codepoint_count INTEGER NOT NULL
);
CREATE TABLE strings (
    string_id INTEGER PRIMARY KEY,
    text TEXT NOT NULL UNIQUE,
    char_length INTEGER NOT NULL,
    utf8_length INTEGER NOT NULL,
    sha256 BLOB NOT NULL CHECK(length(sha256) = 32)
);
CREATE TABLE source_blocks (
    source_block_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    source_block_index INTEGER NOT NULL,
    block_kind TEXT NOT NULL CHECK(block_kind IN (
        'prose', 'html_table', 'html_table_recovered', 'pipe_table', 'layout_noise',
        'non_content', 'table_parse_failed'
    )),
    raw_markdown_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    UNIQUE(document_id, source_block_index),
    CHECK(source_start < source_end)
) WITHOUT ROWID;
CREATE TABLE occurrences (
    occurrence_id INTEGER PRIMARY KEY,
    block_id TEXT NOT NULL UNIQUE,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    block_index INTEGER NOT NULL,
    source_block_id TEXT NOT NULL REFERENCES source_blocks(source_block_id),
    source_unit_index INTEGER NOT NULL,
    unit_kind TEXT NOT NULL CHECK(unit_kind IN ('prose', 'table_row')),
    display_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    canonical_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    UNIQUE(document_id, block_index),
    UNIQUE(source_block_id, source_unit_index)
);
CREATE TABLE occurrence_spans (
    occurrence_id INTEGER NOT NULL REFERENCES occurrences(occurrence_id),
    ordinal INTEGER NOT NULL,
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    PRIMARY KEY(occurrence_id, ordinal),
    CHECK(source_start < source_end)
) WITHOUT ROWID;
CREATE TABLE exact_groups (
    group_id TEXT PRIMARY KEY,
    canonical_string_id INTEGER NOT NULL UNIQUE REFERENCES strings(string_id)
);
CREATE TABLE exact_group_occurrences (
    group_id TEXT NOT NULL REFERENCES exact_groups(group_id),
    occurrence_id INTEGER NOT NULL REFERENCES occurrences(occurrence_id),
    PRIMARY KEY(group_id, occurrence_id)
) WITHOUT ROWID;
CREATE TABLE fingerprints (
    canonical_string_id INTEGER PRIMARY KEY REFERENCES strings(string_id),
    simhash64 BLOB NOT NULL CHECK(length(simhash64) = 8)
);
CREATE TABLE similar_groups (
    group_id TEXT PRIMARY KEY,
    representative_string_id INTEGER NOT NULL REFERENCES strings(string_id)
);
CREATE TABLE similar_group_members (
    group_id TEXT NOT NULL REFERENCES similar_groups(group_id),
    canonical_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    PRIMARY KEY(group_id, canonical_string_id),
    UNIQUE(canonical_string_id)
) WITHOUT ROWID;
CREATE TABLE evidence_edges (
    edge_id INTEGER PRIMARY KEY,
    left_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    right_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    metric TEXT NOT NULL,
    distance INTEGER NOT NULL,
    threshold INTEGER NOT NULL,
    UNIQUE(left_string_id, right_string_id),
    CHECK(left_string_id < right_string_id)
);
CREATE TABLE similar_group_evidence (
    group_id TEXT NOT NULL REFERENCES similar_groups(group_id),
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    PRIMARY KEY(group_id, edge_id)
) WITHOUT ROWID;
CREATE INDEX occurrences_by_canonical ON occurrences(canonical_string_id, document_id);
CREATE INDEX exact_occurrences_by_occurrence ON exact_group_occurrences(occurrence_id);
CREATE INDEX evidence_by_right ON evidence_edges(right_string_id, left_string_id);
"""


class ResultStorage:
    """Transactional writer for one result database."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.connection.executescript(_SCHEMA)
        self._string_ids: dict[str, int] = {}

    def insert_document(
        self,
        document_id: str,
        ordinal: int,
        sha256: str,
        byte_size: int,
        codepoint_count: int,
    ) -> None:
        self.connection.execute(
            "INSERT INTO documents VALUES (?, ?, ?, ?, ?)",
            (document_id, ordinal, sha256, byte_size, codepoint_count),
        )

    def intern_string(self, text: str, sha256: str) -> int:
        known = self._string_ids.get(text)
        if known is not None:
            return known
        cursor = self.connection.execute(
            "INSERT INTO strings(text, char_length, utf8_length, sha256) VALUES (?, ?, ?, ?)",
            (text, len(text), len(text.encode("utf-8")), bytes.fromhex(sha256)),
        )
        string_id = int(cursor.lastrowid)
        self._string_ids[text] = string_id
        return string_id

    def insert_source_block(
        self,
        *,
        source_block_id: str,
        document_id: str,
        source_block_index: int,
        block_kind: str,
        raw_markdown_string_id: int,
        source_start: int,
        source_end: int,
    ) -> None:
        self.connection.execute(
            """INSERT INTO source_blocks(
                source_block_id, document_id, source_block_index, block_kind,
                raw_markdown_string_id, source_start, source_end
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                source_block_id,
                document_id,
                source_block_index,
                block_kind,
                raw_markdown_string_id,
                source_start,
                source_end,
            ),
        )

    def insert_occurrence(
        self,
        *,
        block_id: str,
        document_id: str,
        block_index: int,
        source_block_id: str,
        source_unit_index: int,
        unit_kind: str,
        display_string_id: int,
        canonical_string_id: int,
        source_spans: Sequence[SourceSpan],
    ) -> int:
        cursor = self.connection.execute(
            """INSERT INTO occurrences(
                block_id, document_id, block_index, source_block_id,
                source_unit_index, unit_kind, display_string_id, canonical_string_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                block_id,
                document_id,
                block_index,
                source_block_id,
                source_unit_index,
                unit_kind,
                display_string_id,
                canonical_string_id,
            ),
        )
        occurrence_id = int(cursor.lastrowid)
        self.connection.executemany(
            "INSERT INTO occurrence_spans VALUES (?, ?, ?, ?)",
            [
                (occurrence_id, ordinal, span.start, span.end)
                for ordinal, span in enumerate(source_spans)
            ],
        )
        return occurrence_id

    def insert_exact_group(
        self,
        group_id: str,
        canonical_string_id: int,
        occurrence_ids: Sequence[int],
    ) -> None:
        self.connection.execute(
            "INSERT INTO exact_groups VALUES (?, ?)",
            (group_id, canonical_string_id),
        )
        self.connection.executemany(
            "INSERT INTO exact_group_occurrences VALUES (?, ?)",
            [(group_id, occurrence_id) for occurrence_id in occurrence_ids],
        )

    def insert_fingerprint(self, canonical_string_id: int, fingerprint: int) -> None:
        self.connection.execute(
            "INSERT INTO fingerprints VALUES (?, ?)",
            (canonical_string_id, fingerprint_to_blob(fingerprint)),
        )

    def insert_similar_group(
        self,
        *,
        group_id: str,
        representative_string_id: int,
        member_string_ids: Sequence[int],
        evidence_edges: Sequence[EvidenceEdge],
        threshold: int,
    ) -> None:
        self.connection.execute(
            "INSERT INTO similar_groups VALUES (?, ?)",
            (group_id, representative_string_id),
        )
        self.connection.executemany(
            "INSERT INTO similar_group_members VALUES (?, ?)",
            [(group_id, string_id) for string_id in member_string_ids],
        )
        for edge in evidence_edges:
            cursor = self.connection.execute(
                """INSERT INTO evidence_edges(
                    left_string_id, right_string_id, metric, distance, threshold
                ) VALUES (?, ?, 'simhash_hamming', ?, ?)""",
                (edge.left_string_id, edge.right_string_id, edge.distance, threshold),
            )
            self.connection.execute(
                "INSERT INTO similar_group_evidence VALUES (?, ?)",
                (group_id, int(cursor.lastrowid)),
            )

    def commit(self) -> None:
        self.connection.commit()

    def validate(self) -> None:
        self.connection.commit()
        integrity = self.connection.execute("PRAGMA integrity_check").fetchone()
        if integrity != ("ok",):
            raise ResultInvariantError("SQLite integrity_check failed")
        foreign_keys = self.connection.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_keys:
            raise ResultInvariantError("SQLite foreign key check failed")

        string_rows = self.connection.execute(
            "SELECT text, char_length, utf8_length, sha256 FROM strings"
        )
        if any(
            int(char_length) != len(text)
            or int(utf8_length) != len(text.encode("utf-8"))
            or bytes(sha256) != hashlib.sha256(text.encode("utf-8")).digest()
            for text, char_length, utf8_length, sha256 in string_rows
        ):
            raise ResultInvariantError("string metadata is invalid")

        invalid_source_blocks = self.connection.execute(
            """SELECT COUNT(*) FROM source_blocks sb
            JOIN documents d ON d.document_id = sb.document_id
            JOIN strings raw ON raw.string_id = sb.raw_markdown_string_id
            WHERE sb.source_start < 0 OR sb.source_end > d.codepoint_count
               OR raw.char_length != sb.source_end - sb.source_start
               OR EXISTS (
                    SELECT 1 FROM source_blocks previous
                    WHERE previous.document_id = sb.document_id
                      AND previous.source_block_index = sb.source_block_index - 1
                      AND previous.source_end > sb.source_start
               )"""
        ).fetchone()[0]
        malformed_source_sequences = self.connection.execute(
            """SELECT COUNT(*) FROM (
                SELECT document_id, COUNT(*) AS block_count,
                       MIN(source_block_index) AS first_index,
                       MAX(source_block_index) AS last_index
                FROM source_blocks GROUP BY document_id
            ) blocks
            WHERE blocks.first_index != 0
               OR blocks.last_index != blocks.block_count - 1"""
        ).fetchone()[0]
        if invalid_source_blocks or malformed_source_sequences:
            raise ResultInvariantError("source block is invalid")

        invalid_spans = self.connection.execute(
            """SELECT COUNT(*) FROM occurrence_spans sp
            JOIN occurrences o ON o.occurrence_id = sp.occurrence_id
            JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
            WHERE sp.source_start < sb.source_start OR sp.source_end > sb.source_end
               OR EXISTS (
                    SELECT 1 FROM occurrence_spans previous
                    WHERE previous.occurrence_id = sp.occurrence_id
                      AND previous.ordinal = sp.ordinal - 1
                      AND previous.source_end > sp.source_start
               )"""
        ).fetchone()[0]
        malformed_span_sequences = self.connection.execute(
            """SELECT COUNT(*) FROM occurrences o
            WHERE NOT EXISTS (
                    SELECT 1 FROM occurrence_spans sp
                    WHERE sp.occurrence_id = o.occurrence_id
                  )
               OR EXISTS (
                    SELECT 1 FROM (
                        SELECT occurrence_id, COUNT(*) AS span_count,
                               MIN(ordinal) AS first_ordinal, MAX(ordinal) AS last_ordinal
                        FROM occurrence_spans GROUP BY occurrence_id
                    ) spans
                    WHERE spans.occurrence_id = o.occurrence_id
                      AND (spans.first_ordinal != 0
                           OR spans.last_ordinal != spans.span_count - 1)
               )"""
        ).fetchone()[0]
        if invalid_spans or malformed_span_sequences:
            raise ResultInvariantError("source span is invalid")

        invalid_occurrence_sources = self.connection.execute(
            """SELECT COUNT(*) FROM occurrences o
            JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
            JOIN strings canonical ON canonical.string_id = o.canonical_string_id
            WHERE o.document_id != sb.document_id
               OR o.source_unit_index < 0
               OR canonical.char_length < 8
               OR (o.unit_kind = 'prose' AND (
                    sb.block_kind != 'prose' OR o.source_unit_index != 0
               ))
               OR (o.unit_kind = 'table_row'
                   AND sb.block_kind NOT IN (
                       'html_table', 'html_table_recovered', 'pipe_table'
                   ))
               OR (o.unit_kind = 'table_row' AND (
                    lower(canonical.text) LIKE '%<table%'
                    OR lower(canonical.text) LIKE '%<tr%'
                    OR lower(canonical.text) LIKE '%<td%'
                    OR lower(canonical.text) LIKE '%<th%'
               ))"""
        ).fetchone()[0]
        malformed_occurrence_sequences = self.connection.execute(
            """SELECT COUNT(*) FROM (
                SELECT document_id, COUNT(*) AS block_count,
                       MIN(block_index) AS first_index,
                       MAX(block_index) AS last_index
                FROM occurrences GROUP BY document_id
            ) blocks
            WHERE blocks.first_index != 0
               OR blocks.last_index != blocks.block_count - 1"""
        ).fetchone()[0]
        if invalid_occurrence_sources or malformed_occurrence_sequences:
            raise ResultInvariantError("occurrence source relation is invalid")

        unrelated_exact_occurrences = self.connection.execute(
            """SELECT COUNT(*) FROM exact_group_occurrences ego
            JOIN exact_groups eg ON eg.group_id = ego.group_id
            JOIN occurrences o ON o.occurrence_id = ego.occurrence_id
            WHERE o.canonical_string_id != eg.canonical_string_id"""
        ).fetchone()[0]
        if unrelated_exact_occurrences:
            raise ResultInvariantError("exact group contains unrelated occurrence")

        missing_exact_occurrences = self.connection.execute(
            """SELECT COUNT(*) FROM exact_groups eg
            JOIN occurrences o ON o.canonical_string_id = eg.canonical_string_id
            WHERE NOT EXISTS (
                SELECT 1 FROM exact_group_occurrences ego
                WHERE ego.group_id = eg.group_id
                  AND ego.occurrence_id = o.occurrence_id
            )"""
        ).fetchone()[0]
        if missing_exact_occurrences:
            raise ResultInvariantError("exact group does not contain every occurrence")

        missing_exact_groups = self.connection.execute(
            """SELECT COUNT(*) FROM (
                SELECT o.canonical_string_id
                FROM occurrences o
                GROUP BY o.canonical_string_id
                HAVING COUNT(DISTINCT o.document_id) >= 2
                   AND NOT EXISTS (
                       SELECT 1 FROM exact_groups eg
                       WHERE eg.canonical_string_id = o.canonical_string_id
                   )
            )"""
        ).fetchone()[0]
        if missing_exact_groups:
            raise ResultInvariantError(
                "cross-document canonical text lacks exact group"
            )

        invalid_exact = self.connection.execute(
            """SELECT COUNT(*) FROM exact_groups eg
            WHERE (SELECT COUNT(DISTINCT o.document_id)
                   FROM exact_group_occurrences ego
                   JOIN occurrences o ON o.occurrence_id = ego.occurrence_id
                   WHERE ego.group_id = eg.group_id) < 2"""
        ).fetchone()[0]
        if invalid_exact:
            raise ResultInvariantError("exact group does not span two documents")

        missing_representatives = self.connection.execute(
            """SELECT COUNT(*) FROM similar_groups sg
            WHERE NOT EXISTS (
                SELECT 1 FROM similar_group_members m
                WHERE m.group_id = sg.group_id
                  AND m.canonical_string_id = sg.representative_string_id
            )"""
        ).fetchone()[0]
        if missing_representatives:
            raise ResultInvariantError("representative is not a group member")

        invalid_similar_members = self.connection.execute(
            """SELECT COUNT(*) FROM similar_group_members m
            WHERE NOT EXISTS (
                    SELECT 1 FROM fingerprints f
                    WHERE f.canonical_string_id = m.canonical_string_id
                  )
               OR NOT EXISTS (
                    SELECT 1 FROM occurrences o
                    WHERE o.canonical_string_id = m.canonical_string_id
                  )
               OR (SELECT COUNT(DISTINCT o.document_id) FROM occurrences o
                   WHERE o.canonical_string_id = m.canonical_string_id) != 1"""
        ).fetchone()[0]
        exact_similar_overlap = self.connection.execute(
            """SELECT COUNT(*) FROM exact_groups eg
            JOIN similar_group_members m
              ON m.canonical_string_id = eg.canonical_string_id"""
        ).fetchone()[0]
        if invalid_similar_members or exact_similar_overlap:
            raise ResultInvariantError(
                "similar member violates fingerprint or exact partition"
            )

        invalid_similar = self.connection.execute(
            """SELECT COUNT(*) FROM similar_group_members m
            JOIN similar_groups g ON g.group_id = m.group_id
            WHERE m.canonical_string_id != g.representative_string_id
              AND NOT EXISTS (
                SELECT 1 FROM similar_group_evidence ge
                JOIN evidence_edges e ON e.edge_id = ge.edge_id
                WHERE ge.group_id = m.group_id
                  AND ((e.left_string_id = g.representative_string_id
                        AND e.right_string_id = m.canonical_string_id)
                    OR (e.right_string_id = g.representative_string_id
                        AND e.left_string_id = m.canonical_string_id))
              )"""
        ).fetchone()[0]
        if invalid_similar:
            raise ResultInvariantError("similar member lacks representative evidence")

        malformed_evidence = self.connection.execute(
            """SELECT COUNT(*) FROM similar_group_evidence ge
            JOIN evidence_edges e ON e.edge_id = ge.edge_id
            WHERE e.metric != 'simhash_hamming'
               OR e.distance < 0 OR e.threshold < 0 OR e.threshold > 11
               OR e.distance > e.threshold
               OR NOT EXISTS (
                    SELECT 1 FROM similar_group_members left_member
                    WHERE left_member.group_id = ge.group_id
                      AND left_member.canonical_string_id = e.left_string_id
               )
               OR NOT EXISTS (
                    SELECT 1 FROM similar_group_members right_member
                    WHERE right_member.group_id = ge.group_id
                      AND right_member.canonical_string_id = e.right_string_id
               )
               OR EXISTS (
                    SELECT 1 FROM occurrences left_occurrence
                    JOIN occurrences right_occurrence
                      ON right_occurrence.canonical_string_id = e.right_string_id
                     AND right_occurrence.document_id = left_occurrence.document_id
                    WHERE left_occurrence.canonical_string_id = e.left_string_id
               )"""
        ).fetchone()[0]
        orphan_evidence = self.connection.execute(
            """SELECT COUNT(*) FROM evidence_edges e
            WHERE NOT EXISTS (
                SELECT 1 FROM similar_group_evidence ge WHERE ge.edge_id = e.edge_id
            )"""
        ).fetchone()[0]
        nonminimal_evidence = self.connection.execute(
            """SELECT COUNT(*) FROM similar_groups sg
            WHERE (SELECT COUNT(*) FROM similar_group_evidence ge
                   WHERE ge.group_id = sg.group_id)
                != (SELECT COUNT(*) - 1 FROM similar_group_members m
                    WHERE m.group_id = sg.group_id)"""
        ).fetchone()[0]
        if malformed_evidence or orphan_evidence or nonminimal_evidence:
            raise ResultInvariantError("similar evidence is malformed")

        fingerprint_rows = self.connection.execute(
            """SELECT e.distance, left_fingerprint.simhash64, right_fingerprint.simhash64
            FROM evidence_edges e
            JOIN fingerprints left_fingerprint
              ON left_fingerprint.canonical_string_id = e.left_string_id
            JOIN fingerprints right_fingerprint
              ON right_fingerprint.canonical_string_id = e.right_string_id"""
        ).fetchall()
        if any(
            int(distance)
            != hamming_distance(
                fingerprint_from_blob(bytes(left_fingerprint)),
                fingerprint_from_blob(bytes(right_fingerprint)),
            )
            for distance, left_fingerprint, right_fingerprint in fingerprint_rows
        ):
            raise ResultInvariantError("evidence distance does not match fingerprints")

        malformed_similar_groups = self.connection.execute(
            """SELECT COUNT(*) FROM similar_groups sg
            WHERE (SELECT COUNT(*) FROM similar_group_members m
                   WHERE m.group_id = sg.group_id) < 2
               OR (SELECT COUNT(DISTINCT o.document_id)
                   FROM similar_group_members m
                   JOIN occurrences o ON o.canonical_string_id = m.canonical_string_id
                   WHERE m.group_id = sg.group_id) < 2"""
        ).fetchone()[0]
        if malformed_similar_groups:
            raise ResultInvariantError("similar group does not span two documents")

        duplicate_members = self.connection.execute(
            """SELECT COUNT(*) FROM (
                SELECT canonical_string_id FROM similar_group_members
                GROUP BY canonical_string_id HAVING COUNT(*) != 1
            )"""
        ).fetchone()[0]
        if duplicate_members:
            raise ResultInvariantError("similar member appears in multiple groups")

    def checkpoint_and_close(self) -> None:
        self.connection.commit()
        self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.connection.execute("PRAGMA journal_mode = DELETE")
        self.connection.close()

    def close(self) -> None:
        self.connection.close()


class ResultReader:
    """Read-only count and paged-view access to a completed result."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row

    def close(self) -> None:
        self.connection.close()

    def counts(self) -> dict[str, int]:
        tables = [
            "documents",
            "strings",
            "source_blocks",
            "occurrences",
            "exact_groups",
            "similar_groups",
            "evidence_edges",
        ]
        return {
            table: int(
                self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
            for table in tables
        }

    def fetch_group_page(
        self, category: str, *, page: int = 1, page_size: int = 100
    ) -> dict[str, Any]:
        if category not in {"exact", "similar"}:
            raise ValueError("category must be exact or similar")
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError(
                "page must be positive and page_size must be between 1 and 100"
            )
        total = int(
            self.connection.execute(
                f"SELECT COUNT(*) FROM {category}_groups"
            ).fetchone()[0]
        )
        offset = (page - 1) * page_size
        items = (
            self._fetch_exact_items(page_size, offset)
            if category == "exact"
            else self._fetch_similar_items(page_size, offset)
        )
        returned = len(items)
        remaining = max(total - offset - returned, 0)
        return {
            "category": category,
            "page": page,
            "page_size": page_size,
            "total": total,
            "remaining": remaining,
            "has_more": remaining > 0,
            "items": items,
        }

    def _fetch_exact_items(self, limit: int, offset: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """SELECT eg.group_id, eg.canonical_string_id,
                      substr(s.text, 1, ?) AS text_preview, s.char_length,
                      COUNT(DISTINCT o.document_id) AS document_count,
                      COUNT(*) AS occurrence_count
            FROM exact_groups eg
            JOIN strings s ON s.string_id = eg.canonical_string_id
            JOIN exact_group_occurrences ego ON ego.group_id = eg.group_id
            JOIN occurrences o ON o.occurrence_id = ego.occurrence_id
            GROUP BY eg.group_id
            ORDER BY document_count DESC, s.char_length DESC, eg.group_id
            LIMIT ? OFFSET ?""",
            (VIEW_PREVIEW_CHARS, limit, offset),
        ).fetchall()
        return [dict(row) for row in rows]

    def _fetch_similar_items(self, limit: int, offset: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """SELECT sg.group_id, sg.representative_string_id,
                      substr(s.text, 1, ?) AS representative_preview, s.char_length,
                      COUNT(DISTINCT o.document_id) AS document_count,
                      COUNT(DISTINCT m.canonical_string_id) AS member_count,
                      MAX(e.distance) AS max_distance
            FROM similar_groups sg
            JOIN strings s ON s.string_id = sg.representative_string_id
            JOIN similar_group_members m ON m.group_id = sg.group_id
            JOIN occurrences o ON o.canonical_string_id = m.canonical_string_id
            LEFT JOIN similar_group_evidence ge ON ge.group_id = sg.group_id
            LEFT JOIN evidence_edges e ON e.edge_id = ge.edge_id
            GROUP BY sg.group_id
            ORDER BY document_count DESC, s.char_length DESC, max_distance ASC, sg.group_id
            LIMIT ? OFFSET ?""",
            (VIEW_PREVIEW_CHARS, limit, offset),
        ).fetchall()
        return [dict(row) for row in rows]

    def fetch_group_detail(self, category: str, group_id: str) -> dict[str, Any]:
        """Load full text and evidence for one explicitly requested group."""

        if category == "exact":
            row = self.connection.execute(
                """SELECT eg.group_id, eg.canonical_string_id, s.text, s.char_length
                FROM exact_groups eg JOIN strings s ON s.string_id = eg.canonical_string_id
                WHERE eg.group_id = ?""",
                (group_id,),
            ).fetchone()
            if row is None:
                raise KeyError(group_id)
            occurrences = self.connection.execute(
                """SELECT o.occurrence_id, o.document_id, o.block_index,
                          o.source_block_id, sb.source_block_index,
                          o.source_unit_index, o.unit_kind, sb.block_kind
                FROM exact_group_occurrences ego
                JOIN occurrences o ON o.occurrence_id = ego.occurrence_id
                JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
                WHERE ego.group_id = ? ORDER BY o.document_id, o.block_index""",
                (group_id,),
            ).fetchall()
            detail = dict(row)
            detail["occurrences"] = self._with_source_spans(occurrences)
            return detail
        if category == "similar":
            row = self.connection.execute(
                """SELECT sg.group_id, sg.representative_string_id, s.text AS representative_text
                FROM similar_groups sg
                JOIN strings s ON s.string_id = sg.representative_string_id
                WHERE sg.group_id = ?""",
                (group_id,),
            ).fetchone()
            if row is None:
                raise KeyError(group_id)
            members = self.connection.execute(
                """SELECT m.canonical_string_id, s.text
                FROM similar_group_members m
                JOIN strings s ON s.string_id = m.canonical_string_id
                WHERE m.group_id = ? ORDER BY m.canonical_string_id""",
                (group_id,),
            ).fetchall()
            edges = self.connection.execute(
                """SELECT e.left_string_id, e.right_string_id, e.distance, e.threshold
                FROM similar_group_evidence ge
                JOIN evidence_edges e ON e.edge_id = ge.edge_id
                WHERE ge.group_id = ? ORDER BY e.left_string_id, e.right_string_id""",
                (group_id,),
            ).fetchall()
            occurrences = self.connection.execute(
                """SELECT o.occurrence_id, o.document_id, o.block_index,
                          o.canonical_string_id, o.source_block_id,
                          sb.source_block_index, o.source_unit_index,
                          o.unit_kind, sb.block_kind
                FROM similar_group_members m
                JOIN occurrences o ON o.canonical_string_id = m.canonical_string_id
                JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
                WHERE m.group_id = ?
                ORDER BY o.document_id, o.block_index, o.occurrence_id""",
                (group_id,),
            ).fetchall()
            detail = dict(row)
            detail["members"] = [dict(item) for item in members]
            detail["evidence_edges"] = [dict(item) for item in edges]
            detail["occurrences"] = self._with_source_spans(occurrences)
            return detail
        raise ValueError("category must be exact or similar")

    def _with_source_spans(
        self, occurrences: Sequence[sqlite3.Row]
    ) -> list[dict[str, Any]]:
        items = [dict(occurrence) for occurrence in occurrences]
        if not items:
            return items
        occurrence_ids = [int(item["occurrence_id"]) for item in items]
        placeholders = ",".join("?" for _ in occurrence_ids)
        rows = self.connection.execute(
            f"""SELECT occurrence_id, source_start, source_end
            FROM occurrence_spans
            WHERE occurrence_id IN ({placeholders})
            ORDER BY occurrence_id, ordinal""",
            occurrence_ids,
        ).fetchall()
        spans_by_occurrence: dict[int, list[dict[str, int]]] = {
            occurrence_id: [] for occurrence_id in occurrence_ids
        }
        for row in rows:
            spans_by_occurrence[int(row["occurrence_id"])].append(
                {
                    "start": int(row["source_start"]),
                    "end": int(row["source_end"]),
                }
            )
        for item in items:
            item["source_spans"] = spans_by_occurrence[int(item["occurrence_id"])]
        return items
