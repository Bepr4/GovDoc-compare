"""Direct read queries for the explicitly supported result schemas."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import sqlite3
from typing import Any

from govdoc_compare.storage import (
    SUPPORTED_SCHEMA_VERSIONS,
    VIEW_PREVIEW_CHARS,
    ResultReader,
    metric_label,
)


class ViewerQueryError(ValueError):
    """A query is invalid or the result violates viewer expectations."""


_PAGE_SIZES = {20, 50, 100}
_CONTEXT_PREVIEW_CHARS = 4_000


class ViewerQueries:
    """Read a completed supported result without writing it."""

    def __init__(self, database_path: Path) -> None:
        if database_path.is_symlink() or not database_path.is_file():
            raise ViewerQueryError("result database does not exist")
        self.database_path = database_path.resolve(strict=True)
        self.connection = sqlite3.connect(
            f"{self.database_path.as_uri()}?mode=ro&immutable=1",
            uri=True,
        )
        self.connection.row_factory = sqlite3.Row
        version = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
        if version not in SUPPORTED_SCHEMA_VERSIONS:
            self.connection.close()
            raise ViewerQueryError(f"unsupported result schema: {version}")
        self.schema_version = version

    def close(self) -> None:
        self.connection.close()

    def counts(self) -> dict[str, int]:
        if self.schema_version in {4, 5}:
            reader = ResultReader(
                self.database_path, schema_version=self.schema_version
            )
            try:
                return reader.counts()
            finally:
                reader.close()
        tables = [
            "documents",
            "strings",
            "occurrences",
            "exact_groups",
            "similar_groups",
            "evidence_edges",
        ]
        if self.schema_version >= 2:
            tables.insert(2, "source_blocks")
        return {
            table: int(
                self.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
            for table in tables
        }

    def fetch_group_page(
        self,
        category: str,
        *,
        page: int = 1,
        page_size: int = 50,
        min_length: int = 0,
        min_documents: int = 2,
        sort: str = "default",
    ) -> dict[str, Any]:
        if category not in {"exact", "similar"}:
            raise ViewerQueryError("invalid category")
        if page < 1 or page_size not in _PAGE_SIZES:
            raise ViewerQueryError("invalid group page")
        if min_length < 0 or min_documents < 2:
            raise ViewerQueryError("invalid group filter")
        allowed_sorts = {
            "exact": {"default", "length_asc", "length_desc"},
            "similar": {
                "default",
                "length_asc",
                "length_desc",
                "distance_asc",
                "distance_desc",
            },
        }
        if sort not in allowed_sorts[category]:
            raise ViewerQueryError("invalid group sort")
        offset = (page - 1) * page_size
        if self.schema_version in {4, 5}:
            rows, total = self._fetch_v4_page(
                category, page_size, offset, min_length, min_documents, sort
            )
        else:
            rows, total = (
                self._fetch_exact_page(page_size, offset, min_length, min_documents, sort)
                if category == "exact"
                else self._fetch_similar_page(
                    page_size, offset, min_length, min_documents, sort
                )
            )
        items = [dict(row) for row in rows]
        return {
            "category": category,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": offset + len(items) < total,
            "items": items,
        }

    def fetch_group_detail(self, category: str, group_id: str) -> dict[str, Any]:
        if self.schema_version in {4, 5}:
            reader = ResultReader(
                self.database_path, schema_version=self.schema_version
            )
            try:
                return reader.fetch_group_detail(category, group_id)
            finally:
                reader.close()
        if category == "exact":
            return self._fetch_exact_detail(group_id)
        if category == "similar":
            return self._fetch_similar_detail(group_id)
        raise ViewerQueryError("invalid category")

    def fetch_context(
        self,
        document_id: str,
        block_index: int,
        *,
        radius: int = 2,
        expanded_block: int | None = None,
        occurrence_id: int | None = None,
    ) -> dict[str, Any]:
        if block_index < 0 or not 0 <= radius <= 5:
            raise ViewerQueryError("invalid context range")
        start = max(block_index - radius, 0)
        end = block_index + radius
        if expanded_block is not None and not start <= expanded_block <= end:
            raise ViewerQueryError("expanded block is outside context")
        if self.schema_version in {4, 5} and occurrence_id is not None:
            if occurrence_id <= 0:
                raise ViewerQueryError("invalid occurrence id")
            target_rows = self.connection.execute(
                """SELECT DISTINCT sb.source_block_index
                FROM occurrences o
                JOIN occurrence_spans sp ON sp.occurrence_id = o.occurrence_id
                JOIN source_blocks sb ON sb.source_block_id = sp.source_block_id
                WHERE o.occurrence_id = ? AND o.document_id = ?
                ORDER BY sb.source_block_index""",
                (occurrence_id, document_id),
            ).fetchall()
            if not target_rows:
                raise KeyError("context occurrence does not exist")
            target_indexes = {int(row[0]) for row in target_rows}
            start = max(min(target_indexes) - radius, 0)
            end = max(target_indexes) + radius
            if end - start + 1 > 100:
                raise ViewerQueryError("cross-block context exceeds viewer budget")
            if expanded_block is not None and not start <= expanded_block <= end:
                raise ViewerQueryError("expanded block is outside context")
            return self._fetch_structured_context(
                document_id,
                target_indexes,
                start=start,
                end=end,
                radius=radius,
                expanded_block=expanded_block,
            )
        if self.schema_version >= 2:
            return self._fetch_v2_context(
                document_id,
                block_index,
                radius=radius,
                expanded_block=expanded_block,
            )
        target = self.connection.execute(
            "SELECT 1 FROM occurrences WHERE document_id = ? AND block_index = ?",
            (document_id, block_index),
        ).fetchone()
        if target is None:
            raise KeyError("context target does not exist")
        rows = self.connection.execute(
            """SELECT o.occurrence_id, o.block_id, o.document_id, o.block_index,
                      s.char_length,
                      CASE WHEN o.block_index = ? THEN s.text
                           ELSE substr(s.text, 1, ?) END AS text
               FROM occurrences o
               JOIN strings s ON s.string_id = o.display_string_id
               WHERE o.document_id = ? AND o.block_index BETWEEN ? AND ?
               ORDER BY o.block_index""",
            (
                expanded_block if expanded_block is not None else -1,
                _CONTEXT_PREVIEW_CHARS,
                document_id,
                start,
                end,
            ),
        ).fetchall()
        items = self._with_spans(rows)
        for item in items:
            item["is_target"] = int(item["block_index"]) == block_index
            item["truncated"] = int(item["char_length"]) > len(str(item["text"]))
        return {
            "document_id": document_id,
            "target_block_index": block_index,
            "radius": radius,
            "blocks": items,
        }

    def _fetch_v2_context(
        self,
        document_id: str,
        source_block_index: int,
        *,
        radius: int,
        expanded_block: int | None,
    ) -> dict[str, Any]:
        start = max(source_block_index - radius, 0)
        end = source_block_index + radius
        target = self.connection.execute(
            """SELECT 1 FROM source_blocks
               WHERE document_id = ? AND source_block_index = ?""",
            (document_id, source_block_index),
        ).fetchone()
        if target is None:
            raise KeyError("context target does not exist")
        return self._fetch_structured_context(
            document_id,
            {source_block_index},
            start=start,
            end=end,
            radius=radius,
            expanded_block=expanded_block,
        )

    def _fetch_structured_context(
        self,
        document_id: str,
        target_indexes: set[int],
        *,
        start: int,
        end: int,
        radius: int,
        expanded_block: int | None,
    ) -> dict[str, Any]:
        rows = self.connection.execute(
            """SELECT sb.source_block_id, sb.document_id,
                      sb.source_block_index AS block_index, sb.block_kind,
                      sb.source_start, sb.source_end, raw.char_length,
                      CASE WHEN sb.source_block_index = ? THEN raw.text
                           ELSE substr(raw.text, 1, ?) END AS text
               FROM source_blocks sb
               JOIN strings raw ON raw.string_id = sb.raw_markdown_string_id
               WHERE sb.document_id = ? AND sb.source_block_index BETWEEN ? AND ?
               ORDER BY sb.source_block_index""",
            (
                expanded_block if expanded_block is not None else -1,
                _CONTEXT_PREVIEW_CHARS,
                document_id,
                start,
                end,
            ),
        ).fetchall()
        items = [dict(row) for row in rows]
        for item in items:
            item["source_spans"] = [
                {
                    "start": int(item.pop("source_start")),
                    "end": int(item.pop("source_end")),
                }
            ]
            item["is_target"] = int(item["block_index"]) in target_indexes
            item["truncated"] = int(item["char_length"]) > len(str(item["text"]))
        return {
            "document_id": document_id,
            "target_block_index": min(target_indexes),
            "target_block_indexes": sorted(target_indexes),
            "radius": radius,
            "blocks": items,
        }

    def _fetch_exact_page(
        self,
        limit: int,
        offset: int,
        min_length: int,
        min_documents: int,
        sort: str,
    ) -> tuple[Sequence[sqlite3.Row], int]:
        order = {
            "default": "document_count DESC, char_length DESC, eg.group_id",
            "length_asc": "char_length ASC, eg.group_id",
            "length_desc": "char_length DESC, eg.group_id",
        }[sort]
        base = """SELECT eg.group_id, substr(s.text, 1, ?) AS text_preview,
                         s.char_length,
                         COUNT(DISTINCT o.document_id) AS document_count,
                         COUNT(*) AS occurrence_count
                  FROM exact_groups eg
                  JOIN strings s ON s.string_id = eg.canonical_string_id
                  JOIN exact_group_occurrences ego ON ego.group_id = eg.group_id
                  JOIN occurrences o ON o.occurrence_id = ego.occurrence_id
                  WHERE s.char_length >= ?
                  GROUP BY eg.group_id
                  HAVING COUNT(DISTINCT o.document_id) >= ?"""
        parameters = (VIEW_PREVIEW_CHARS, min_length, min_documents)
        total = int(
            self.connection.execute(
                f"SELECT COUNT(*) FROM ({base})", parameters
            ).fetchone()[0]
        )
        rows = self.connection.execute(
            f"{base} ORDER BY {order} LIMIT ? OFFSET ?",
            (*parameters, limit, offset),
        ).fetchall()
        return rows, total

    def _fetch_v4_page(
        self,
        category: str,
        limit: int,
        offset: int,
        min_length: int,
        min_documents: int,
        sort: str,
    ) -> tuple[Sequence[sqlite3.Row], int]:
        value_name = "max_primary_value"
        order = {
            "default": f"document_count DESC, char_length DESC, {value_name} ASC, g.group_id",
            "length_asc": "char_length ASC, g.group_id",
            "length_desc": "char_length DESC, g.group_id",
            "distance_asc": f"{value_name} ASC, g.group_id",
            "distance_desc": f"{value_name} DESC, g.group_id",
        }[sort]
        base = """SELECT g.group_id,
                         representative.item_kind,
                         substr(s.text, 1, ?) AS text_preview,
                         substr(s.text, 1, ?) AS representative_preview,
                         s.char_length,
                         COUNT(DISTINCT o.document_id) AS document_count,
                         COUNT(DISTINCT m.item_id) AS member_count,
                         COUNT(DISTINCT o.occurrence_id) AS occurrence_count,
                         CASE WHEN MIN(e.score_direction) = 'higher'
                              THEN MIN(e.primary_value)
                              ELSE MAX(e.primary_value) END AS max_primary_value,
                         CASE WHEN MIN(e.score_direction) = 'higher'
                              THEN MIN(e.primary_value)
                              ELSE MAX(e.primary_value) END AS max_distance,
                         MIN(e.primary_metric) AS primary_metric,
                         MIN(e.score_direction) AS score_direction
                  FROM match_groups g
                  JOIN group_members m ON m.group_id = g.group_id
                  JOIN occurrences o ON o.item_id = m.item_id
                  JOIN match_items representative
                    ON representative.item_id = g.representative_item_id
                  JOIN strings s ON s.string_id = representative.canonical_string_id
                  LEFT JOIN group_evidence ge ON ge.group_id = g.group_id
                  LEFT JOIN evidence_edges e ON e.edge_id = ge.edge_id
                  WHERE g.category = ? AND s.char_length >= ?
                  GROUP BY g.group_id
                  HAVING COUNT(DISTINCT o.document_id) >= ?"""
        parameters = (
            VIEW_PREVIEW_CHARS,
            VIEW_PREVIEW_CHARS,
            category,
            min_length,
            min_documents,
        )
        total = int(
            self.connection.execute(
                f"SELECT COUNT(*) FROM ({base})", parameters
            ).fetchone()[0]
        )
        rows = self.connection.execute(
            f"{base} ORDER BY {order} LIMIT ? OFFSET ?",
            (*parameters, limit, offset),
        ).fetchall()
        return rows, total

    def _fetch_similar_page(
        self,
        limit: int,
        offset: int,
        min_length: int,
        min_documents: int,
        sort: str,
    ) -> tuple[Sequence[sqlite3.Row], int]:
        order = {
            "default": "document_count DESC, char_length DESC, max_distance ASC, sg.group_id",
            "length_asc": "char_length ASC, sg.group_id",
            "length_desc": "char_length DESC, sg.group_id",
            "distance_asc": "max_distance ASC, sg.group_id",
            "distance_desc": "max_distance DESC, sg.group_id",
        }[sort]
        base = """SELECT sg.group_id,
                         substr(s.text, 1, ?) AS representative_preview,
                         s.char_length,
                         COUNT(DISTINCT o.document_id) AS document_count,
                         COUNT(DISTINCT m.canonical_string_id) AS member_count,
                         COUNT(DISTINCT o.occurrence_id) AS occurrence_count,
                         (SELECT MAX(e.distance)
                            FROM similar_group_evidence ge
                            JOIN evidence_edges e ON e.edge_id = ge.edge_id
                           WHERE ge.group_id = sg.group_id) AS max_distance
                  FROM similar_groups sg
                  JOIN strings s ON s.string_id = sg.representative_string_id
                  JOIN similar_group_members m ON m.group_id = sg.group_id
                  JOIN occurrences o ON o.canonical_string_id = m.canonical_string_id
                  WHERE s.char_length >= ?
                  GROUP BY sg.group_id
                  HAVING COUNT(DISTINCT o.document_id) >= ?"""
        parameters = (VIEW_PREVIEW_CHARS, min_length, min_documents)
        total = int(
            self.connection.execute(
                f"SELECT COUNT(*) FROM ({base})", parameters
            ).fetchone()[0]
        )
        rows = self.connection.execute(
            f"{base} ORDER BY {order} LIMIT ? OFFSET ?",
            (*parameters, limit, offset),
        ).fetchall()
        return rows, total

    def _fetch_exact_detail(self, group_id: str) -> dict[str, Any]:
        row = self.connection.execute(
            """SELECT eg.group_id, eg.canonical_string_id, s.text, s.char_length
               FROM exact_groups eg
               JOIN strings s ON s.string_id = eg.canonical_string_id
               WHERE eg.group_id = ?""",
            (group_id,),
        ).fetchone()
        if row is None:
            raise KeyError(group_id)
        source_columns, source_join = self._occurrence_source_sql()
        occurrences = self.connection.execute(
            f"""SELECT o.occurrence_id, o.block_id, o.document_id, o.block_index
                       {source_columns}
               FROM exact_group_occurrences ego
               JOIN occurrences o ON o.occurrence_id = ego.occurrence_id
               {source_join}
               WHERE ego.group_id = ?
               ORDER BY o.document_id, o.block_index, o.occurrence_id""",
            (group_id,),
        ).fetchall()
        return {
            "category": "exact",
            **dict(row),
            "occurrences": self._with_spans(occurrences),
        }

    def _fetch_similar_detail(self, group_id: str) -> dict[str, Any]:
        row = self.connection.execute(
            """SELECT sg.group_id, sg.representative_string_id,
                      s.text AS representative_text, s.char_length
               FROM similar_groups sg
               JOIN strings s ON s.string_id = sg.representative_string_id
               WHERE sg.group_id = ?""",
            (group_id,),
        ).fetchone()
        if row is None:
            raise KeyError(group_id)
        representative_id = int(row["representative_string_id"])
        member_rows = self.connection.execute(
            """SELECT m.canonical_string_id, s.text, s.char_length
               FROM similar_group_members m
               JOIN strings s ON s.string_id = m.canonical_string_id
               WHERE m.group_id = ?
               ORDER BY CASE WHEN m.canonical_string_id = ? THEN 0 ELSE 1 END,
                        m.canonical_string_id""",
            (group_id, representative_id),
        ).fetchall()
        source_columns, source_join = self._occurrence_source_sql()
        occurrence_rows = self.connection.execute(
            f"""SELECT o.occurrence_id, o.block_id, o.document_id, o.block_index,
                      o.canonical_string_id {source_columns}
               FROM similar_group_members m
               JOIN occurrences o ON o.canonical_string_id = m.canonical_string_id
               {source_join}
               WHERE m.group_id = ?
               ORDER BY o.canonical_string_id, o.document_id, o.block_index,
                        o.occurrence_id""",
            (group_id,),
        ).fetchall()
        occurrences = self._with_spans(occurrence_rows)
        by_member: dict[int, list[dict[str, Any]]] = {}
        for occurrence in occurrences:
            by_member.setdefault(int(occurrence["canonical_string_id"]), []).append(
                occurrence
            )
        edge_rows = self.connection.execute(
            """SELECT e.left_string_id, e.right_string_id, e.metric,
                      e.distance, e.threshold
               FROM similar_group_evidence ge
               JOIN evidence_edges e ON e.edge_id = ge.edge_id
               WHERE ge.group_id = ?
               ORDER BY e.left_string_id, e.right_string_id""",
            (group_id,),
        ).fetchall()
        evidence_by_member: dict[int, dict[str, Any]] = {}
        for edge_row in edge_rows:
            edge = dict(edge_row)
            edge.update(
                {
                    "evidence_type": "score_evidence",
                    "verifier": "simhash-v1",
                    "primary_metric": edge["metric"],
                    "metric_label": metric_label(str(edge["metric"])),
                    "primary_value": edge["distance"],
                    "score_direction": "lower",
                    "metrics": {edge["metric"]: edge["distance"]},
                    "alignment_ops": [],
                }
            )
            left = int(edge["left_string_id"])
            right = int(edge["right_string_id"])
            if left == representative_id:
                member_id = right
            elif right == representative_id:
                member_id = left
            else:
                raise ViewerQueryError("group evidence is not representative-centered")
            if member_id in evidence_by_member:
                raise ViewerQueryError(
                    "group member has duplicate representative evidence"
                )
            evidence_by_member[member_id] = edge
        members: list[dict[str, Any]] = []
        for member_row in member_rows:
            member = dict(member_row)
            member_id = int(member["canonical_string_id"])
            is_representative = member_id == representative_id
            evidence = None if is_representative else evidence_by_member.get(member_id)
            if not is_representative and evidence is None:
                raise ViewerQueryError("group member lacks representative evidence")
            member["is_representative"] = is_representative
            member["evidence"] = evidence
            member["occurrences"] = by_member.get(member_id, [])
            if not member["occurrences"]:
                raise ViewerQueryError("group member lacks occurrence")
            members.append(member)
        if not members or not bool(members[0]["is_representative"]):
            raise ViewerQueryError("representative is not a group member")
        if len(evidence_by_member) != len(members) - 1:
            raise ViewerQueryError("group evidence count is inconsistent")
        return {"category": "similar", **dict(row), "members": members}

    def _occurrence_source_sql(self) -> tuple[str, str]:
        if self.schema_version == 1:
            return "", ""
        return (
            ", o.source_block_id, sb.source_block_index, "
            "o.source_unit_index, o.unit_kind, sb.block_kind",
            "JOIN source_blocks sb ON sb.source_block_id = o.source_block_id",
        )

    def _with_spans(self, occurrences: Sequence[sqlite3.Row]) -> list[dict[str, Any]]:
        items = [dict(row) for row in occurrences]
        if not items:
            return items
        occurrence_ids = [int(item["occurrence_id"]) for item in items]
        spans: dict[int, list[dict[str, int]]] = {
            occurrence_id: [] for occurrence_id in occurrence_ids
        }
        for offset in range(0, len(occurrence_ids), 500):
            chunk = occurrence_ids[offset : offset + 500]
            placeholders = ",".join("?" for _ in chunk)
            span_rows = self.connection.execute(
                f"""SELECT occurrence_id, source_start, source_end
                    FROM occurrence_spans
                    WHERE occurrence_id IN ({placeholders})
                    ORDER BY occurrence_id, ordinal""",
                chunk,
            ).fetchall()
            for span in span_rows:
                spans[int(span["occurrence_id"])].append(
                    {
                        "start": int(span["source_start"]),
                        "end": int(span["source_end"]),
                    }
                )
        for item in items:
            item["source_spans"] = spans[int(item["occurrence_id"])]
        return items
