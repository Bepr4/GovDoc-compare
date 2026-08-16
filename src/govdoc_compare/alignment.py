"""Deterministic banded local edit alignment with normative edit operations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from govdoc_compare.models import AlignmentOp


@dataclass(frozen=True)
class AlignmentResult:
    left_start: int
    left_end: int
    right_start: int
    right_end: int
    edit_count: int
    edit_ratio: float
    ops: tuple[AlignmentOp, ...]


def align_local(
    left: str,
    right: str,
    *,
    band_chars: int,
    expected_diagonal: int = 0,
    check_deadline: Callable[[], None] | None = None,
    on_cells: Callable[[int], None] | None = None,
) -> AlignmentResult | None:
    """Return the best positive Smith-Waterman path inside an edit band."""

    if not left or not right or band_chars <= 0:
        return None
    diagonal_operation = 1
    delete_operation = 2
    insert_operation = 3
    previous_start = 0
    previous_scores: list[int] = []
    trace_starts = [0]
    trace_rows = [bytearray()]
    best_score = 0
    best_cell = (0, 0)
    pending_cells = 0
    for i in range(1, len(left) + 1):
        center = i + expected_diagonal
        start = max(1, center - band_chars)
        end = min(len(right), center + band_chars)
        width = max(0, end - start + 1)
        current_scores = [0] * width
        current_trace = bytearray(width)
        pending_cells += width
        previous_width = len(previous_scores)
        diagonal_index = start - 1 - previous_start
        left_char = left[i - 1]
        for column in range(width):
            j = start + column
            diagonal_base = (
                previous_scores[diagonal_index]
                if 0 <= diagonal_index < previous_width
                else 0
            )
            delete_index = diagonal_index + 1
            delete_base = (
                previous_scores[delete_index]
                if 0 <= delete_index < previous_width
                else 0
            )
            diagonal = diagonal_base + (2 if left_char == right[j - 1] else -1)
            delete = delete_base - 1
            insert = current_scores[column - 1] - 1 if column else -1
            score = diagonal
            operation = diagonal_operation
            if delete > score:
                score = delete
                operation = delete_operation
            if insert > score:
                score = insert
                operation = insert_operation
            if score <= 0:
                score = 0
                operation = 0
            current_scores[column] = score
            if score > 0:
                current_trace[column] = operation
            if score > best_score or (score == best_score and score > 0 and (i, j) < best_cell):
                best_score = score
                best_cell = (i, j)
            diagonal_index += 1
        previous_start = start
        previous_scores = current_scores
        trace_starts.append(start)
        trace_rows.append(current_trace)
        if i % 64 == 0:
            if on_cells is not None and pending_cells:
                on_cells(pending_cells)
            pending_cells = 0
            if check_deadline is not None:
                check_deadline()
    if on_cells is not None and pending_cells:
        on_cells(pending_cells)
    if check_deadline is not None:
        check_deadline()
    if best_score <= 0:
        return None

    i, j = best_cell
    end_i, end_j = i, j
    steps: list[tuple[str, int, int, int, int]] = []
    trace_steps = 0
    while i > 0 and j >= 0:
        row_start = trace_starts[i]
        column = j - row_start
        row = trace_rows[i]
        operation = row[column] if 0 <= column < len(row) else 0
        if operation == 0:
            break
        if operation == diagonal_operation:
            op = "equal" if left[i - 1] == right[j - 1] else "replace"
            steps.append((op, i - 1, i, j - 1, j))
            i -= 1
            j -= 1
        elif operation == delete_operation:
            steps.append(("delete", i - 1, i, j, j))
            i -= 1
        else:
            steps.append(("insert", i, i, j - 1, j))
            j -= 1
        trace_steps += 1
        if check_deadline is not None and trace_steps % 10_000 == 0:
            check_deadline()
    start_i, start_j = i, j
    steps.reverse()
    relative = [
        (op, ls - start_i, le - start_i, rs - start_j, re - start_j)
        for op, ls, le, rs, re in steps
    ]
    ops = _coalesce(relative)
    edits = sum(
        max(op.left_end - op.left_start, op.right_end - op.right_start)
        for op in ops
        if op.op != "equal"
    )
    aligned = max(end_i - start_i, end_j - start_j, 1)
    return AlignmentResult(
        left_start=start_i,
        left_end=end_i,
        right_start=start_j,
        right_end=end_j,
        edit_count=edits,
        edit_ratio=edits / aligned,
        ops=ops,
    )


def _coalesce(
    steps: list[tuple[str, int, int, int, int]],
) -> tuple[AlignmentOp, ...]:
    result: list[AlignmentOp] = []
    for op, left_start, left_end, right_start, right_end in steps:
        if (
            result
            and result[-1].op == op
            and result[-1].left_end == left_start
            and result[-1].right_end == right_start
        ):
            previous = result[-1]
            result[-1] = AlignmentOp(
                op,
                previous.left_start,
                left_end,
                previous.right_start,
                right_end,
            )
        else:
            result.append(AlignmentOp(op, left_start, left_end, right_start, right_end))
    return tuple(result)
