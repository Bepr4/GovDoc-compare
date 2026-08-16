"""Deterministic 64-bit rolling hashes and robust winnowing."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass


_MASK_64 = (1 << 64) - 1
_BASE = 1_000_003


@dataclass(frozen=True)
class Fingerprint:
    value: int
    offset: int


def rolling_hashes(
    text: str,
    kgram_chars: int,
    *,
    check_deadline: Callable[[], None] | None = None,
) -> tuple[int, ...]:
    if kgram_chars < 1:
        raise ValueError("kgram_chars must be positive")
    if len(text) < kgram_chars:
        return ()
    power = pow(_BASE, kgram_chars - 1, 1 << 64)
    value = 0
    for char in text[:kgram_chars]:
        value = ((value * _BASE) + ord(char) + 1) & _MASK_64
    result = [value]
    for offset in range(kgram_chars, len(text)):
        outgoing = ord(text[offset - kgram_chars]) + 1
        incoming = ord(text[offset]) + 1
        value = (value - outgoing * power) & _MASK_64
        value = ((value * _BASE) + incoming) & _MASK_64
        result.append(value)
        if check_deadline is not None and offset % 10_000 == 0:
            check_deadline()
    return tuple(result)


def fingerprint_text(
    text: str,
    *,
    kgram_chars: int,
    window_hashes: int,
    check_deadline: Callable[[], None] | None = None,
) -> tuple[Fingerprint, ...]:
    """Select the right-most minimum in every rolling window, once per position."""

    hashes = rolling_hashes(
        text, kgram_chars, check_deadline=check_deadline
    )
    if not hashes:
        return ()
    if len(hashes) < window_hashes:
        return ()
    window = window_hashes
    minima: deque[int] = deque()
    selected: list[Fingerprint] = []
    last_offset = -1
    for index, value in enumerate(hashes):
        while minima and hashes[minima[-1]] >= value:
            minima.pop()
        minima.append(index)
        first_allowed = index - window + 1
        while minima and minima[0] < first_allowed:
            minima.popleft()
        if index + 1 >= window:
            offset = minima[0]
            if offset != last_offset:
                selected.append(Fingerprint(hashes[offset], offset))
                last_offset = offset
        if check_deadline is not None and index % 10_000 == 0:
            check_deadline()
    return tuple(selected)
