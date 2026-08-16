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
    previous: dict[int, int] = {}
    trace: dict[tuple[int, int], str] = {}
    best_score = 0
    best_cell = (0, 0)
    pending_cells = 0
    for i in range(1, len(left) + 1):
        current: dict[int, int] = {}
        center = i + expected_diagonal
        start = max(1, center - band_chars)
        end = min(len(right), center + band_chars)
        for j in range(start, end + 1):
            pending_cells += 1
            diagonal = previous.get(j - 1, 0) + (2 if left[i - 1] == right[j - 1] else -1)
            delete = previous.get(j, 0) - 1
            insert = current.get(j - 1, 0) - 1
            choices = ((diagonal, "diag"), (delete, "delete"), (insert, "insert"), (0, "stop"))
            score, operation = max(choices, key=lambda value: (value[0], -_priority(value[1])))
            current[j] = score
            if score > 0:
                trace[(i, j)] = operation
            if score > best_score or (score == best_score and score > 0 and (i, j) < best_cell):
                best_score = score
                best_cell = (i, j)
        previous = current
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
        operation = trace.get((i, j), "stop")
        if operation == "stop":
            break
        if operation == "diag":
            op = "equal" if left[i - 1] == right[j - 1] else "replace"
            steps.append((op, i - 1, i, j - 1, j))
            i -= 1
            j -= 1
        elif operation == "delete":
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


def _priority(operation: str) -> int:
    return {"diag": 0, "delete": 1, "insert": 2, "stop": 3}[operation]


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
