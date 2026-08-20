"""Pure construction of strict-adjacency display segments."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
from threading import Lock
from typing import Any, Callable, Iterator, Literal, Sequence


Category = Literal["exact", "similar"]
SourceUnitKind = Literal["prose", "table_row"]
UnitKind = Literal["prose", "table_row", "mixed"]


class SegmentInvariantError(ValueError):
    """Input evidence cannot form an unambiguous display index."""


@dataclass(frozen=True)
class SegmentOccurrence:
    """One structured occurrence with enough provenance for adjacency."""

    occurrence_id: int
    item_id: int
    document_id: str
    block_id: str | None
    block_index: int | None
    source_block_id: str
    source_block_index: int
    source_unit_index: int
    unit_kind: SourceUnitKind
    source_spans: tuple[tuple[str, int, int], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "occurrence_id": self.occurrence_id,
            "item_id": self.item_id,
            "document_id": self.document_id,
            "block_id": self.block_id,
            "block_index": self.block_index,
            "source_block_id": self.source_block_id,
            "source_block_index": self.source_block_index,
            "source_unit_index": self.source_unit_index,
            "unit_kind": self.unit_kind,
            "source_spans": [
                {"source_block_id": block_id, "start": start, "end": end}
                for block_id, start, end in self.source_spans
            ],
        }


@dataclass(frozen=True)
class DisplayAtom:
    """One directly evidenced relation between two selected documents."""

    category: Category
    group_id: str
    left: SegmentOccurrence
    right: SegmentOccurrence
    left_text: str
    right_text: str
    left_char_length: int
    right_char_length: int
    edge_id: int | None = None
    verifier: str | None = None
    primary_metric: str | None = None
    primary_value: float | None = None
    threshold: float | None = None
    score_direction: str | None = None

    @property
    def unit_kind(self) -> UnitKind:
        if self.left.unit_kind != self.right.unit_kind:
            return "mixed"
        return self.left.unit_kind

    @property
    def evidence_identity(self) -> tuple[object, ...]:
        if self.category == "exact":
            return (self.group_id,)
        if self.edge_id is None:
            raise SegmentInvariantError("similar display atom lacks direct evidence")
        return (
            self.group_id,
            self.left.item_id,
            self.right.item_id,
            self.edge_id,
        )

    def unit_dict(self) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "left_item_id": self.left.item_id,
            "right_item_id": self.right.item_id,
            "left_text": self.left_text,
            "right_text": self.right_text,
            "left_char_length": self.left_char_length,
            "right_char_length": self.right_char_length,
            "edge_id": self.edge_id,
            "verifier": self.verifier,
            "primary_metric": self.primary_metric,
            "primary_value": self.primary_value,
            "threshold": self.threshold,
            "score_direction": self.score_direction,
        }


@dataclass(frozen=True)
class DisplayRelation:
    """Position-independent payload for one directly evidenced item pair."""

    category: Category
    group_id: str
    left_item_id: int
    right_item_id: int
    left_text: str
    right_text: str
    left_char_length: int
    right_char_length: int
    edge_id: int | None = None
    verifier: str | None = None
    primary_metric: str | None = None
    primary_value: float | None = None
    threshold: float | None = None
    score_direction: str | None = None

    @property
    def evidence_identity(self) -> tuple[object, ...]:
        if self.category == "exact":
            return (self.group_id,)
        if self.edge_id is None:
            raise SegmentInvariantError("similar display relation lacks direct evidence")
        return (
            self.group_id,
            self.left_item_id,
            self.right_item_id,
            self.edge_id,
        )

    def atom(
        self,
        left: SegmentOccurrence,
        right: SegmentOccurrence,
    ) -> DisplayAtom:
        return DisplayAtom(
            category=self.category,
            group_id=self.group_id,
            left=left,
            right=right,
            left_text=self.left_text,
            right_text=self.right_text,
            left_char_length=self.left_char_length,
            right_char_length=self.right_char_length,
            edge_id=self.edge_id,
            verifier=self.verifier,
            primary_metric=self.primary_metric,
            primary_value=self.primary_value,
            threshold=self.threshold,
            score_direction=self.score_direction,
        )


@dataclass(frozen=True)
class SegmentLocation:
    """One pair of source ranges carrying one evidence track."""

    atoms: tuple[DisplayAtom, ...]

    @property
    def sort_key(self) -> tuple[object, ...]:
        first = self.atoms[0]
        return (*_occurrence_sort_key(first.left), *_occurrence_sort_key(first.right))

    def as_dict(self, ordinal: int) -> dict[str, Any]:
        return {
            "location_ordinal": ordinal,
            "units": [
                {
                    "left_occurrence": atom.left.as_dict(),
                    "right_occurrence": atom.right.as_dict(),
                }
                for atom in self.atoms
            ],
        }


class SegmentLocations(Sequence[SegmentLocation]):
    """A countable location sequence whose pages may be derived on demand."""

    def __init__(
        self,
        *,
        total: int,
        first: SegmentLocation,
        resolver: Callable[[int, int], tuple[SegmentLocation, ...]] | None = None,
        eager: tuple[SegmentLocation, ...] | None = None,
    ) -> None:
        if total < 1:
            raise SegmentInvariantError("evidence track requires a location")
        if eager is not None and len(eager) != total:
            raise SegmentInvariantError("eager location count is inconsistent")
        if eager is None and resolver is None:
            raise SegmentInvariantError("lazy locations require a resolver")
        self._total = total
        self._first = first
        self._resolver = resolver
        self._eager = eager
        self._cache: OrderedDict[
            tuple[int, int], tuple[SegmentLocation, ...]
        ] = OrderedDict()
        self._cache[(0, 1)] = (first,)
        self._lock = Lock()

    @classmethod
    def from_eager(
        cls, locations: tuple[SegmentLocation, ...]
    ) -> SegmentLocations:
        if not locations:
            raise SegmentInvariantError("evidence track requires a location")
        return cls(total=len(locations), first=locations[0], eager=locations)

    def __len__(self) -> int:
        return self._total

    def page(self, offset: int, limit: int) -> tuple[SegmentLocation, ...]:
        if offset < 0 or limit < 0:
            raise SegmentInvariantError("invalid location page")
        if limit == 0 or offset >= self._total:
            return ()
        size = min(limit, self._total - offset)
        if self._eager is not None:
            return self._eager[offset : offset + size]
        key = (offset, size)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached
        assert self._resolver is not None
        resolved = self._resolver(offset, size)
        if len(resolved) != size:
            raise SegmentInvariantError("lazy location count is inconsistent")
        with self._lock:
            self._cache[key] = resolved
            self._cache.move_to_end(key)
            while len(self._cache) > 8:
                self._cache.popitem(last=False)
        return resolved

    def __getitem__(
        self, index: int | slice
    ) -> SegmentLocation | tuple[SegmentLocation, ...]:
        if isinstance(index, slice):
            start, stop, step = index.indices(self._total)
            if step != 1:
                return tuple(self)[index]
            return self.page(start, stop - start)
        normalized = index if index >= 0 else self._total + index
        if normalized < 0 or normalized >= self._total:
            raise IndexError(index)
        return self.page(normalized, 1)[0]

    def __iter__(self) -> Iterator[SegmentLocation]:
        for offset in range(0, self._total, 100):
            yield from self.page(offset, 100)


@dataclass(frozen=True)
class EvidenceTrack:
    """One direct-evidence sequence with one or more source locations."""

    track_id: str
    units: tuple[DisplayAtom, ...]
    locations: SegmentLocations

    @property
    def left_char_length(self) -> int:
        return sum(atom.left_char_length for atom in self.units)

    @property
    def right_char_length(self) -> int:
        return sum(atom.right_char_length for atom in self.units)

    @property
    def char_length(self) -> int:
        return min(self.left_char_length, self.right_char_length)

    @property
    def worst_primary_value(self) -> float | None:
        values = [
            atom.primary_value
            for atom in self.units
            if atom.primary_value is not None
        ]
        return max(values) if values else None

    @property
    def sort_key(self) -> tuple[object, ...]:
        return (*self.locations[0].sort_key, self.track_id)

    def summary(self, *, preview_chars: int) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "unit_count": len(self.units),
            "location_count": len(self.locations),
            "left_preview": _preview(self.units, "left", preview_chars),
            "right_preview": _preview(self.units, "right", preview_chars),
            "left_char_length": self.left_char_length,
            "right_char_length": self.right_char_length,
            "char_length": self.char_length,
            "worst_primary_value": self.worst_primary_value,
            "primary_metric": self.units[0].primary_metric,
        }

    def detail(
        self,
        *,
        location_page: int,
        location_page_size: int,
        preview_chars: int,
    ) -> dict[str, Any]:
        offset = (location_page - 1) * location_page_size
        locations = self.locations.page(offset, location_page_size)
        return {
            **self.summary(preview_chars=preview_chars),
            "units": [atom.unit_dict() for atom in self.units],
            "locations": {
                "page": location_page,
                "page_size": location_page_size,
                "total": len(self.locations),
                "has_more": offset + len(locations) < len(self.locations),
                "items": [
                    location.as_dict(offset + index + 1)
                    for index, location in enumerate(locations)
                ],
            },
        }


@dataclass(frozen=True)
class DisplaySegment:
    """An ordered group sequence containing one or more evidence tracks."""

    segment_id: str
    category: Category
    unit_kind: UnitKind
    tracks: tuple[EvidenceTrack, ...]

    @property
    def unit_count(self) -> int:
        return len(self.tracks[0].units)

    @property
    def location_count(self) -> int:
        return sum(len(track.locations) for track in self.tracks)

    @property
    def left_char_length(self) -> int:
        return max(track.left_char_length for track in self.tracks)

    @property
    def right_char_length(self) -> int:
        return max(track.right_char_length for track in self.tracks)

    @property
    def char_length(self) -> int:
        return max(track.char_length for track in self.tracks)

    @property
    def worst_primary_value(self) -> float | None:
        values = [
            track.worst_primary_value
            for track in self.tracks
            if track.worst_primary_value is not None
        ]
        return max(values) if values else None

    @property
    def sort_key(self) -> tuple[object, ...]:
        return (*self.tracks[0].sort_key, self.segment_id)

    def summary(self, *, preview_chars: int) -> dict[str, Any]:
        preview_track = self.tracks[0]
        return {
            "segment_id": self.segment_id,
            "category": self.category,
            "unit_kind": self.unit_kind,
            "unit_count": self.unit_count,
            "track_count": len(self.tracks),
            "location_count": self.location_count,
            "left_preview": _preview(preview_track.units, "left", preview_chars),
            "right_preview": _preview(preview_track.units, "right", preview_chars),
            "left_char_length": self.left_char_length,
            "right_char_length": self.right_char_length,
            "char_length": self.char_length,
            "worst_primary_value": self.worst_primary_value,
            "primary_metric": preview_track.units[0].primary_metric,
        }

    def detail(
        self,
        *,
        left_document_id: str,
        right_document_id: str,
        location_page: int,
        location_page_size: int,
        track_id: str | None = None,
        preview_chars: int = 320,
    ) -> dict[str, Any]:
        if track_id is None:
            active_track = self.tracks[0]
        else:
            active_track = next(
                (track for track in self.tracks if track.track_id == track_id),
                None,
            )
            if active_track is None:
                raise KeyError(track_id)
        return {
            "segment_id": self.segment_id,
            "category": self.category,
            "unit_kind": self.unit_kind,
            "left_document_id": left_document_id,
            "right_document_id": right_document_id,
            "unit_count": self.unit_count,
            "track_count": len(self.tracks),
            "location_count": self.location_count,
            "left_char_length": self.left_char_length,
            "right_char_length": self.right_char_length,
            "char_length": self.char_length,
            "worst_primary_value": self.worst_primary_value,
            "primary_metric": active_track.units[0].primary_metric,
            "tracks": [
                track.summary(preview_chars=preview_chars) for track in self.tracks
            ],
            "active_track": active_track.detail(
                location_page=location_page,
                location_page_size=location_page_size,
                preview_chars=preview_chars,
            ),
        }


@dataclass(frozen=True)
class SegmentIndex:
    """Immutable segments for one category and ordered document pair."""

    category: Category
    left_document_id: str
    right_document_id: str
    segments: tuple[DisplaySegment, ...]
    relation_cell_count: int

    def page(
        self,
        *,
        page: int,
        page_size: int,
        min_length: int,
        sort: str,
        preview_chars: int,
    ) -> dict[str, Any]:
        filtered = [
            segment for segment in self.segments if segment.char_length >= min_length
        ]
        if sort == "source":
            filtered.sort(key=lambda segment: segment.sort_key)
        elif sort == "length_asc":
            filtered.sort(key=lambda segment: (segment.char_length, segment.segment_id))
        elif sort == "length_desc":
            filtered.sort(key=lambda segment: (-segment.char_length, segment.segment_id))
        elif sort in {"distance_asc", "distance_desc"}:
            if self.category != "similar":
                raise SegmentInvariantError("distance sort requires similar category")
            if sort == "distance_desc":
                filtered.sort(
                    key=lambda segment: (
                        -(
                            segment.worst_primary_value
                            if segment.worst_primary_value is not None
                            else -1.0
                        ),
                        segment.segment_id,
                    )
                )
            else:
                filtered.sort(
                    key=lambda segment: (
                        segment.worst_primary_value
                        if segment.worst_primary_value is not None
                        else -1.0,
                        segment.segment_id,
                    )
                )
        else:
            raise SegmentInvariantError("invalid segment sort")
        offset = (page - 1) * page_size
        selected = filtered[offset : offset + page_size]
        return {
            "category": self.category,
            "left_document_id": self.left_document_id,
            "right_document_id": self.right_document_id,
            "page": page,
            "page_size": page_size,
            "total": len(filtered),
            "has_more": offset + len(selected) < len(filtered),
            "items": [
                segment.summary(preview_chars=preview_chars) for segment in selected
            ],
        }

    def get(self, segment_id: str) -> DisplaySegment:
        for segment in self.segments:
            if segment.segment_id == segment_id:
                return segment
        raise KeyError(segment_id)


def build_segment_index(
    atoms: Sequence[DisplayAtom],
    *,
    category: Category,
    left_document_id: str,
    right_document_id: str,
) -> SegmentIndex:
    """Build group-sequence frames, evidence tracks, and repeated locations."""

    if category not in {"exact", "similar"}:
        raise SegmentInvariantError("invalid segment category")
    if not left_document_id or not right_document_id:
        raise SegmentInvariantError("segment documents are required")
    if left_document_id == right_document_id:
        raise SegmentInvariantError("segment documents must differ")

    ordered = sorted(atoms, key=_atom_sort_key)
    by_position: dict[tuple[object, ...], DisplayAtom] = {}
    for atom in ordered:
        _validate_atom(atom, category, left_document_id, right_document_id)
        key = _atom_position_key(atom)
        if key in by_position:
            raise SegmentInvariantError("duplicate display relation at one position pair")
        by_position[key] = atom

    successor: dict[DisplayAtom, DisplayAtom] = {}
    predecessor: dict[DisplayAtom, DisplayAtom] = {}
    for atom in ordered:
        if atom.unit_kind == "mixed":
            continue
        next_atom = by_position.get(
            (_next_position_key(atom.left), _next_position_key(atom.right))
        )
        if next_atom is None:
            continue
        if (
            next_atom.category != atom.category
            or next_atom.unit_kind != atom.unit_kind
            or next_atom.unit_kind == "mixed"
        ):
            continue
        successor[atom] = next_atom
        if next_atom in predecessor:
            raise SegmentInvariantError("display relation has multiple predecessors")
        predecessor[next_atom] = atom

    chains: list[tuple[DisplayAtom, ...]] = []
    visited: set[DisplayAtom] = set()
    for atom in ordered:
        if atom in predecessor:
            continue
        chain: list[DisplayAtom] = []
        current: DisplayAtom | None = atom
        while current is not None:
            if current in visited:
                raise SegmentInvariantError("display relation chain contains a cycle")
            visited.add(current)
            chain.append(current)
            current = successor.get(current)
        chains.append(tuple(chain))
    if len(visited) != len(ordered):
        raise SegmentInvariantError("display relation is not covered by a maximal chain")

    grouped: dict[tuple[object, ...], list[tuple[DisplayAtom, ...]]] = {}
    for chain in chains:
        signature = (
            chain[0].category,
            chain[0].unit_kind,
            tuple(atom.group_id for atom in chain),
        )
        grouped.setdefault(signature, []).append(chain)

    segments: list[DisplaySegment] = []
    ids: set[str] = set()
    for signature, repeated_chains in grouped.items():
        repeated_chains.sort(key=lambda chain: _atom_sort_key(chain[0]))
        track_chains: dict[tuple[object, ...], list[tuple[DisplayAtom, ...]]] = {}
        for chain in repeated_chains:
            track_signature = tuple(atom.evidence_identity for atom in chain)
            track_chains.setdefault(track_signature, []).append(chain)

        tracks: list[EvidenceTrack] = []
        track_ids: set[str] = set()
        for track_signature, locations in track_chains.items():
            locations.sort(key=lambda chain: _atom_sort_key(chain[0]))
            track_id = _track_id(
                category,
                left_document_id,
                right_document_id,
                track_signature,
            )
            if track_id in track_ids:
                raise SegmentInvariantError("evidence track id collision")
            track_ids.add(track_id)
            tracks.append(
                EvidenceTrack(
                    track_id=track_id,
                    units=locations[0],
                    locations=SegmentLocations.from_eager(
                        tuple(SegmentLocation(chain) for chain in locations)
                    ),
                )
            )
        tracks.sort(key=lambda track: track.sort_key)
        segment_id = _segment_id(
            category,
            left_document_id,
            right_document_id,
            signature,
        )
        if segment_id in ids:
            raise SegmentInvariantError("display segment id collision")
        ids.add(segment_id)
        segments.append(
            DisplaySegment(
                segment_id=segment_id,
                category=category,
                unit_kind=repeated_chains[0][0].unit_kind,
                tracks=tuple(tracks),
            )
        )
    segments.sort(key=lambda segment: segment.sort_key)
    return SegmentIndex(
        category=category,
        left_document_id=left_document_id,
        right_document_id=right_document_id,
        segments=tuple(segments),
        relation_cell_count=len(ordered),
    )


@dataclass
class _TrackAggregate:
    location_count: int
    first_relations: tuple[DisplayRelation, ...]
    first_left: tuple[SegmentOccurrence, ...]
    first_right: tuple[SegmentOccurrence, ...]


class _CompressedSegmentSource:
    """Immutable relation grids with no materialized position product."""

    def __init__(
        self,
        relations: Sequence[DisplayRelation],
        occurrences: Sequence[SegmentOccurrence],
        *,
        category: Category,
        left_document_id: str,
        right_document_id: str,
        max_chain_cells: int,
    ) -> None:
        if max_chain_cells < 1:
            raise SegmentInvariantError("segment cell budget must be positive")
        self.category = category
        self.left_document_id = left_document_id
        self.right_document_id = right_document_id
        self._relation_by_pair: dict[tuple[int, int], DisplayRelation] = {}
        for relation in relations:
            _validate_relation(relation, category)
            key = (relation.left_item_id, relation.right_item_id)
            if key in self._relation_by_pair:
                raise SegmentInvariantError(
                    "duplicate display relation at one item pair"
                )
            self._relation_by_pair[key] = relation

        left_items = {relation.left_item_id for relation in relations}
        right_items = {relation.right_item_id for relation in relations}
        left_occurrences: list[SegmentOccurrence] = []
        right_occurrences: list[SegmentOccurrence] = []
        occurrence_ids: set[int] = set()
        for occurrence in occurrences:
            if occurrence.occurrence_id in occurrence_ids:
                raise SegmentInvariantError("duplicate segment occurrence")
            occurrence_ids.add(occurrence.occurrence_id)
            _validate_occurrence(occurrence)
            if (
                occurrence.document_id == left_document_id
                and occurrence.item_id in left_items
            ):
                left_occurrences.append(occurrence)
            elif (
                occurrence.document_id == right_document_id
                and occurrence.item_id in right_items
            ):
                right_occurrences.append(occurrence)
            elif occurrence.document_id not in {
                left_document_id,
                right_document_id,
            }:
                raise SegmentInvariantError("segment occurrence document is inconsistent")

        self._left_by_item = _occurrences_by_item(left_occurrences)
        self._right_by_item = _occurrences_by_item(right_occurrences)
        self._left_ordered = tuple(sorted(left_occurrences, key=_occurrence_sort_key))
        self._left_previous, self._left_next = _adjacency_maps(left_occurrences)
        self._right_previous, self._right_next = _adjacency_maps(right_occurrences)

        relations_by_left: dict[int, list[DisplayRelation]] = {}
        total_cells = 0
        for relation in relations:
            left_count = len(self._left_by_item.get(relation.left_item_id, ()))
            right_count = len(self._right_by_item.get(relation.right_item_id, ()))
            total_cells += left_count * right_count
            if left_count and right_count:
                relations_by_left.setdefault(relation.left_item_id, []).append(relation)
        self.total_cells = total_cells
        if total_cells > max_chain_cells:
            raise SegmentInvariantError(
                f"segment chain cell count {total_cells} exceeds budget "
                f"{max_chain_cells}"
            )

        right_templates: dict[
            int, tuple[tuple[SegmentOccurrence, DisplayRelation], ...]
        ] = {}
        for left_item_id, item_relations in relations_by_left.items():
            entries = [
                (right, relation)
                for relation in item_relations
                for right in self._right_by_item[relation.right_item_id]
            ]
            entries.sort(key=lambda entry: _occurrence_sort_key(entry[0]))
            right_templates[left_item_id] = tuple(entries)
        self._right_templates = right_templates

    def iter_chains(
        self,
    ) -> Iterator[
        tuple[
            tuple[DisplayRelation, ...],
            tuple[SegmentOccurrence, ...],
            tuple[SegmentOccurrence, ...],
        ]
    ]:
        for left in self._left_ordered:
            for right, relation in self._right_templates.get(left.item_id, ()):
                if not self._is_start(left, right):
                    continue
                yield self._walk(relation, left, right)

    def location_page(
        self,
        *,
        frame_signature: tuple[object, ...],
        track_signature: tuple[object, ...],
        offset: int,
        limit: int,
    ) -> tuple[SegmentLocation, ...]:
        matched = 0
        selected: list[SegmentLocation] = []
        for relations, left, right in self.iter_chains():
            current_frame = (
                self.category,
                _unit_kind(left[0], right[0]),
                tuple(relation.group_id for relation in relations),
            )
            if current_frame != frame_signature:
                continue
            current_track = tuple(
                relation.evidence_identity for relation in relations
            )
            if current_track != track_signature:
                continue
            if matched >= offset:
                selected.append(_segment_location(relations, left, right))
                if len(selected) == limit:
                    break
            matched += 1
        return tuple(selected)

    def _is_start(
        self,
        left: SegmentOccurrence,
        right: SegmentOccurrence,
    ) -> bool:
        current_kind = _unit_kind(left, right)
        if current_kind == "mixed":
            return True
        previous_left = self._left_previous.get(left.occurrence_id)
        previous_right = self._right_previous.get(right.occurrence_id)
        if previous_left is None or previous_right is None:
            return True
        previous_relation = self._relation_by_pair.get(
            (previous_left.item_id, previous_right.item_id)
        )
        return (
            previous_relation is None
            or _unit_kind(previous_left, previous_right) != current_kind
        )

    def _walk(
        self,
        relation: DisplayRelation,
        left: SegmentOccurrence,
        right: SegmentOccurrence,
    ) -> tuple[
        tuple[DisplayRelation, ...],
        tuple[SegmentOccurrence, ...],
        tuple[SegmentOccurrence, ...],
    ]:
        relations = [relation]
        left_positions = [left]
        right_positions = [right]
        unit_kind = _unit_kind(left, right)
        while unit_kind != "mixed":
            next_left = self._left_next.get(left.occurrence_id)
            next_right = self._right_next.get(right.occurrence_id)
            if next_left is None or next_right is None:
                break
            next_relation = self._relation_by_pair.get(
                (next_left.item_id, next_right.item_id)
            )
            if next_relation is None:
                break
            if _unit_kind(next_left, next_right) != unit_kind:
                break
            relations.append(next_relation)
            left_positions.append(next_left)
            right_positions.append(next_right)
            relation = next_relation
            left = next_left
            right = next_right
        return tuple(relations), tuple(left_positions), tuple(right_positions)


def build_compressed_segment_index(
    relations: Sequence[DisplayRelation],
    occurrences: Sequence[SegmentOccurrence],
    *,
    category: Category,
    left_document_id: str,
    right_document_id: str,
    max_chain_cells: int = 20_000_000,
) -> SegmentIndex:
    """Build the same index while deriving relation products lazily."""

    if category not in {"exact", "similar"}:
        raise SegmentInvariantError("invalid segment category")
    if not left_document_id or not right_document_id:
        raise SegmentInvariantError("segment documents are required")
    if left_document_id == right_document_id:
        raise SegmentInvariantError("segment documents must differ")
    source = _CompressedSegmentSource(
        relations,
        occurrences,
        category=category,
        left_document_id=left_document_id,
        right_document_id=right_document_id,
        max_chain_cells=max_chain_cells,
    )

    grouped: dict[
        tuple[object, ...], dict[tuple[object, ...], _TrackAggregate]
    ] = {}
    walked_cells = 0
    for chain_relations, chain_left, chain_right in source.iter_chains():
        walked_cells += len(chain_relations)
        frame_signature = (
            category,
            _unit_kind(chain_left[0], chain_right[0]),
            tuple(relation.group_id for relation in chain_relations),
        )
        track_signature = tuple(
            relation.evidence_identity for relation in chain_relations
        )
        tracks = grouped.setdefault(frame_signature, {})
        aggregate = tracks.get(track_signature)
        if aggregate is None:
            tracks[track_signature] = _TrackAggregate(
                location_count=1,
                first_relations=chain_relations,
                first_left=chain_left,
                first_right=chain_right,
            )
        else:
            aggregate.location_count += 1
    if walked_cells != source.total_cells:
        raise SegmentInvariantError("display relation is not covered by a maximal chain")

    segments: list[DisplaySegment] = []
    segment_ids: set[str] = set()
    for frame_signature, track_aggregates in grouped.items():
        tracks: list[EvidenceTrack] = []
        track_ids: set[str] = set()
        for track_signature, aggregate in track_aggregates.items():
            track_id = _track_id(
                category,
                left_document_id,
                right_document_id,
                track_signature,
            )
            if track_id in track_ids:
                raise SegmentInvariantError("evidence track id collision")
            track_ids.add(track_id)
            first_location = _segment_location(
                aggregate.first_relations,
                aggregate.first_left,
                aggregate.first_right,
            )
            locations = SegmentLocations(
                total=aggregate.location_count,
                first=first_location,
                resolver=lambda offset, limit, frame_signature=frame_signature,
                track_signature=track_signature: source.location_page(
                    frame_signature=frame_signature,
                    track_signature=track_signature,
                    offset=offset,
                    limit=limit,
                ),
            )
            tracks.append(
                EvidenceTrack(
                    track_id=track_id,
                    units=first_location.atoms,
                    locations=locations,
                )
            )
        tracks.sort(key=lambda track: track.sort_key)
        segment_id = _segment_id(
            category,
            left_document_id,
            right_document_id,
            frame_signature,
        )
        if segment_id in segment_ids:
            raise SegmentInvariantError("display segment id collision")
        segment_ids.add(segment_id)
        segments.append(
            DisplaySegment(
                segment_id=segment_id,
                category=category,
                unit_kind=frame_signature[1],  # type: ignore[arg-type]
                tracks=tuple(tracks),
            )
        )
    segments.sort(key=lambda segment: segment.sort_key)
    return SegmentIndex(
        category=category,
        left_document_id=left_document_id,
        right_document_id=right_document_id,
        segments=tuple(segments),
        relation_cell_count=source.total_cells,
    )


def _segment_location(
    relations: tuple[DisplayRelation, ...],
    left: tuple[SegmentOccurrence, ...],
    right: tuple[SegmentOccurrence, ...],
) -> SegmentLocation:
    return SegmentLocation(
        tuple(
            relation.atom(left_occurrence, right_occurrence)
            for relation, left_occurrence, right_occurrence in zip(
                relations, left, right, strict=True
            )
        )
    )


def _occurrences_by_item(
    occurrences: Sequence[SegmentOccurrence],
) -> dict[int, tuple[SegmentOccurrence, ...]]:
    grouped: dict[int, list[SegmentOccurrence]] = {}
    for occurrence in occurrences:
        grouped.setdefault(occurrence.item_id, []).append(occurrence)
    return {
        item_id: tuple(sorted(items, key=_occurrence_sort_key))
        for item_id, items in grouped.items()
    }


def _adjacency_maps(
    occurrences: Sequence[SegmentOccurrence],
) -> tuple[dict[int, SegmentOccurrence], dict[int, SegmentOccurrence]]:
    by_position: dict[tuple[object, ...], SegmentOccurrence] = {}
    for occurrence in occurrences:
        key = _position_key(occurrence)
        if key in by_position:
            raise SegmentInvariantError("duplicate occurrence at one source position")
        by_position[key] = occurrence
    previous: dict[int, SegmentOccurrence] = {}
    following: dict[int, SegmentOccurrence] = {}
    for occurrence in occurrences:
        prior = by_position.get(_previous_position_key(occurrence))
        if prior is not None:
            previous[occurrence.occurrence_id] = prior
        after = by_position.get(_next_position_key(occurrence))
        if after is not None:
            following[occurrence.occurrence_id] = after
    return previous, following


def _unit_kind(
    left: SegmentOccurrence,
    right: SegmentOccurrence,
) -> UnitKind:
    if left.unit_kind != right.unit_kind:
        return "mixed"
    return left.unit_kind


def _validate_relation(relation: DisplayRelation, category: Category) -> None:
    if relation.category != category:
        raise SegmentInvariantError("display relation category is inconsistent")
    if not relation.group_id:
        raise SegmentInvariantError("display relation group is required")
    if category == "exact" and relation.left_item_id != relation.right_item_id:
        raise SegmentInvariantError("exact display relation must use one item")
    _ = relation.evidence_identity


def _validate_occurrence(occurrence: SegmentOccurrence) -> None:
    if not occurrence.document_id:
        raise SegmentInvariantError("segment occurrence document is required")
    if not occurrence.source_block_id:
        raise SegmentInvariantError("segment occurrence source block is required")
    if occurrence.unit_kind not in {"prose", "table_row"}:
        raise SegmentInvariantError("display occurrence has unsupported unit kind")


def _validate_atom(
    atom: DisplayAtom,
    category: Category,
    left_document_id: str,
    right_document_id: str,
) -> None:
    if atom.category != category:
        raise SegmentInvariantError("display atom category is inconsistent")
    if atom.left.document_id != left_document_id:
        raise SegmentInvariantError("display atom left document is inconsistent")
    if atom.right.document_id != right_document_id:
        raise SegmentInvariantError("display atom right document is inconsistent")
    if atom.left.unit_kind not in {"prose", "table_row"}:
        raise SegmentInvariantError("display atom has unsupported unit kind")
    _ = atom.unit_kind
    _ = atom.evidence_identity


def _position_key(occurrence: SegmentOccurrence) -> tuple[object, ...]:
    if occurrence.unit_kind == "prose":
        return ("prose", occurrence.source_block_index)
    return (
        "table_row",
        occurrence.source_block_id,
        occurrence.source_unit_index,
    )


def _next_position_key(occurrence: SegmentOccurrence) -> tuple[object, ...]:
    if occurrence.unit_kind == "prose":
        return ("prose", occurrence.source_block_index + 1)
    return (
        "table_row",
        occurrence.source_block_id,
        occurrence.source_unit_index + 1,
    )


def _previous_position_key(occurrence: SegmentOccurrence) -> tuple[object, ...]:
    if occurrence.unit_kind == "prose":
        return ("prose", occurrence.source_block_index - 1)
    return (
        "table_row",
        occurrence.source_block_id,
        occurrence.source_unit_index - 1,
    )


def _atom_position_key(atom: DisplayAtom) -> tuple[object, ...]:
    return (_position_key(atom.left), _position_key(atom.right))


def _occurrence_sort_key(occurrence: SegmentOccurrence) -> tuple[object, ...]:
    return (
        occurrence.source_block_index,
        occurrence.source_unit_index,
        occurrence.occurrence_id,
    )


def _atom_sort_key(atom: DisplayAtom) -> tuple[object, ...]:
    return (*_occurrence_sort_key(atom.left), *_occurrence_sort_key(atom.right))


def _segment_id(
    category: Category,
    left_document_id: str,
    right_document_id: str,
    signature: tuple[object, ...],
) -> str:
    payload = json.dumps(
        [left_document_id, right_document_id, signature],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:24]
    return f"{category}-segment-{digest}"


def _track_id(
    category: Category,
    left_document_id: str,
    right_document_id: str,
    evidence_signature: tuple[object, ...],
) -> str:
    payload = json.dumps(
        [left_document_id, right_document_id, category, evidence_signature],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:24]
    return f"{category}-track-{digest}"


def _preview(
    units: Sequence[DisplayAtom], side: Literal["left", "right"], limit: int
) -> str:
    text = "\n".join(
        atom.left_text if side == "left" else atom.right_text for atom in units
    )
    return text[:limit]
