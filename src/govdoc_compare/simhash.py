"""Bit-compatible 64-bit SimHash for Unicode character bigrams."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from functools import lru_cache
import hashlib
import struct
from typing import Any


def token_hash(token: str) -> int:
    """Hash one bigram exactly as the legacy implementation does."""

    digest = hashlib.md5(token.encode("utf-8")).digest()
    return struct.unpack("<Q", digest[:8])[0]


class TokenHashCache:
    """A run-local bounded LRU cache for bigram hashes."""

    def __init__(self, max_size: int) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be positive")
        self.max_size = max_size
        self._cached: Callable[[str], int] = lru_cache(maxsize=max_size)(token_hash)

    def __call__(self, token: str) -> int:
        return self._cached(token)

    def info(self) -> dict[str, int]:
        cache_info: Any = self._cached.cache_info()  # type: ignore[attr-defined]
        return {
            "hits": int(cache_info.hits),
            "misses": int(cache_info.misses),
            "max_size": int(cache_info.maxsize),
            "current_size": int(cache_info.currsize),
        }


def compute_simhash(text: str, hasher: Callable[[str], int] = token_hash) -> int:
    """Compute an optimized fingerprint with legacy-identical bits."""

    if len(text) < 2:
        return 0

    token_counts = Counter(text[index : index + 2] for index in range(len(text) - 1))
    total_token_count = sum(token_counts.values())
    weights = [-total_token_count] * 64
    for token, count in token_counts.items():
        hashed = hasher(token)
        while hashed:
            lowest_bit = hashed & -hashed
            bit = lowest_bit.bit_length() - 1
            weights[bit] += 2 * count
            hashed ^= lowest_bit

    fingerprint = 0
    for bit, weight in enumerate(weights):
        if weight > 0:
            fingerprint |= 1 << bit
    return fingerprint


def compute_simhash_reference(text: str) -> int:
    """Direct translation used only as a correctness oracle."""

    if len(text) < 2:
        return 0
    weights = [0] * 64
    for index in range(len(text) - 1):
        hashed = token_hash(text[index : index + 2])
        for bit in range(64):
            weights[bit] += 1 if hashed & (1 << bit) else -1

    fingerprint = 0
    for bit, weight in enumerate(weights):
        if weight > 0:
            fingerprint |= 1 << bit
    return fingerprint


def hamming_distance(left: int, right: int) -> int:
    """Return the number of differing bits in two 64-bit fingerprints."""

    return (left ^ right).bit_count()


def fingerprint_to_blob(fingerprint: int) -> bytes:
    """Encode a fingerprint as an unsigned big-endian 8-byte value."""

    if not 0 <= fingerprint < 1 << 64:
        raise ValueError("fingerprint must fit in 64 bits")
    return fingerprint.to_bytes(8, "big")


def fingerprint_from_blob(blob: bytes) -> int:
    """Decode the canonical SQLite representation."""

    if len(blob) != 8:
        raise ValueError("fingerprint blob must contain 8 bytes")
    return int.from_bytes(blob, "big")
