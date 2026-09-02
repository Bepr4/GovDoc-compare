"""Algorithm-neutral SQLite schemas v4/v5/v6 and bounded read access."""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
from pathlib import Path
import sqlite3
from typing import Any

from govdoc_compare.errors import ResultInvariantError
from govdoc_compare.models import (
    AlignmentOp,
    EvidenceEdge,
    EvidenceRecord,
    SourceSpan,
)


SCHEMA_VERSION = 4
HYBRID_SCHEMA_VERSION = 5
PREPROCESSING_SCHEMA_VERSION = 6
SUPPORTED_SCHEMA_VERSIONS = (1, 2, 3, 4, 5, 6)
VIEW_PREVIEW_CHARS = 200
_METRIC_LABELS = {
    "simhash_hamming": "SimHash Hamming",
    "edit_ratio": "编辑比例",
}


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
        'prose', 'html_table', 'html_table_recovered', 'pipe_table',
        'layout_noise', 'non_content', 'table_parse_failed'
    )),
    raw_markdown_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    UNIQUE(document_id, source_block_index),
    CHECK(source_start < source_end)
) WITHOUT ROWID;
CREATE TABLE match_items (
    item_id INTEGER PRIMARY KEY,
    item_kind TEXT NOT NULL CHECK(item_kind IN ('structured_unit', 'aligned_region')),
    display_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    canonical_string_id INTEGER NOT NULL UNIQUE REFERENCES strings(string_id)
);
CREATE TABLE occurrences (
    occurrence_id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    occurrence_index INTEGER NOT NULL,
    block_id TEXT,
    block_index INTEGER,
    source_block_id TEXT REFERENCES source_blocks(source_block_id),
    source_unit_index INTEGER,
    unit_kind TEXT NOT NULL CHECK(unit_kind IN ('prose', 'table_row', 'aligned_region')),
    UNIQUE(item_id, document_id, occurrence_index),
    UNIQUE(block_id)
);
CREATE TABLE occurrence_spans (
    occurrence_id INTEGER NOT NULL REFERENCES occurrences(occurrence_id),
    ordinal INTEGER NOT NULL,
    source_block_id TEXT NOT NULL REFERENCES source_blocks(source_block_id),
    source_start INTEGER NOT NULL,
    source_end INTEGER NOT NULL,
    PRIMARY KEY(occurrence_id, ordinal),
    CHECK(source_start < source_end)
) WITHOUT ROWID;
CREATE TABLE match_groups (
    group_id TEXT PRIMARY KEY,
    category TEXT NOT NULL CHECK(category IN ('exact', 'similar')),
    representative_item_id INTEGER NOT NULL REFERENCES match_items(item_id)
);
CREATE TABLE group_members (
    group_id TEXT NOT NULL REFERENCES match_groups(group_id),
    item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    PRIMARY KEY(group_id, item_id),
    UNIQUE(item_id)
) WITHOUT ROWID;
CREATE TABLE evidence_edges (
    edge_id INTEGER PRIMARY KEY,
    left_item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    right_item_id INTEGER NOT NULL REFERENCES match_items(item_id),
    verifier TEXT NOT NULL,
    primary_metric TEXT NOT NULL,
    primary_value REAL NOT NULL,
    threshold REAL NOT NULL,
    score_direction TEXT NOT NULL CHECK(score_direction IN ('lower', 'higher')),
    UNIQUE(left_item_id, right_item_id, verifier),
    CHECK(left_item_id < right_item_id)
);
CREATE TABLE edge_metrics (
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    metric TEXT NOT NULL,
    value REAL NOT NULL,
    PRIMARY KEY(edge_id, metric)
) WITHOUT ROWID;
CREATE TABLE group_evidence (
    group_id TEXT NOT NULL REFERENCES match_groups(group_id),
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    PRIMARY KEY(group_id, edge_id)
) WITHOUT ROWID;
CREATE TABLE alignment_ops (
    edge_id INTEGER NOT NULL REFERENCES evidence_edges(edge_id),
    ordinal INTEGER NOT NULL,
    op TEXT NOT NULL CHECK(op IN ('equal', 'replace', 'insert', 'delete')),
    left_start INTEGER NOT NULL,
    left_end INTEGER NOT NULL,
    right_start INTEGER NOT NULL,
    right_end INTEGER NOT NULL,
    PRIMARY KEY(edge_id, ordinal),
    CHECK(left_start <= left_end),
    CHECK(right_start <= right_end)
) WITHOUT ROWID;
CREATE INDEX source_blocks_by_document
    ON source_blocks(document_id, source_block_index);
