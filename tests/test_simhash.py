from __future__ import annotations

import random

from govdoc_compare.simhash import (
    TokenHashCache,
    compute_simhash,
    compute_simhash_reference,
    fingerprint_from_blob,
    fingerprint_to_blob,
)


def test_optimized_simhash_matches_direct_reference() -> None:
    generator = random.Random(20260813)
    alphabet = "abc中文🙂空 格\n"
    cache = TokenHashCache(32)

    for _ in range(1_000):
        text = "".join(
            generator.choice(alphabet) for _ in range(generator.randrange(100))
        )
        assert compute_simhash(text, cache) == compute_simhash_reference(text)

    info = cache.info()
    assert info["current_size"] <= 32
    assert info["misses"] > 32


def test_short_text_and_high_bit_blob_round_trip() -> None:
    assert compute_simhash("") == 0
    assert compute_simhash("a") == 0

    fingerprint = (1 << 63) | 17
    blob = fingerprint_to_blob(fingerprint)
    assert len(blob) == 8
    assert fingerprint_from_blob(blob) == fingerprint
