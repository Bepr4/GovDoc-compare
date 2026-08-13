"""Temporary disk-backed storage for the complete verified edge graph."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import sqlite3

from govdoc_compare.config import EDGE_BATCH_SIZE
from govdoc_compare.errors import BudgetExceededError, ResultInvariantError
from govdoc_compare.models import EvidenceEdge


class EdgeSpool:
    """Batch verified edges into an indexed temporary SQLite database."""

    def __init__(
        self,
        path: Path,
        *,
        max_bytes: int,
        batch_size: int = EDGE_BATCH_SIZE,
        check_deadline: Callable[[], None] | None = None,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        self.path = path
        self.max_bytes = max_bytes
        self.batch_size = batch_size
        self.check_deadline = check_deadline
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA journal_mode = DELETE")
        self.connection.executescript(
            """
            CREATE TABLE edges (
                left_string_id INTEGER NOT NULL,
                right_string_id INTEGER NOT NULL,
                distance INTEGER NOT NULL,
                PRIMARY KEY(left_string_id, right_string_id),
                CHECK(left_string_id < right_string_id)
            );
            CREATE INDEX edges_by_right ON edges(right_string_id, left_string_id);
            """
        )
        self._buffer: list[tuple[int, int, int]] = []
        self.edge_count = 0
        self.peak_bytes = self._current_bytes()

    def add(self, edge: EvidenceEdge) -> None:
        if edge.left_string_id >= edge.right_string_id:
            raise ResultInvariantError("edge endpoints are not in canonical order")
        self._buffer.append((edge.left_string_id, edge.right_string_id, edge.distance))
        if len(self._buffer) >= self.batch_size:
            self.flush()

    def flush(self) -> None:
        if not self._buffer:
            return
        try:
            self.connection.executemany(
                "INSERT INTO edges VALUES (?, ?, ?)", self._buffer
            )
        except sqlite3.IntegrityError as exc:
            raise ResultInvariantError("duplicate or invalid temporary edge") from exc
        self.connection.commit()
        self.edge_count += len(self._buffer)
        self._buffer.clear()
        current_bytes = self._current_bytes()
        self.peak_bytes = max(self.peak_bytes, current_bytes)
        if current_bytes > self.max_bytes:
            raise BudgetExceededError("edge spool byte budget exceeded")
        if self.check_deadline is not None:
            self.check_deadline()

    def iter_edges(self) -> Iterator[EvidenceEdge]:
        self.flush()
        cursor = self.connection.execute(
            "SELECT left_string_id, right_string_id, distance FROM edges ORDER BY left_string_id, right_string_id"
        )
        for left_string_id, right_string_id, distance in cursor:
            yield EvidenceEdge(int(left_string_id), int(right_string_id), int(distance))

    def vertices(self) -> set[int]:
        vertices: set[int] = set()
        for edge in self.iter_edges():
            vertices.add(edge.left_string_id)
            vertices.add(edge.right_string_id)
        return vertices

    def neighbors(self, string_id: int) -> list[int]:
        self.flush()
        rows = self.connection.execute(
            """SELECT right_string_id FROM edges WHERE left_string_id = ?
            UNION ALL
            SELECT left_string_id FROM edges WHERE right_string_id = ?""",
            (string_id, string_id),
        ).fetchall()
        return [int(row[0]) for row in rows]

    def get_edge(self, first_string_id: int, second_string_id: int) -> EvidenceEdge:
        self.flush()
        left, right = sorted((first_string_id, second_string_id))
        row = self.connection.execute(
            "SELECT distance FROM edges WHERE left_string_id = ? AND right_string_id = ?",
            (left, right),
        ).fetchone()
        if row is None:
            raise ResultInvariantError("representative edge is missing from the spool")
        return EvidenceEdge(left, right, int(row[0]))

    def _current_bytes(self) -> int:
        total = 0
        for suffix in ("", "-journal", "-wal", "-shm"):
            candidate = Path(f"{self.path}{suffix}")
            if candidate.exists():
                total += candidate.stat().st_size
        return total

    def close(self) -> None:
        self.connection.close()