CREATE INDEX occurrences_by_item ON occurrences(item_id, document_id);
CREATE INDEX occurrences_by_document ON occurrences(document_id, occurrence_index);
CREATE INDEX occurrence_spans_by_block ON occurrence_spans(source_block_id);
CREATE INDEX groups_by_category ON match_groups(category, group_id);
CREATE INDEX evidence_by_right ON evidence_edges(right_item_id, left_item_id);
"""

_SCHEMA_V5 = _SCHEMA.replace(
    "canonical_string_id INTEGER NOT NULL UNIQUE REFERENCES strings(string_id)",
    """canonical_string_id INTEGER NOT NULL REFERENCES strings(string_id),
    UNIQUE(item_kind, canonical_string_id)""",
)
if _SCHEMA_V5 == _SCHEMA:
    raise RuntimeError("schema v5 identity constraint was not applied")

_SCHEMA_V6 = _SCHEMA_V5 + """
CREATE TABLE preprocessing_run (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    bundle_id TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    profile_version TEXT NOT NULL,
    mdpolish_version TEXT NOT NULL,
    implementation_sha256 TEXT NOT NULL,
    prepare_elapsed_seconds REAL NOT NULL CHECK(prepare_elapsed_seconds >= 0)
);
CREATE TABLE preprocessing_documents (
    document_id TEXT PRIMARY KEY REFERENCES documents(document_id),
    original_sha256 TEXT NOT NULL,
    original_byte_size INTEGER NOT NULL CHECK(original_byte_size >= 0),
    original_codepoint_count INTEGER NOT NULL CHECK(original_codepoint_count >= 0),
    prepared_sha256 TEXT NOT NULL,
    prepared_byte_size INTEGER NOT NULL CHECK(prepared_byte_size >= 0),
    prepared_codepoint_count INTEGER NOT NULL CHECK(prepared_codepoint_count >= 0),
    profile_id TEXT NOT NULL,
    profile_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status = 'success'),
    proposal_count INTEGER NOT NULL CHECK(proposal_count >= 0),
    edit_count INTEGER NOT NULL CHECK(edit_count >= 0)
) WITHOUT ROWID;
CREATE TABLE preprocessing_modifiers (
    position INTEGER PRIMARY KEY,
    modifier_id TEXT NOT NULL UNIQUE,
    modifier_version TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    applicability TEXT NOT NULL,
    proposal_count INTEGER NOT NULL CHECK(proposal_count >= 0),
    edit_count INTEGER NOT NULL CHECK(edit_count >= 0)
);
CREATE TABLE preprocessing_map_segments (
    document_id TEXT NOT NULL REFERENCES preprocessing_documents(document_id),
    ordinal INTEGER NOT NULL,
    prepared_start INTEGER NOT NULL CHECK(prepared_start >= 0),
    prepared_end INTEGER NOT NULL CHECK(prepared_end > prepared_start),
    original_start INTEGER NOT NULL CHECK(original_start >= 0),
    original_end INTEGER NOT NULL CHECK(original_end > original_start),
    content_sha256 TEXT NOT NULL,
    PRIMARY KEY(document_id, ordinal)
) WITHOUT ROWID;
CREATE INDEX preprocessing_segments_by_prepared
    ON preprocessing_map_segments(document_id, prepared_start, prepared_end);
