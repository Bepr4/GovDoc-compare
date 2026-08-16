"""Position-aware seed chaining and bounded alignment for local text reuse."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import heapq
from itertools import combinations

from govdoc_compare.alignment import AlignmentResult, align_local
from govdoc_compare.config import LocalReuseConfig
from govdoc_compare.errors import BudgetExceededError
from govdoc_compare.local_stream import LocalStream
from govdoc_compare.models import AlignmentOp
from govdoc_compare.winnowing import Fingerprint, fingerprint_text


@dataclass(frozen=True)
class Anchor:
    document_id: str
    stream_index: int
    selected_index: int
    offset: int
    value: int


@dataclass(frozen=True)
class SeedPair:
    left: Anchor
    right: Anchor


@dataclass(frozen=True)
class ReuseRegion:
    left_stream: int
    right_stream: int
    left_start: int
    left_end: int
    right_start: int
    right_end: int
    left_text: str
    right_text: str
    edit_count: int
    edit_ratio: float
    ops: tuple[AlignmentOp, ...]


@dataclass(frozen=True)
class LocalReuseStats:
    selected_fingerprints: int
    seed_pair_upper_bound: int
    context_seed_pair_upper_bound: int
    common_seed_keys: int
    common_seed_occurrences: int
    common_seed_extensions: int
    seed_pairs_emitted: int
    alignment_candidates: int
    accepted_regions: int
    dominated_regions: int
    overlapping_regions: int


@dataclass
class _Chain:
    pairs: list[SeedPair]

    @property
    def last(self) -> SeedPair:
        return self.pairs[-1]


def find_reuse_regions(
    streams: Sequence[LocalStream],
    config: LocalReuseConfig,
    *,
    check_deadline: Callable[[], None] | None = None,
) -> tuple[tuple[ReuseRegion, ...], LocalReuseStats]:
    """Generate bounded seed pairs, chain by position, and verify local regions."""

    callback = check_deadline or (lambda: None)
    fingerprints = [
        fingerprint_text(
            stream.text,
            kgram_chars=config.kgram_chars,
            window_hashes=config.window_hashes,
        )
        for stream in streams
    ]
    seed_pairs, seed_stats, common_anchors = _pair_seeds(
        streams, fingerprints, config, callback
    )
    common_index = _index_common_anchors(common_anchors)
    grouped: dict[tuple[int, int], list[SeedPair]] = defaultdict(list)
    for pair in seed_pairs:
        grouped[(pair.left.stream_index, pair.right.stream_index)].append(pair)

    candidates: set[tuple[int, int, int, int, int, int, int]] = set()
    common_extensions = 0
    for stream_pair in sorted(grouped):
        left_stream, right_stream = stream_pair
        for original_chain in _chain_pairs(
            grouped[stream_pair], config, callback
        ):
            chain, extension_count = _extend_with_common_seeds(
                original_chain,
                left_stream,
                right_stream,
                common_index,
                config,
                callback,
            )
            common_extensions += extension_count
            if len(seed_pairs) + common_extensions > config.max_seed_pairs:
                raise BudgetExceededError("seed pair budget exceeded")
            first = chain.pairs[0]
            last = chain.pairs[-1]
            if (
                last.left.offset + config.kgram_chars - first.left.offset
                < config.min_match_chars
                and len(chain.pairs) < 2
            ):
                continue
            left = streams[left_stream]
            right = streams[right_stream]
            left_start = max(0, first.left.offset - config.max_seed_gap_chars)
            right_start = max(0, first.right.offset - config.max_seed_gap_chars)
            left_end = min(
                len(left.text),
                last.left.offset + config.kgram_chars + config.max_seed_gap_chars,
            )
            right_end = min(
                len(right.text),
                last.right.offset + config.kgram_chars + config.max_seed_gap_chars,
            )
            diagonal = (first.right.offset - right_start) - (
                first.left.offset - left_start
            )
            candidates.add(
                (
                    left_stream,
                    right_stream,
                    left_start,
                    left_end,
                    right_start,
                    right_end,
                    diagonal,
                )
            )
            if len(candidates) > config.max_alignment_candidates:
                raise BudgetExceededError("alignment candidate budget exceeded")
    ordered_candidates = sorted(candidates)

    accepted: list[ReuseRegion] = []
    for index, candidate in enumerate(ordered_candidates):
        left_index, right_index, ls, le, rs, re, diagonal = candidate
        left_stream = streams[left_index]
        right_stream = streams[right_index]
        alignment = align_local(
            left_stream.text[ls:le],
            right_stream.text[rs:re],
            band_chars=config.alignment_band_chars,
            expected_diagonal=diagonal,
        )
        if alignment is None:
            continue
        region = _to_region(left_index, right_index, ls, rs, left_stream, right_stream, alignment)
        if (
            min(len(region.left_text), len(region.right_text))
            >= config.min_match_chars
            and region.edit_ratio <= config.max_edit_ratio
        ):
            accepted.append(region)
        if index % 100 == 0:
            callback()

    deduplicated, dominated = _remove_dominated(accepted)
    stats = LocalReuseStats(
        selected_fingerprints=sum(len(values) for values in fingerprints),
        seed_pair_upper_bound=seed_stats[0],
        context_seed_pair_upper_bound=seed_stats[1],
        common_seed_keys=seed_stats[2],
        common_seed_occurrences=seed_stats[3],
        common_seed_extensions=common_extensions,
        seed_pairs_emitted=len(seed_pairs) + common_extensions,
        alignment_candidates=len(ordered_candidates),
        accepted_regions=len(deduplicated),
        dominated_regions=dominated,
        overlapping_regions=_count_overlapping_regions(deduplicated),
    )
    return tuple(deduplicated), stats


def _pair_seeds(
    streams: Sequence[LocalStream],
    fingerprints: Sequence[Sequence[Fingerprint]],
    config: LocalReuseConfig,
    check_deadline: Callable[[], None],
) -> tuple[list[SeedPair], tuple[int, int, int, int], frozenset[Anchor]]:
    postings: dict[int, list[Anchor]] = defaultdict(list)
    for stream_index, values in enumerate(fingerprints):
        stream = streams[stream_index]
        for selected_index, fingerprint in enumerate(values):
            postings[fingerprint.value].append(
                Anchor(
                    stream.document_id,
                    stream_index,
                    selected_index,
                    fingerprint.offset,
                    fingerprint.value,
                )
            )
    emitted: list[SeedPair] = []
    original_product = 0
    context_product = 0
    common_keys = 0
    common_occurrences = 0
    common_anchors: set[Anchor] = set()
    for key_index, value in enumerate(sorted(postings)):
        anchors = postings[value]
        product = _pair_product(anchors)
        original_product += product
        if product <= config.max_seed_pair_product_per_key:
            context_product += product
            _emit_cross_document(anchors, emitted, config.max_seed_pairs)
        else:
            contexts: dict[tuple[object, ...], list[Anchor]] = defaultdict(list)
            for anchor in anchors:
                values = fingerprints[anchor.stream_index]
                contexts[_context_key(anchor, values, config.max_seed_gap_chars)].append(anchor)
            for context in sorted(contexts, key=repr):
                context_anchors = contexts[context]
                context_count = _pair_product(context_anchors)
                context_product += context_count
                if context_count <= config.max_seed_pair_product_per_key:
                    _emit_cross_document(
                        context_anchors, emitted, config.max_seed_pairs
                    )
                else:
                    common_keys += 1
                    common_occurrences += len(context_anchors)
                    common_anchors.update(context_anchors)
        if key_index % 1_000 == 0:
            check_deadline()
    return (
        emitted,
        (original_product, context_product, common_keys, common_occurrences),
        frozenset(common_anchors),
    )


def _pair_product(anchors: Sequence[Anchor]) -> int:
    counts: dict[str, int] = defaultdict(int)
    for anchor in anchors:
        counts[anchor.document_id] += 1
    return sum(counts[left] * counts[right] for left, right in combinations(sorted(counts), 2))


def _emit_cross_document(
    anchors: Sequence[Anchor], emitted: list[SeedPair], maximum: int
) -> None:
    by_document: dict[str, list[Anchor]] = defaultdict(list)
    for anchor in anchors:
        by_document[anchor.document_id].append(anchor)
    for left_document, right_document in combinations(sorted(by_document), 2):
        for left in sorted(by_document[left_document], key=_anchor_key):
            for right in sorted(by_document[right_document], key=_anchor_key):
                emitted.append(SeedPair(left, right))
                if len(emitted) > maximum:
                    raise BudgetExceededError("seed pair budget exceeded")


def _context_key(
    anchor: Anchor,
    values: Sequence[Fingerprint],
    max_gap: int,
) -> tuple[object, ...]:
    previous = values[anchor.selected_index - 1] if anchor.selected_index else None
    following = (
        values[anchor.selected_index + 1]
        if anchor.selected_index + 1 < len(values)
        else None
    )
    left = (
        (previous.value, anchor.offset - previous.offset)
        if previous is not None and anchor.offset - previous.offset <= max_gap
        else ("left-boundary",)
    )
    right = (
        (following.value, following.offset - anchor.offset)
        if following is not None and following.offset - anchor.offset <= max_gap
        else ("right-boundary",)
    )
    return left + right


def _chain_pairs(
    pairs: Sequence[SeedPair],
    config: LocalReuseConfig,
    check_deadline: Callable[[], None],
) -> list[_Chain]:
    ordered = sorted(
        pairs,
        key=lambda value: (value.left.offset, value.right.offset),
    )
    possible_rights: dict[int, tuple[int, ...]] = {}
    right_sets: dict[int, set[int]] = defaultdict(set)
    for pair in ordered:
        right_sets[pair.left.offset].add(pair.right.offset)
    for left_offset, values in right_sets.items():
        possible_rights[left_offset] = tuple(sorted(values))
    possible_lefts = tuple(sorted(possible_rights))

    chains: list[_Chain] = []
    endpoints: dict[tuple[int, int], set[int]] = defaultdict(set)
    for pair_index, pair in enumerate(ordered):
        minimum_left = pair.left.offset - config.max_seed_gap_chars
        left_start = bisect_left(possible_lefts, minimum_left)
        left_end = bisect_left(possible_lefts, pair.left.offset)
        best: tuple[int, int] | None = None
        current_diagonal = pair.right.offset - pair.left.offset
        for previous_left in possible_lefts[left_start:left_end]:
            right_offsets = possible_rights[previous_left]
            minimum_right = max(
                pair.right.offset - config.max_seed_gap_chars,
                current_diagonal - config.max_diagonal_drift_chars + previous_left,
            )
            maximum_right = min(
                pair.right.offset - 1,
                current_diagonal + config.max_diagonal_drift_chars + previous_left,
            )
            if minimum_right > maximum_right:
                continue
            right_start = bisect_left(right_offsets, minimum_right)
            right_end = bisect_right(right_offsets, maximum_right)
            for previous_right in right_offsets[right_start:right_end]:
                gap = (
                    pair.left.offset
                    - previous_left
                    + pair.right.offset
                    - previous_right
                )
                for chain_index in endpoints.get(
                    (previous_left, previous_right), ()
                ):
                    candidate = (gap, chain_index)
                    if best is None or candidate < best:
                        best = candidate
        if best is None:
            chain_index = len(chains)
            chains.append(_Chain([pair]))
        else:
            chain_index = best[1]
            chain = chains[chain_index]
            previous = chain.last
            previous_endpoint = (previous.left.offset, previous.right.offset)
            endpoints[previous_endpoint].remove(chain_index)
            if not endpoints[previous_endpoint]:
                del endpoints[previous_endpoint]
            chain.pairs.append(pair)
        endpoints[(pair.left.offset, pair.right.offset)].add(chain_index)
        if pair_index % 1_000 == 0:
            check_deadline()
    return chains


def _index_common_anchors(
    anchors: frozenset[Anchor],
) -> dict[int, dict[int, tuple[tuple[Anchor, ...], tuple[int, ...]]]]:
    grouped: dict[int, dict[int, list[Anchor]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for anchor in anchors:
        grouped[anchor.stream_index][anchor.value].append(anchor)
    result: dict[int, dict[int, tuple[tuple[Anchor, ...], tuple[int, ...]]]] = {}
    for stream_index, by_value in grouped.items():
        result[stream_index] = {}
        for value, postings in by_value.items():
            ordered = tuple(sorted(postings, key=lambda anchor: anchor.offset))
            result[stream_index][value] = (
                ordered,
                tuple(anchor.offset for anchor in ordered),
            )
    return result


def _extend_with_common_seeds(
    chain: _Chain,
    left_stream: int,
    right_stream: int,
    common_index: dict[
        int, dict[int, tuple[tuple[Anchor, ...], tuple[int, ...]]]
    ],
    config: LocalReuseConfig,
    check_deadline: Callable[[], None],
) -> tuple[_Chain, int]:
    """Use established diagonal context to add common seeds without a product."""

    left_by_value = common_index.get(left_stream, {})
    right_by_value = common_index.get(right_stream, {})
    if not left_by_value or not right_by_value:
        return chain, 0

    first = chain.pairs[0]
    last = chain.pairs[-1]
    diagonal = first.right.offset - first.left.offset
    lower = first.left.offset - config.max_seed_gap_chars
    upper = last.left.offset + config.max_seed_gap_chars
    additions: list[SeedPair] = []
    for value_index, value in enumerate(sorted(left_by_value.keys() & right_by_value.keys())):
        left_values, left_offsets = left_by_value[value]
        right_values, right_offsets = right_by_value[value]
        start = bisect_left(left_offsets, lower)
        end = bisect_right(left_offsets, upper)
        for left in left_values[start:end]:
            expected = left.offset + diagonal
            insertion = bisect_left(right_offsets, expected)
            nearby = right_values[max(0, insertion - 1) : insertion + 2]
            eligible = [
                anchor
                for anchor in nearby
                if abs(anchor.offset - expected)
                <= config.max_diagonal_drift_chars
            ]
            if eligible:
                right = min(
                    eligible,
                    key=lambda anchor: (
                        abs(anchor.offset - expected),
                        anchor.offset,
                    ),
                )
                additions.append(SeedPair(left, right))
        if value_index % 1_000 == 0:
            check_deadline()

    merged = sorted(
        set(chain.pairs).union(additions),
        key=lambda pair: (pair.left.offset, pair.right.offset),
    )
    monotonic: list[SeedPair] = []
    for pair in merged:
        if monotonic and (
            pair.left.offset <= monotonic[-1].left.offset
            or pair.right.offset <= monotonic[-1].right.offset
        ):
            continue
        monotonic.append(pair)
    added = sum(pair not in chain.pairs for pair in monotonic)
    return _Chain(monotonic), added


def _to_region(
    left_index: int,
    right_index: int,
    left_window_start: int,
    right_window_start: int,
    left_stream: LocalStream,
    right_stream: LocalStream,
    alignment: AlignmentResult,
) -> ReuseRegion:
    left_start = left_window_start + alignment.left_start
    left_end = left_window_start + alignment.left_end
    right_start = right_window_start + alignment.right_start
    right_end = right_window_start + alignment.right_end
    return ReuseRegion(
        left_stream=left_index,
        right_stream=right_index,
        left_start=left_start,
        left_end=left_end,
        right_start=right_start,
        right_end=right_end,
        left_text=left_stream.text[left_start:left_end],
        right_text=right_stream.text[right_start:right_end],
        edit_count=alignment.edit_count,
        edit_ratio=alignment.edit_ratio,
        ops=alignment.ops,
    )


def _remove_dominated(regions: Sequence[ReuseRegion]) -> tuple[list[ReuseRegion], int]:
    ordered = sorted(
        regions,
        key=lambda value: (
            -(len(value.left_text) + len(value.right_text)),
            value.edit_ratio,
            value.left_stream,
            value.left_start,
            value.right_stream,
            value.right_start,
        ),
    )
    kept: list[ReuseRegion] = []
    for region in ordered:
        if any(
            _contains(existing, region)
            and existing.edit_ratio <= region.edit_ratio
            for existing in kept
        ):
            continue
        kept.append(region)
    kept.sort(
        key=lambda value: (
            value.left_stream,
            value.left_start,
            value.right_stream,
            value.right_start,
        )
    )
    return kept, len(regions) - len(kept)


def _contains(container: ReuseRegion, candidate: ReuseRegion) -> bool:
    return (
        container.left_stream == candidate.left_stream
        and container.right_stream == candidate.right_stream
        and container.left_start <= candidate.left_start
        and container.left_end >= candidate.left_end
        and container.right_start <= candidate.right_start
        and container.right_end >= candidate.right_end
    )


def _count_overlapping_regions(regions: Sequence[ReuseRegion]) -> int:
    """Count retained regions that overlap another result on either side."""

    grouped: dict[tuple[int, int], list[tuple[int, ReuseRegion]]] = defaultdict(list)
    for index, region in enumerate(regions):
        grouped[(region.left_stream, region.right_stream)].append((index, region))
    overlapping: set[int] = set()
    for values in grouped.values():
        for side in ("left", "right"):
            intervals = sorted(
                (
                    getattr(region, f"{side}_start"),
                    getattr(region, f"{side}_end"),
                    index,
                )
                for index, region in values
            )
            active: list[tuple[int, int]] = []
            for start, end, index in intervals:
                while active and active[0][0] <= start:
                    heapq.heappop(active)
                if active:
                    overlapping.add(index)
                    overlapping.add(active[0][1])
                heapq.heappush(active, (end, index))
    return len(overlapping)


def reverse_alignment_ops(ops: Sequence[AlignmentOp]) -> tuple[AlignmentOp, ...]:
    """Swap item orientation while preserving edit semantics."""

    swapped = {"equal": "equal", "replace": "replace", "insert": "delete", "delete": "insert"}
    return tuple(
        AlignmentOp(
            swapped[op.op],
            op.right_start,
            op.right_end,
            op.left_start,
            op.left_end,
        )
        for op in ops
    )


def _anchor_key(anchor: Anchor) -> tuple[int, int, int]:
    return anchor.stream_index, anchor.offset, anchor.selected_index