"""


class ResultStorage:
    """Transactional writer for one explicitly selected result schema."""

    def __init__(self, path: Path, *, schema_version: int = SCHEMA_VERSION) -> None:
        if schema_version not in {
            SCHEMA_VERSION,
            HYBRID_SCHEMA_VERSION,
            PREPROCESSING_SCHEMA_VERSION,
        }:
            raise ValueError("ResultStorage only writes schema v4, v5, or v6")
        self.path = path
        self.schema_version = schema_version
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute(f"PRAGMA user_version = {schema_version}")
        schema = {
            SCHEMA_VERSION: _SCHEMA,
            HYBRID_SCHEMA_VERSION: _SCHEMA_V5,
            PREPROCESSING_SCHEMA_VERSION: _SCHEMA_V6,
        }[schema_version]
        self.connection.executescript(schema)
        self._string_ids: dict[str, int] = {}
        self._item_by_canonical: dict[int | tuple[str, int], int] = {}
        self._fingerprints: dict[int, int] = {}
        self._compatibility_errors: list[str] = []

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

    def insert_preprocessing_bundle(self, bundle: Any) -> None:
        """Copy one already validated prepared-bundle identity into schema v6."""
        if self.schema_version != PREPROCESSING_SCHEMA_VERSION:
            raise ResultInvariantError("preprocessing metadata requires schema v6")
        self.connection.execute(
            "INSERT INTO preprocessing_run VALUES (1, ?, ?, ?, ?, ?, ?)",
            (
                bundle.bundle_id,
                bundle.profile_id,
                bundle.profile_version,
                bundle.mdpolish_version,
                bundle.implementation_sha256,
                bundle.prepare_elapsed_seconds,
            ),
        )
        for document in bundle.documents:
            stored = self.connection.execute(
                "SELECT sha256, byte_size, codepoint_count FROM documents WHERE document_id = ?",
                (document.document_id,),
            ).fetchone()
            if stored != (
                document.prepared_sha256,
                document.prepared_byte_size,
                document.prepared_codepoint_count,
            ):
                raise ResultInvariantError(
                    "prepared document identity differs from ingested input"
                )
            self.connection.execute(
                """INSERT INTO preprocessing_documents(
                    document_id, original_sha256, original_byte_size,
                    original_codepoint_count, prepared_sha256, prepared_byte_size,
                    prepared_codepoint_count, profile_id, profile_version, status,
                    proposal_count, edit_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'success', ?, ?)""",
                (
                    document.document_id,
                    document.original_sha256,
                    document.original_byte_size,
                    document.original_codepoint_count,
                    document.prepared_sha256,
                    document.prepared_byte_size,
                    document.prepared_codepoint_count,
                    bundle.profile_id,
                    bundle.profile_version,
                    document.proposal_count,
                    document.edit_count,
                ),
            )
            self.connection.executemany(
                """INSERT INTO preprocessing_map_segments(
                    document_id, ordinal, prepared_start, prepared_end,
                    original_start, original_end, content_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    (
                        document.document_id,
                        ordinal,
                        segment.prepared_start,
                        segment.prepared_end,
                        segment.original_start,
                        segment.original_end,
                        segment.content_sha256,
                    )
                    for ordinal, segment in enumerate(document.source_map.segments)
                ),
            )
        self.connection.executemany(
            """INSERT INTO preprocessing_modifiers(
                position, modifier_id, modifier_version, parameters_json,
                applicability, proposal_count, edit_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                (
                    modifier.position,
                    modifier.modifier_id,
                    modifier.modifier_version,
                    modifier.parameters_json,
                    modifier.applicability,
                    modifier.proposal_count,
                    modifier.edit_count,
                )
                for modifier in bundle.modifiers
            ),
        )

    def intern_string(self, text: str, sha256: str | None = None) -> int:
        known = self._string_ids.get(text)
        if known is not None:
            return known
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        if sha256 is not None and bytes.fromhex(sha256) != digest:
            raise ResultInvariantError("provided string digest is invalid")
        cursor = self.connection.execute(
            """INSERT INTO strings(text, char_length, utf8_length, sha256)
            VALUES (?, ?, ?, ?)""",
            (text, len(text), len(text.encode("utf-8")), digest),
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

    def insert_match_item(
        self,
        *,
        item_kind: str,
        display_text: str,
        canonical_text: str,
    ) -> int:
        display_id = self.intern_string(display_text)
        canonical_id = self.intern_string(canonical_text)
        item_key = self._item_key(item_kind, canonical_id)
        known = self._item_by_canonical.get(item_key)
        if known is not None:
            row = self.connection.execute(
                "SELECT item_kind FROM match_items WHERE item_id = ?", (known,)
            ).fetchone()
            if row is None or str(row[0]) != item_kind:
                raise ResultInvariantError("canonical item kind is inconsistent")
            return known
        cursor = self.connection.execute(
            """INSERT INTO match_items(
                item_kind, display_string_id, canonical_string_id
            ) VALUES (?, ?, ?)""",
            (item_kind, display_id, canonical_id),
        )
        item_id = int(cursor.lastrowid)
        self._item_by_canonical[item_key] = item_id
        return item_id

    def _item_key(self, item_kind: str, canonical_string_id: int) -> int | tuple[str, int]:
        if self.schema_version in {
            HYBRID_SCHEMA_VERSION,
            PREPROCESSING_SCHEMA_VERSION,
        }:
            return (item_kind, canonical_string_id)
        return canonical_string_id

    def insert_item_occurrence(
        self,
        *,
        item_id: int,
        document_id: str,
        occurrence_index: int,
        unit_kind: str,
        source_spans: Sequence[tuple[str, SourceSpan]],
        block_id: str | None = None,
        block_index: int | None = None,
        source_block_id: str | None = None,
        source_unit_index: int | None = None,
    ) -> int:
        if not source_spans:
            raise ResultInvariantError("occurrence requires source provenance")
        cursor = self.connection.execute(
            """INSERT INTO occurrences(
                item_id, document_id, occurrence_index, block_id, block_index,
                source_block_id, source_unit_index, unit_kind
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                item_id,
                document_id,
                occurrence_index,
                block_id,
                block_index,
                source_block_id,
                source_unit_index,
                unit_kind,
            ),
        )
        occurrence_id = int(cursor.lastrowid)
        self.connection.executemany(
            "INSERT INTO occurrence_spans VALUES (?, ?, ?, ?, ?)",
            [
                (occurrence_id, ordinal, span_block_id, span.start, span.end)
                for ordinal, (span_block_id, span) in enumerate(source_spans)
            ],
        )
        return occurrence_id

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
        """Compatibility helper for callers that still construct string ids."""

        item_id = self._ensure_item_for_string_ids(
            display_string_id, canonical_string_id, "structured_unit"
        )
        return self.insert_item_occurrence(
            item_id=item_id,
            document_id=document_id,
            occurrence_index=block_index,
            block_id=block_id,
            block_index=block_index,
            source_block_id=source_block_id,
            source_unit_index=source_unit_index,
            unit_kind=unit_kind,
            source_spans=[(source_block_id, span) for span in source_spans],
        )

    def _ensure_item_for_string_ids(
        self, display_string_id: int, canonical_string_id: int, item_kind: str
    ) -> int:
        item_key = self._item_key(item_kind, canonical_string_id)
        known = self._item_by_canonical.get(item_key)
        if known is not None:
            return known
        cursor = self.connection.execute(
            """INSERT INTO match_items(
                item_kind, display_string_id, canonical_string_id
            ) VALUES (?, ?, ?)""",
            (item_kind, display_string_id, canonical_string_id),
        )
        item_id = int(cursor.lastrowid)
        self._item_by_canonical[item_key] = item_id
        return item_id

    def insert_group(
        self,
        *,
        group_id: str,
        category: str,
        representative_item_id: int,
        member_item_ids: Sequence[int],
        evidence: Sequence[EvidenceRecord] = (),
    ) -> None:
        self.connection.execute(
            "INSERT INTO match_groups VALUES (?, ?, ?)",
            (group_id, category, representative_item_id),
        )
        self.connection.executemany(
            "INSERT INTO group_members VALUES (?, ?)",
            [(group_id, item_id) for item_id in member_item_ids],
        )
        for record in evidence:
            left_id, right_id = sorted((record.left_item_id, record.right_item_id))
            cursor = self.connection.execute(
                """INSERT INTO evidence_edges(
                    left_item_id, right_item_id, verifier, primary_metric,
                    primary_value, threshold, score_direction
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    left_id,
                    right_id,
                    record.verifier,
                    record.primary_metric,
                    record.primary_value,
                    record.threshold,
                    record.score_direction,
                ),
            )
            edge_id = int(cursor.lastrowid)
            metrics = dict(record.metrics)
            metrics.setdefault(record.primary_metric, record.primary_value)
            self.connection.executemany(
                "INSERT INTO edge_metrics VALUES (?, ?, ?)",
                [(edge_id, metric, value) for metric, value in sorted(metrics.items())],
            )
            self.connection.execute(
                "INSERT INTO group_evidence VALUES (?, ?)", (group_id, edge_id)
            )
            self.connection.executemany(
                """INSERT INTO alignment_ops(
                    edge_id, ordinal, op, left_start, left_end,
                    right_start, right_end
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        edge_id,
                        ordinal,
                        op.op,
                        op.left_start,
                        op.left_end,
                        op.right_start,
                        op.right_end,
                    )
                    for ordinal, op in enumerate(record.alignment_ops)
                ],
            )

    def insert_exact_group(
        self,
        group_id: str,
        canonical_string_id: int,
        occurrence_ids: Sequence[int] | None = None,
    ) -> None:
        item_id = self._item_by_canonical.get(canonical_string_id, canonical_string_id)
        if occurrence_ids is not None:
            actual = {
                int(row[0])
                for row in self.connection.execute(
                    "SELECT occurrence_id FROM occurrences WHERE item_id = ?", (item_id,)
                )
            }
            if set(occurrence_ids) != actual:
                self._compatibility_errors.append(
                    "exact group contains unrelated occurrence"
                )
        self.insert_group(
            group_id=group_id,
            category="exact",
            representative_item_id=item_id,
            member_item_ids=(item_id,),
        )

    def insert_fingerprint(self, canonical_string_id: int, fingerprint: int) -> None:
        item_id = self._item_by_canonical.get(canonical_string_id)
        if item_id is None:
            item_id = self._ensure_item_for_string_ids(
                canonical_string_id, canonical_string_id, "structured_unit"
            )
        self._fingerprints[item_id] = fingerprint

    def insert_similar_group(
        self,
        *,
        group_id: str,
        representative_string_id: int,
        member_string_ids: Sequence[int],
        evidence_edges: Sequence[EvidenceEdge],
        threshold: int,
    ) -> None:
        representative = self._item_by_canonical.get(
            representative_string_id, representative_string_id
        )
        members = tuple(
            self._item_by_canonical.get(value, value) for value in member_string_ids
        )
        records = []
        for edge in evidence_edges:
            left = self._item_by_canonical.get(edge.left_string_id, edge.left_string_id)
            right = self._item_by_canonical.get(edge.right_string_id, edge.right_string_id)
            records.append(
                EvidenceRecord(
                    left_item_id=left,
                    right_item_id=right,
                    verifier="simhash-v1",
                    primary_metric="simhash_hamming",
                    primary_value=float(edge.distance),
                    threshold=float(threshold),
                    score_direction="lower",
                )
            )
        self.insert_group(
            group_id=group_id,
            category="similar",
            representative_item_id=representative,
            member_item_ids=members,
            evidence=records,
        )

    def commit(self) -> None:
        self.connection.commit()

    def prune_ungrouped_items(self) -> int:
        """Remove calculation-only items before the normative result is validated."""

        item_ids = [
            int(row[0])
            for row in self.connection.execute(
                """SELECT item_id FROM match_items i WHERE NOT EXISTS (
                    SELECT 1 FROM group_members m WHERE m.item_id = i.item_id
                )"""
            )
        ]
        if not item_ids:
            return 0
        placeholders = ",".join("?" for _ in item_ids)
        occurrence_ids = [
            int(row[0])
            for row in self.connection.execute(
                f"SELECT occurrence_id FROM occurrences WHERE item_id IN ({placeholders})",
                item_ids,
            )
        ]
        if occurrence_ids:
            occurrence_placeholders = ",".join("?" for _ in occurrence_ids)
            self.connection.execute(
                f"DELETE FROM occurrence_spans WHERE occurrence_id IN ({occurrence_placeholders})",
                occurrence_ids,
            )
        self.connection.execute(
            f"DELETE FROM occurrences WHERE item_id IN ({placeholders})", item_ids
        )
        self.connection.execute(
            f"DELETE FROM match_items WHERE item_id IN ({placeholders})", item_ids
        )
        return len(item_ids)

    def validate_common(self) -> None:
        self.connection.commit()
        if self._compatibility_errors:
            raise ResultInvariantError(self._compatibility_errors[0])
        if self.connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ResultInvariantError("SQLite integrity_check failed")
        if self.connection.execute("PRAGMA foreign_key_check").fetchall():
            raise ResultInvariantError("SQLite foreign key check failed")

        for text, char_length, utf8_length, digest in self.connection.execute(
            "SELECT text, char_length, utf8_length, sha256 FROM strings"
        ):
            if (
                int(char_length) != len(text)
                or int(utf8_length) != len(text.encode("utf-8"))
                or bytes(digest) != hashlib.sha256(text.encode("utf-8")).digest()
            ):
                raise ResultInvariantError("string metadata is invalid")

        invalid_blocks = self.connection.execute(
            """SELECT COUNT(*) FROM source_blocks sb
            JOIN documents d ON d.document_id = sb.document_id
            JOIN strings raw ON raw.string_id = sb.raw_markdown_string_id
            WHERE sb.source_start < 0 OR sb.source_end > d.codepoint_count
               OR raw.char_length != sb.source_end - sb.source_start"""
        ).fetchone()[0]
        if invalid_blocks:
            raise ResultInvariantError("source block is invalid")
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
        overlapping_source_blocks = self.connection.execute(
            """SELECT COUNT(*) FROM source_blocks current
            JOIN source_blocks previous
              ON previous.document_id = current.document_id
             AND previous.source_block_index = current.source_block_index - 1
            WHERE previous.source_end > current.source_start"""
        ).fetchone()[0]
        if malformed_source_sequences or overlapping_source_blocks:
            raise ResultInvariantError("source block sequence is invalid")

        invalid_spans = self.connection.execute(
            """SELECT COUNT(*) FROM occurrence_spans sp
            JOIN occurrences o ON o.occurrence_id = sp.occurrence_id
            JOIN source_blocks sb ON sb.source_block_id = sp.source_block_id
            WHERE sb.document_id != o.document_id
               OR sp.source_start < sb.source_start OR sp.source_end > sb.source_end
               OR EXISTS (
                    SELECT 1 FROM occurrence_spans previous
                    WHERE previous.occurrence_id = sp.occurrence_id
                      AND previous.ordinal = sp.ordinal - 1
                      AND previous.source_end > sp.source_start
               )"""
        ).fetchone()[0]
        missing_spans = self.connection.execute(
            """SELECT COUNT(*) FROM occurrences o WHERE NOT EXISTS (
                SELECT 1 FROM occurrence_spans sp
                WHERE sp.occurrence_id = o.occurrence_id
            )"""
        ).fetchone()[0]
        malformed_span_sequences = self.connection.execute(
            """SELECT COUNT(*) FROM (
                SELECT occurrence_id, COUNT(*) AS span_count,
                       MIN(ordinal) AS first_ordinal, MAX(ordinal) AS last_ordinal
                FROM occurrence_spans GROUP BY occurrence_id
            ) spans
            WHERE spans.first_ordinal != 0
               OR spans.last_ordinal != spans.span_count - 1"""
        ).fetchone()[0]
        if invalid_spans or missing_spans or malformed_span_sequences:
            raise ResultInvariantError("source span is invalid")

        invalid_occurrence_sources = self.connection.execute(
            """SELECT COUNT(*) FROM occurrences o
            JOIN match_items i ON i.item_id = o.item_id
            LEFT JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
            WHERE o.occurrence_index < 0
               OR o.block_index < 0
               OR o.source_unit_index < 0
               OR (i.item_kind = 'structured_unit' AND (
                    o.unit_kind NOT IN ('prose', 'table_row')
                    OR o.block_id IS NULL OR o.block_index IS NULL
                    OR o.source_block_id IS NULL OR o.source_unit_index IS NULL
               ))
               OR (i.item_kind = 'aligned_region'
                   AND o.unit_kind != 'aligned_region')
               OR (o.source_block_id IS NOT NULL AND (
                      sb.document_id != o.document_id
                      OR (o.unit_kind = 'prose' AND o.source_unit_index != 0)
                  ))"""
        ).fetchone()[0]
        if invalid_occurrence_sources:
            raise ResultInvariantError("occurrence source relation is invalid")

        invalid_exact = self.connection.execute(
            """SELECT COUNT(*) FROM match_groups g
            WHERE g.category = 'exact' AND (
                (SELECT COUNT(*) FROM group_members m WHERE m.group_id = g.group_id) != 1
                OR (SELECT COUNT(DISTINCT o.document_id)
                    FROM group_members m JOIN occurrences o ON o.item_id = m.item_id
                    WHERE m.group_id = g.group_id) < 2
            )"""
        ).fetchone()[0]
        if invalid_exact:
            raise ResultInvariantError("exact group does not span two documents")

        missing_exact = self.connection.execute(
            """SELECT COUNT(*) FROM match_items i
            WHERE (SELECT COUNT(DISTINCT o.document_id) FROM occurrences o
                   WHERE o.item_id = i.item_id) >= 2
              AND NOT EXISTS (
                  SELECT 1 FROM group_members m JOIN match_groups g
                    ON g.group_id = m.group_id
                  WHERE m.item_id = i.item_id AND g.category = 'exact'
              )"""
        ).fetchone()[0]
        if missing_exact:
            raise ResultInvariantError("cross-document canonical text lacks exact group")

        invalid_representative = self.connection.execute(
            """SELECT COUNT(*) FROM match_groups g WHERE NOT EXISTS (
                SELECT 1 FROM group_members m
                WHERE m.group_id = g.group_id
                  AND m.item_id = g.representative_item_id
            )"""
        ).fetchone()[0]
        if invalid_representative:
            raise ResultInvariantError("representative is not a group member")

        ungrouped_items = self.connection.execute(
            """SELECT COUNT(*) FROM match_items i WHERE NOT EXISTS (
                SELECT 1 FROM group_members m WHERE m.item_id = i.item_id
            )"""
        ).fetchone()[0]
        if ungrouped_items:
            raise ResultInvariantError("match item does not belong to a group")

        invalid_similar = self.connection.execute(
            """SELECT COUNT(*) FROM match_groups g WHERE g.category = 'similar' AND (
                (SELECT COUNT(*) FROM group_members m WHERE m.group_id = g.group_id) < 2
                OR (SELECT COUNT(*) FROM group_evidence ge
                    WHERE ge.group_id = g.group_id)
                   != (SELECT COUNT(*) - 1 FROM group_members m
                       WHERE m.group_id = g.group_id)
                OR EXISTS (
                    SELECT 1 FROM group_members m
                    WHERE m.group_id = g.group_id
                      AND m.item_id != g.representative_item_id
                      AND NOT EXISTS (
                          SELECT 1 FROM group_evidence ge
                          JOIN evidence_edges e ON e.edge_id = ge.edge_id
                          WHERE ge.group_id = g.group_id
                            AND ((e.left_item_id = g.representative_item_id
                                  AND e.right_item_id = m.item_id)
                              OR (e.right_item_id = g.representative_item_id
                                  AND e.left_item_id = m.item_id))
                      )
                )
            )"""
        ).fetchone()[0]
        if invalid_similar:
            raise ResultInvariantError("similar member lacks representative evidence")

        malformed_evidence = self.connection.execute(
            """SELECT COUNT(*) FROM evidence_edges e
            WHERE (e.score_direction = 'lower' AND e.primary_value > e.threshold)
               OR (e.score_direction = 'higher' AND e.primary_value < e.threshold)
               OR NOT EXISTS (
                    SELECT 1 FROM occurrences lo JOIN occurrences ro
                      ON lo.document_id != ro.document_id
                    WHERE lo.item_id = e.left_item_id
                      AND ro.item_id = e.right_item_id
               )
               OR NOT EXISTS (
                    SELECT 1 FROM edge_metrics em
                    WHERE em.edge_id = e.edge_id
                      AND em.metric = e.primary_metric
                      AND em.value = e.primary_value
               )"""
        ).fetchone()[0]
        orphan_evidence = self.connection.execute(
            """SELECT COUNT(*) FROM evidence_edges e WHERE NOT EXISTS (
                SELECT 1 FROM group_evidence ge WHERE ge.edge_id = e.edge_id
            )"""
        ).fetchone()[0]
        if malformed_evidence or orphan_evidence:
            raise ResultInvariantError("similar evidence is malformed")

        if self.schema_version == PREPROCESSING_SCHEMA_VERSION:
            self._validate_preprocessing()

        if self.schema_version == HYBRID_SCHEMA_VERSION:
            mixed_groups = self.connection.execute(
                """SELECT COUNT(*) FROM match_groups g WHERE (
                    SELECT COUNT(DISTINCT i.item_kind)
                    FROM group_members m
                    JOIN match_items i ON i.item_id = m.item_id
                    WHERE m.group_id = g.group_id
                ) != 1"""
            ).fetchone()[0]
            mixed_edges = self.connection.execute(
                """SELECT COUNT(*) FROM evidence_edges e
                JOIN match_items li ON li.item_id = e.left_item_id
                JOIN match_items ri ON ri.item_id = e.right_item_id
                WHERE li.item_kind != ri.item_kind"""
            ).fetchone()[0]
            invalid_structured_sources = self.connection.execute(
                """SELECT COUNT(*) FROM occurrences o
                JOIN match_items i ON i.item_id = o.item_id
                JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
                WHERE i.item_kind = 'structured_unit'
                  AND (o.unit_kind != 'table_row'
                    OR sb.block_kind NOT IN (
                        'html_table', 'html_table_recovered', 'pipe_table'
                    ))"""
            ).fetchone()[0]
            invalid_aligned_sources = self.connection.execute(
                """SELECT COUNT(*) FROM occurrence_spans sp
                JOIN occurrences o ON o.occurrence_id = sp.occurrence_id
                JOIN match_items i ON i.item_id = o.item_id
                JOIN source_blocks sb ON sb.source_block_id = sp.source_block_id
                WHERE i.item_kind = 'aligned_region' AND sb.block_kind != 'prose'"""
            ).fetchone()[0]
            if (
                mixed_groups
                or mixed_edges
                or invalid_structured_sources
                or invalid_aligned_sources
            ):
                raise ResultInvariantError("hybrid item boundary is invalid")

    def _validate_preprocessing(self) -> None:
        if self.connection.execute("SELECT COUNT(*) FROM preprocessing_run").fetchone() != (1,):
            raise ResultInvariantError("schema v6 requires one preprocessing identity")
        run = self.connection.execute(
            """SELECT bundle_id, profile_id, profile_version, mdpolish_version,
                      implementation_sha256, prepare_elapsed_seconds
               FROM preprocessing_run"""
        ).fetchone()
        if (
            run is None
            or len(str(run[0])) != 64
            or str(run[1]) != "govdoc-v1"
            or str(run[2]) != "1.0.0"
            or str(run[3]) != "0.7.0"
            or len(str(run[4])) != 64
            or float(run[5]) < 0
        ):
            raise ResultInvariantError("preprocessing identity is invalid")
        invalid_documents = self.connection.execute(
            """SELECT COUNT(*) FROM documents d
               LEFT JOIN preprocessing_documents p ON p.document_id = d.document_id
               WHERE p.document_id IS NULL
                  OR length(p.original_sha256) != 64
                  OR length(p.prepared_sha256) != 64
                  OR p.prepared_sha256 != d.sha256
                  OR p.prepared_byte_size != d.byte_size
                  OR p.prepared_codepoint_count != d.codepoint_count
                  OR p.profile_id != ? OR p.profile_version != ?
                  OR p.status != 'success'""",
            (run[1], run[2]),
        ).fetchone()[0]
        extra_documents = self.connection.execute(
            """SELECT COUNT(*) FROM preprocessing_documents p
               LEFT JOIN documents d ON d.document_id = p.document_id
               WHERE d.document_id IS NULL"""
        ).fetchone()[0]
        if invalid_documents or extra_documents:
            raise ResultInvariantError("preprocessing document identity is invalid")
        malformed_segments = self.connection.execute(
            """SELECT COUNT(*) FROM preprocessing_map_segments s
               JOIN preprocessing_documents d ON d.document_id = s.document_id
               WHERE s.prepared_end - s.prepared_start != s.original_end - s.original_start
                  OR s.original_end > d.original_codepoint_count
                  OR length(s.content_sha256) != 64
                  OR EXISTS (
                      SELECT 1 FROM preprocessing_map_segments previous
                      WHERE previous.document_id = s.document_id
                        AND previous.ordinal = s.ordinal - 1
                        AND (previous.prepared_end != s.prepared_start
                          OR previous.original_end > s.original_start)
                  )"""
        ).fetchone()[0]
        invalid_coverage = self.connection.execute(
            """SELECT COUNT(*) FROM preprocessing_documents d WHERE
                 (d.prepared_codepoint_count = 0 AND EXISTS (
                    SELECT 1 FROM preprocessing_map_segments s
                    WHERE s.document_id = d.document_id
                 ))
                 OR (d.prepared_codepoint_count > 0 AND (
                    (SELECT COUNT(*) FROM preprocessing_map_segments s
                     WHERE s.document_id = d.document_id) = 0
                    OR (SELECT MIN(s.prepared_start) FROM preprocessing_map_segments s
                        WHERE s.document_id = d.document_id) != 0
                    OR (SELECT MAX(s.prepared_end) FROM preprocessing_map_segments s
                        WHERE s.document_id = d.document_id) != d.prepared_codepoint_count
                    OR (SELECT SUM(s.prepared_end - s.prepared_start)
                        FROM preprocessing_map_segments s
                        WHERE s.document_id = d.document_id) != d.prepared_codepoint_count
                    OR (SELECT MIN(s.ordinal) FROM preprocessing_map_segments s
                        WHERE s.document_id = d.document_id) != 0
                    OR (SELECT MAX(s.ordinal) + 1 FROM preprocessing_map_segments s
                        WHERE s.document_id = d.document_id) !=
                       (SELECT COUNT(*) FROM preprocessing_map_segments s
                        WHERE s.document_id = d.document_id)
                 ))"""
        ).fetchone()[0]
        invalid_modifiers = self.connection.execute(
            """SELECT COUNT(*) FROM preprocessing_modifiers m
               WHERE m.position < 0 OR NOT json_valid(m.parameters_json)
                  OR m.applicability = ''
                  OR length(m.modifier_id) = 0 OR length(m.modifier_version) = 0
                  OR EXISTS (
                      SELECT 1 FROM preprocessing_modifiers previous
                      WHERE previous.position = m.position - 1
                        AND previous.position + 1 != m.position
                  )"""
        ).fetchone()[0]
        modifier_bounds = self.connection.execute(
            """SELECT COUNT(*), MIN(position), MAX(position)
               FROM preprocessing_modifiers"""
        ).fetchone()
        if (
            malformed_segments
            or invalid_coverage
            or invalid_modifiers
            or modifier_bounds != (9, 0, 8)
        ):
            raise ResultInvariantError("preprocessing provenance is invalid")

    def validate_structured_simhash(self) -> None:
        from govdoc_compare.validation import validate_structured_simhash

        validate_structured_simhash(
            self.connection, compatibility_fingerprints=self._fingerprints
        )

    def validate_local_reuse(self) -> None:
        from govdoc_compare.validation import validate_local_reuse

        validate_local_reuse(self.connection)

    def validate(self) -> None:
        self.validate_common()
        if self.schema_version == HYBRID_SCHEMA_VERSION:
            from govdoc_compare.validation import validate_hybrid_table_prose

            validate_hybrid_table_prose(self.connection)
            return
        verifiers = {
            str(row[0]) for row in self.connection.execute(
                "SELECT DISTINCT verifier FROM evidence_edges"
            )
        }
        if verifiers <= {"simhash-v1"}:
            self.validate_structured_simhash()
        elif verifiers <= {"banded-local-edit-v1"}:
            self.validate_local_reuse()
        else:
            raise ResultInvariantError("result mixes algorithm verifiers")

    def compact_and_close(self) -> None:
        """Publish a compact main database without deleted-page slack."""

        self.connection.commit()
        self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.connection.execute("PRAGMA journal_mode = DELETE")
        self.connection.execute("VACUUM")
        self.connection.close()

    def close(self) -> None:
        self.connection.close()


class ResultReader:
    """Read-only bounded access to an explicitly selected v4/v5/v6 result."""

    def __init__(self, path: Path, *, schema_version: int = SCHEMA_VERSION) -> None:
        if schema_version not in {
            SCHEMA_VERSION,
            HYBRID_SCHEMA_VERSION,
            PREPROCESSING_SCHEMA_VERSION,
        }:
            raise ValueError("ResultReader only reads schema v4, v5, or v6")
        self.path = path
        self.schema_version = schema_version
        self.connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row
        version = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
        if version != schema_version:
            self.connection.close()
            raise ValueError(f"ResultReader expected schema v{schema_version}")

    def close(self) -> None:
        self.connection.close()

    def counts(self) -> dict[str, int]:
        direct = {
            table: int(self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in ("documents", "strings", "source_blocks", "match_items", "occurrences", "evidence_edges")
        }
        direct["exact_groups"] = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM match_groups WHERE category = 'exact'"
            ).fetchone()[0]
        )
        direct["similar_groups"] = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM match_groups WHERE category = 'similar'"
            ).fetchone()[0]
        )
        return direct

    def fetch_group_page(
        self, category: str, *, page: int = 1, page_size: int = 100
    ) -> dict[str, Any]:
        if category not in {"exact", "similar"}:
            raise ValueError("category must be exact or similar")
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("page must be positive and page_size must be between 1 and 100")
        total = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM match_groups WHERE category = ?", (category,)
            ).fetchone()[0]
        )
        offset = (page - 1) * page_size
        rows = self.connection.execute(
            """SELECT g.group_id, g.representative_item_id,
                      ri.item_kind,
                      substr(s.text, 1, ?) AS text_preview,
                      s.char_length,
                      COUNT(DISTINCT o.document_id) AS document_count,
                      COUNT(DISTINCT m.item_id) AS member_count,
                      COUNT(DISTINCT o.occurrence_id) AS occurrence_count,
                      MAX(e.primary_value) AS max_primary_value,
                      MIN(e.primary_metric) AS primary_metric,
                      MIN(e.score_direction) AS score_direction
            FROM match_groups g
            JOIN group_members m ON m.group_id = g.group_id
            JOIN match_items i ON i.item_id = m.item_id
            JOIN occurrences o ON o.item_id = i.item_id
            JOIN match_items ri ON ri.item_id = g.representative_item_id
            JOIN strings s ON s.string_id = ri.canonical_string_id
            LEFT JOIN group_evidence ge ON ge.group_id = g.group_id
            LEFT JOIN evidence_edges e ON e.edge_id = ge.edge_id
            WHERE g.category = ?
            GROUP BY g.group_id
            ORDER BY document_count DESC, s.char_length DESC,
                     max_primary_value ASC, g.group_id
            LIMIT ? OFFSET ?""",
            (VIEW_PREVIEW_CHARS, category, page_size, offset),
        ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            if category == "exact":
                item["canonical_string_id"] = item["representative_item_id"]
            else:
                item["representative_string_id"] = item["representative_item_id"]
                item["representative_preview"] = item["text_preview"]
                item["max_distance"] = item["max_primary_value"]
            items.append(item)
        remaining = max(total - offset - len(items), 0)
        return {
            "category": category,
            "page": page,
            "page_size": page_size,
            "total": total,
            "remaining": remaining,
            "has_more": remaining > 0,
            "items": items,
        }

    def fetch_group_detail(self, category: str, group_id: str) -> dict[str, Any]:
        row = self.connection.execute(
            """SELECT g.group_id, g.category, g.representative_item_id,
                      s.text, s.char_length
            FROM match_groups g
            JOIN match_items i ON i.item_id = g.representative_item_id
            JOIN strings s ON s.string_id = i.canonical_string_id
            WHERE g.group_id = ? AND g.category = ?""",
            (group_id, category),
        ).fetchone()
        if row is None:
            raise KeyError(group_id)
        members = self._fetch_members(group_id, int(row["representative_item_id"]))
        occurrences = [
            occurrence
            for member in members
            for occurrence in member["occurrences"]
        ]
        if category == "exact":
            return {
                "group_id": group_id,
                "category": category,
                "item_kind": str(members[0]["item_kind"]),
                "canonical_string_id": int(row["representative_item_id"]),
                "text": str(row["text"]),
                "char_length": int(row["char_length"]),
                "occurrences": occurrences,
            }
        edges = self._fetch_evidence(group_id)
        evidence_by_member: dict[int, dict[str, Any]] = {}
        representative = int(row["representative_item_id"])
        for edge in edges:
            other = (
                edge["right_item_id"]
                if edge["left_item_id"] == representative
                else edge["left_item_id"]
            )
            evidence_by_member[int(other)] = edge
        for member in members:
            member["is_representative"] = member["item_id"] == representative
            member["evidence"] = evidence_by_member.get(member["item_id"])
        return {
            "group_id": group_id,
            "category": category,
            "representative_item_id": representative,
            "representative_string_id": representative,
            "representative_text": str(row["text"]),
            "char_length": int(row["char_length"]),
            "members": members,
            "occurrences": occurrences,
            "evidence_edges": edges,
        }

    def _fetch_members(self, group_id: str, representative: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """SELECT i.item_id, i.item_kind, s.text, s.char_length
            FROM group_members m JOIN match_items i ON i.item_id = m.item_id
            JOIN strings s ON s.string_id = i.canonical_string_id
            WHERE m.group_id = ?
            ORDER BY i.item_id != ?, i.item_id""",
            (group_id, representative),
        ).fetchall()
        return [
            {
                **dict(row),
                "canonical_string_id": int(row["item_id"]),
                "occurrences": self._fetch_occurrences(int(row["item_id"])),
            }
            for row in rows
        ]

    def _fetch_occurrences(self, item_id: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """SELECT o.occurrence_id, o.document_id, o.occurrence_index,
                      o.block_id, o.block_index, o.source_block_id,
                      o.source_unit_index, o.unit_kind,
                      sb.source_block_index, sb.block_kind
            FROM occurrences o
            LEFT JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
            WHERE o.item_id = ?
            ORDER BY o.document_id, o.occurrence_index""",
            (item_id,),
        ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            spans = [
                dict(span)
                for span in self.connection.execute(
                    """SELECT source_block_id, source_start AS start, source_end AS end
                    FROM occurrence_spans WHERE occurrence_id = ? ORDER BY ordinal""",
                    (row["occurrence_id"],),
                ).fetchall()
            ]
            if self.schema_version == PREPROCESSING_SCHEMA_VERSION:
                item["source_spans"] = [
                    prepared_source_span(
                        self.connection,
                        document_id=str(row["document_id"]),
                        source_block_id=str(span["source_block_id"]),
                        prepared_start=int(span["start"]),
                        prepared_end=int(span["end"]),
                    )
                    for span in spans
                ]
            else:
                item["source_spans"] = spans
            items.append(item)
        return items

    def _fetch_evidence(self, group_id: str) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """SELECT e.* FROM group_evidence ge
            JOIN evidence_edges e ON e.edge_id = ge.edge_id
            WHERE ge.group_id = ? ORDER BY e.edge_id""",
            (group_id,),
        ).fetchall()
        result = []
        for row in rows:
            edge = dict(row)
            edge["distance"] = edge["primary_value"]
            edge["left_string_id"] = edge["left_item_id"]
            edge["right_string_id"] = edge["right_item_id"]
            edge["metric"] = edge["primary_metric"]
            edge["metric_label"] = metric_label(str(edge["primary_metric"]))
            edge["metrics"] = {
                str(metric): float(value)
                for metric, value in self.connection.execute(
                    "SELECT metric, value FROM edge_metrics WHERE edge_id = ?",
                    (row["edge_id"],),
                )
            }
            edge["alignment_ops"] = [
                dict(op)
                for op in self.connection.execute(
                    """SELECT op, left_start, left_end, right_start, right_end
                    FROM alignment_ops WHERE edge_id = ? ORDER BY ordinal""",
                    (row["edge_id"],),
                ).fetchall()
            ]
            edge["evidence_type"] = (
                "alignment_evidence"
                if edge["alignment_ops"]
                else "score_evidence"
            )
            result.append(edge)
        return result


def metric_label(metric: str) -> str:
    """Return the reviewed display label for a persisted metric name."""

    return _METRIC_LABELS.get(metric, "证据指标")


def prepared_source_span(
    connection: sqlite3.Connection,
    *,
    document_id: str,
    source_block_id: str | None,
    prepared_start: int,
    prepared_end: int,
) -> dict[str, Any]:
    """Return an explicitly named prepared span and its original projection."""
    if not 0 <= prepared_start < prepared_end:
        raise ResultInvariantError("prepared source span is invalid")
    rows = connection.execute(
        """SELECT prepared_start, prepared_end, original_start, original_end
           FROM preprocessing_map_segments
           WHERE document_id = ? AND prepared_end > ? AND prepared_start < ?
           ORDER BY ordinal""",
        (document_id, prepared_start, prepared_end),
    ).fetchall()
    projected: list[dict[str, int]] = []
    covered = 0
    for segment_start, segment_end, original_start, _ in rows:
        overlap_start = max(prepared_start, int(segment_start))
        overlap_end = min(prepared_end, int(segment_end))
        if overlap_start >= overlap_end:
            continue
        mapped_start = int(original_start) + overlap_start - int(segment_start)
        mapped_end = mapped_start + overlap_end - overlap_start
        if projected and projected[-1]["end"] == mapped_start:
            projected[-1]["end"] = mapped_end
        else:
            projected.append({"start": mapped_start, "end": mapped_end})
        covered += overlap_end - overlap_start
    if covered != prepared_end - prepared_start:
        raise ResultInvariantError("prepared source span lacks original provenance")
    return {
        **({"source_block_id": source_block_id} if source_block_id is not None else {}),
        "coordinate_space": "prepared",
        "prepared_start": prepared_start,
        "prepared_end": prepared_end,
        "original_spans": projected,
    }


def alignment_record(
    *,
    left_item_id: int,
    right_item_id: int,
    edit_ratio: float,
    threshold: float,
    edit_count: int,
    aligned_chars: int,
    ops: Sequence[AlignmentOp],
) -> EvidenceRecord:
    """Build the normative evidence shape used by local-reuse."""

    left_chars = ops[-1].left_end if ops else 0
    right_chars = ops[-1].right_end if ops else 0
    equal_chars = sum(
        operation.left_end - operation.left_start
        for operation in ops
        if operation.op == "equal"
    )
    coverage = equal_chars / max(left_chars, right_chars, 1)
    return EvidenceRecord(
        left_item_id=left_item_id,
        right_item_id=right_item_id,
        verifier="banded-local-edit-v1",
        primary_metric="edit_ratio",
        primary_value=edit_ratio,
        threshold=threshold,
        score_direction="lower",
        metrics=(
            ("edit_count", float(edit_count)),
            ("aligned_chars", float(aligned_chars)),
            ("left_chars", float(left_chars)),
            ("right_chars", float(right_chars)),
            ("equal_chars", float(equal_chars)),
            ("coverage", coverage),
        ),
        alignment_ops=tuple(ops),
    )
