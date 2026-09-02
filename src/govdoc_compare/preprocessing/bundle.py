"""Case-level immutable prepared bundles for the approved GovDoc profile."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
import ctypes
from dataclasses import dataclass
from datetime import UTC, datetime
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from typing import Any

from mdpolish import RunStatus

from govdoc_compare.config import RunLimits
from govdoc_compare.errors import (
    InvalidInputError,
    PreprocessingError,
    ResultInvariantError,
    UnsupportedStudyScaleError,
)
from govdoc_compare.models import InputDocument
from govdoc_compare.preprocessing.profile import (
    MDPOLISH_VERSION,
    PROFILE_ID,
    PROFILE_VERSION,
    build_pipeline,
)
from govdoc_compare.preprocessing.source_map import (
    SourceMap,
    SourceMapSegment,
    build_source_map,
    validate_persisted_source_map,
)


BUNDLE_SCHEMA_VERSION = 1
PROVENANCE_SCHEMA_VERSION = 1
_DOCUMENT_ID_RE = re.compile(r"d[0-9]{4}")
_SAFE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_BUNDLE_ID_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class PreparedDocument:
    document_id: str
    path: Path
    original_sha256: str
    original_byte_size: int
    original_codepoint_count: int
    prepared_sha256: str
    prepared_byte_size: int
    prepared_codepoint_count: int
    proposal_count: int
    edit_count: int
    source_map: SourceMap


@dataclass(frozen=True, slots=True)
class PreparedModifier:
    position: int
    modifier_id: str
    modifier_version: str
    parameters_json: str
    applicability: str
    proposal_count: int
    edit_count: int


@dataclass(frozen=True, slots=True)
class PreparedBundle:
    case_id: str
    bundle_id: str
    path: Path
    profile_id: str
    profile_version: str
    mdpolish_version: str
    implementation_sha256: str
    documents: tuple[PreparedDocument, ...]
    modifiers: tuple[PreparedModifier, ...]
    prepare_elapsed_seconds: float
    reused: bool

    def input_documents(self) -> tuple[InputDocument, ...]:
        """Return the exact prepared Markdown paths consumed by Compare."""
        return tuple(
            InputDocument(document.document_id, document.path)
            for document in self.documents
        )


@dataclass(frozen=True, slots=True)
class _OriginalDocument:
    document_id: str
    path: Path
    raw: bytes
    markdown: str
    sha256: str


def prepare_documents(
    documents: Sequence[InputDocument],
    *,
    case_id: str,
    limits: RunLimits,
    repository_root: Path | None = None,
) -> PreparedBundle:
    """Clean one complete case once and atomically publish an immutable bundle."""
    try:
        limits.validate()
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    _validate_safe_id(case_id, "case_id")
    root = (repository_root or _repository_root()).resolve()
    prepared_root = _prepare_bundle_root(root, case_id)
    originals = _read_original_documents(documents, limits, prepared_root)
    profile = _profile_identity(root)
    bundle_id = _bundle_id(case_id, originals, profile)
    target = prepared_root / bundle_id

    if target.exists() or target.is_symlink():
        return _load_bundle_at(
            target,
            case_id=case_id,
            bundle_id=bundle_id,
            repository_root=root,
            reused=True,
        )

    staging = Path(
        tempfile.mkdtemp(prefix=f".{bundle_id}.staging-", dir=prepared_root)
    )
    staging.chmod(0o700)
    started = time.monotonic()
    try:
        _write_new_bundle(
            staging,
            case_id=case_id,
            bundle_id=bundle_id,
            originals=originals,
            profile=profile,
            limits=limits,
            started=started,
        )
        _load_bundle_at(
            staging,
            case_id=case_id,
            bundle_id=bundle_id,
            repository_root=root,
            reused=False,
            require_canonical_path=False,
        )
        try:
            _atomic_publish_directory(staging, target)
        except InvalidInputError:
            if not target.is_dir() or target.is_symlink():
                raise
            return _load_bundle_at(
                target,
                case_id=case_id,
                bundle_id=bundle_id,
                repository_root=root,
                reused=True,
            )
        return _load_bundle_at(
            target,
            case_id=case_id,
            bundle_id=bundle_id,
            repository_root=root,
            reused=False,
        )
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def load_prepared_bundle(
    *,
    case_id: str,
    bundle_id: str,
    repository_root: Path | None = None,
) -> PreparedBundle:
    """Resolve and fully validate one bundle under the approved prepared root."""
    _validate_safe_id(case_id, "case_id")
    if _BUNDLE_ID_RE.fullmatch(bundle_id) is None:
        raise InvalidInputError("bundle_id is invalid")
    root = (repository_root or _repository_root()).resolve()
    target = root / "experiments" / "prepared" / PROFILE_ID / case_id / bundle_id
    return _load_bundle_at(
        target,
        case_id=case_id,
        bundle_id=bundle_id,
        repository_root=root,
        reused=True,
    )


def _write_new_bundle(
    staging: Path,
    *,
    case_id: str,
    bundle_id: str,
    originals: tuple[_OriginalDocument, ...],
    profile: dict[str, Any],
    limits: RunLimits,
    started: float,
) -> None:
    documents_dir = staging / "documents"
    documents_dir.mkdir(mode=0o700)
    provenance_path = staging / "provenance.sqlite3"
    connection = sqlite3.connect(provenance_path)
    document_manifest: list[dict[str, Any]] = []
    modifier_edits: Counter[str] = Counter()
    modifier_proposals: Counter[str] = Counter()
    total_prepared_bytes = 0
    total_prepared_codepoints = 0
    try:
        _create_provenance_schema(connection)
        pipeline = build_pipeline()
        for ordinal, original in enumerate(originals):
            try:
                result = pipeline.transform(original.markdown)
            except Exception as exc:
                raise PreprocessingError(
                    f"preprocessing failed for {original.document_id}"
                ) from exc
            if result.status is not RunStatus.SUCCESS or result.output_markdown is None:
                raise PreprocessingError(
                    f"preprocessing did not succeed for {original.document_id}"
                )
            if result.errors or result.residual_proposals:
                raise PreprocessingError(
                    f"preprocessing was not stable for {original.document_id}"
                )

            prepared = result.output_markdown
            prepared_raw = prepared.encode("utf-8")
            total_prepared_bytes += len(prepared_raw)
            total_prepared_codepoints += len(prepared)
            if (
                total_prepared_bytes > limits.max_input_bytes
                or total_prepared_codepoints > limits.max_input_codepoints
            ):
                raise UnsupportedStudyScaleError(
                    "prepared input size exceeds the study envelope"
                )

            source_map = build_source_map(original.markdown, result)
            prepared_sha256 = hashlib.sha256(prepared_raw).hexdigest()
            proposal_refs = {
                (change.modifier_id, change.proposal_ref) for change in result.changes
            }
            proposals_by_modifier = Counter(
                modifier_id for modifier_id, _ in proposal_refs
            )
            edits_by_modifier = Counter(
                change.modifier_id for change in result.changes
            )
            modifier_edits.update(edits_by_modifier)
            modifier_proposals.update(proposals_by_modifier)

            prepared_path = documents_dir / f"{original.document_id}.md"
            prepared_path.write_bytes(prepared_raw)
            prepared_path.chmod(0o600)
            connection.execute(
                """INSERT INTO preprocessing_documents(
                    document_id, ordinal, original_sha256, original_byte_size,
                    original_codepoint_count, prepared_sha256, prepared_byte_size,
                    prepared_codepoint_count, status, proposal_count, edit_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'success', ?, ?)""",
                (
                    original.document_id,
                    ordinal,
                    original.sha256,
                    len(original.raw),
                    len(original.markdown),
                    prepared_sha256,
                    len(prepared_raw),
                    len(prepared),
                    len(proposal_refs),
                    len(result.changes),
                ),
            )
            connection.executemany(
                """INSERT INTO preprocessing_map_segments(
                    document_id, ordinal, prepared_start, prepared_end,
                    original_start, original_end, content_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    (
                        original.document_id,
                        segment_ordinal,
                        segment.prepared_start,
                        segment.prepared_end,
                        segment.original_start,
                        segment.original_end,
                        segment.content_sha256,
                    )
                    for segment_ordinal, segment in enumerate(source_map.segments)
                ),
            )
            document_manifest.append(
                {
                    "document_id": original.document_id,
                    "ordinal": ordinal,
                    "original_sha256": original.sha256,
                    "original_byte_size": len(original.raw),
                    "original_codepoint_count": len(original.markdown),
                    "prepared_sha256": prepared_sha256,
                    "prepared_byte_size": len(prepared_raw),
                    "prepared_codepoint_count": len(prepared),
                    "status": "success",
                    "proposal_count": len(proposal_refs),
                    "edit_count": len(result.changes),
                    "map_segment_count": len(source_map.segments),
                }
            )

        modifiers = profile["modifiers"]
        for item in modifiers:
            connection.execute(
                """INSERT INTO preprocessing_modifiers(
                    position, modifier_id, modifier_version, parameters_json,
                    applicability, proposal_count, edit_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    item["position"],
                    item["modifier_id"],
                    item["modifier_version"],
                    _json_text(item["parameters"]),
                    item["applicability"],
                    modifier_proposals[item["modifier_id"]],
                    modifier_edits[item["modifier_id"]],
                ),
            )
        metadata = {
            "bundle_schema_version": str(BUNDLE_SCHEMA_VERSION),
            "provenance_schema_version": str(PROVENANCE_SCHEMA_VERSION),
            "bundle_id": bundle_id,
            "case_id": case_id,
            "profile_id": PROFILE_ID,
            "profile_version": PROFILE_VERSION,
            "mdpolish_version": MDPOLISH_VERSION,
            "implementation_sha256": profile["implementation_sha256"],
        }
        connection.executemany(
            "INSERT INTO bundle_metadata(key, value) VALUES (?, ?)",
            sorted(metadata.items()),
        )
        connection.commit()
    finally:
        connection.close()
    provenance_path.chmod(0o600)

    elapsed = time.monotonic() - started
    manifest = {
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "provenance_schema_version": PROVENANCE_SCHEMA_VERSION,
        "bundle_id": bundle_id,
        "case_id": case_id,
        "status": "completed",
        "created_at": datetime.now(UTC).isoformat(),
        "prepare_elapsed_seconds": elapsed,
        "profile": profile,
        "document_count": len(document_manifest),
        "documents": document_manifest,
        "counts": {
            "documents": len(document_manifest),
            "proposals": sum(modifier_proposals.values()),
            "edits": sum(modifier_edits.values()),
        },
        "sizes": {
            "original_bytes": sum(len(item.raw) for item in originals),
            "original_codepoints": sum(len(item.markdown) for item in originals),
            "prepared_bytes": total_prepared_bytes,
            "prepared_codepoints": total_prepared_codepoints,
        },
        "modifiers": [
            {
                **item,
                "proposal_count": modifier_proposals[item["modifier_id"]],
                "edit_count": modifier_edits[item["modifier_id"]],
            }
            for item in profile["modifiers"]
        ],
    }
    manifest_path = staging / "manifest.json"
    manifest_path.write_bytes(_json_bytes(manifest) + b"\n")
    manifest_path.chmod(0o600)


def _load_bundle_at(
    path: Path,
    *,
    case_id: str,
    bundle_id: str,
    repository_root: Path,
    reused: bool,
    require_canonical_path: bool = True,
) -> PreparedBundle:
    canonical = (
        repository_root
        / "experiments"
        / "prepared"
        / PROFILE_ID
        / case_id
        / bundle_id
    )
    if require_canonical_path and path.absolute() != canonical.absolute():
        raise InvalidInputError("prepared bundle path is not canonical")
    if path.is_symlink() or not path.is_dir():
        raise InvalidInputError("prepared bundle does not exist as a regular directory")
    _require_private_directory(path)
    entries = {item.name for item in path.iterdir()}
    if entries != {"documents", "manifest.json", "provenance.sqlite3"}:
        raise InvalidInputError("prepared bundle contains unexpected entries")

    manifest_path = path / "manifest.json"
    provenance_path = path / "provenance.sqlite3"
    documents_dir = path / "documents"
    for file_path in (manifest_path, provenance_path):
        _require_private_file(file_path)
    _require_private_directory(documents_dir)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidInputError("prepared bundle manifest is unreadable") from exc
    if not isinstance(manifest, dict):
        raise InvalidInputError("prepared bundle manifest is invalid")
    _validate_manifest_identity(
        manifest,
        case_id=case_id,
        bundle_id=bundle_id,
        repository_root=repository_root,
    )

    document_rows = manifest.get("documents")
    modifier_rows = manifest.get("modifiers")
    if not isinstance(document_rows, list) or not isinstance(modifier_rows, list):
        raise InvalidInputError("prepared bundle manifest rows are invalid")
    expected_names = {f"{row.get('document_id')}.md" for row in document_rows}
    actual_paths = tuple(documents_dir.iterdir())
    if {item.name for item in actual_paths} != expected_names:
        raise InvalidInputError("prepared document set does not match manifest")
    for item in actual_paths:
        _require_private_file(item)

    try:
        connection = sqlite3.connect(f"file:{provenance_path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise InvalidInputError("prepared provenance database is unreadable") from exc
    try:
        connection.execute("PRAGMA query_only = ON")
        _validate_database_identity(connection, manifest)
        documents = tuple(
            _load_prepared_document(connection, documents_dir, row)
            for row in document_rows
        )
        modifiers = tuple(_load_prepared_modifier(connection, row) for row in modifier_rows)
    except (sqlite3.Error, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, InvalidInputError):
            raise
        raise InvalidInputError("prepared bundle provenance is invalid") from exc
    finally:
        connection.close()
    return PreparedBundle(
        case_id=case_id,
        bundle_id=bundle_id,
        path=path,
        profile_id=PROFILE_ID,
        profile_version=PROFILE_VERSION,
        mdpolish_version=MDPOLISH_VERSION,
        implementation_sha256=manifest["profile"]["implementation_sha256"],
        documents=documents,
        modifiers=modifiers,
        prepare_elapsed_seconds=float(manifest["prepare_elapsed_seconds"]),
        reused=reused,
    )


def _load_prepared_document(
    connection: sqlite3.Connection,
    documents_dir: Path,
    manifest_row: dict[str, Any],
) -> PreparedDocument:
    document_id = manifest_row["document_id"]
    row = connection.execute(
        """SELECT ordinal, original_sha256, original_byte_size,
                  original_codepoint_count, prepared_sha256, prepared_byte_size,
                  prepared_codepoint_count, status, proposal_count, edit_count
           FROM preprocessing_documents WHERE document_id = ?""",
        (document_id,),
    ).fetchone()
    expected = (
        manifest_row["ordinal"],
        manifest_row["original_sha256"],
        manifest_row["original_byte_size"],
        manifest_row["original_codepoint_count"],
        manifest_row["prepared_sha256"],
        manifest_row["prepared_byte_size"],
        manifest_row["prepared_codepoint_count"],
        manifest_row["status"],
        manifest_row["proposal_count"],
        manifest_row["edit_count"],
    )
    if row != expected:
        raise InvalidInputError("prepared document metadata does not match provenance")
    path = documents_dir / f"{document_id}.md"
    raw = path.read_bytes()
    try:
        prepared = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidInputError("prepared document is not valid UTF-8") from exc
    if (
        len(raw) != manifest_row["prepared_byte_size"]
        or len(prepared) != manifest_row["prepared_codepoint_count"]
        or hashlib.sha256(raw).hexdigest() != manifest_row["prepared_sha256"]
    ):
        raise InvalidInputError("prepared document content does not match manifest")
    segment_rows = connection.execute(
        """SELECT ordinal, prepared_start, prepared_end, original_start,
                  original_end, content_sha256
           FROM preprocessing_map_segments
           WHERE document_id = ? ORDER BY ordinal""",
        (document_id,),
    ).fetchall()
    if [item[0] for item in segment_rows] != list(range(len(segment_rows))):
        raise InvalidInputError("source-map segment ordinals are invalid")
    if len(segment_rows) != manifest_row["map_segment_count"]:
        raise InvalidInputError("source-map segment count does not match manifest")
    source_map = SourceMap(
        original_sha256=manifest_row["original_sha256"],
        prepared_sha256=manifest_row["prepared_sha256"],
        original_codepoints=manifest_row["original_codepoint_count"],
        prepared_codepoints=manifest_row["prepared_codepoint_count"],
        segments=tuple(
            SourceMapSegment(
                prepared_start=item[1],
                prepared_end=item[2],
                original_start=item[3],
                original_end=item[4],
                content_sha256=item[5],
            )
            for item in segment_rows
        ),
    )
    validate_persisted_source_map(source_map, prepared=prepared)
    return PreparedDocument(
        document_id=document_id,
        path=path,
        original_sha256=manifest_row["original_sha256"],
        original_byte_size=manifest_row["original_byte_size"],
        original_codepoint_count=manifest_row["original_codepoint_count"],
        prepared_sha256=manifest_row["prepared_sha256"],
        prepared_byte_size=manifest_row["prepared_byte_size"],
        prepared_codepoint_count=manifest_row["prepared_codepoint_count"],
        proposal_count=manifest_row["proposal_count"],
        edit_count=manifest_row["edit_count"],
        source_map=source_map,
    )


def _load_prepared_modifier(
    connection: sqlite3.Connection,
    manifest_row: dict[str, Any],
) -> PreparedModifier:
    row = connection.execute(
        """SELECT modifier_id, modifier_version, parameters_json, applicability,
                  proposal_count, edit_count
           FROM preprocessing_modifiers WHERE position = ?""",
        (manifest_row["position"],),
    ).fetchone()
    expected = (
        manifest_row["modifier_id"],
        manifest_row["modifier_version"],
        _json_text(manifest_row["parameters"]),
        manifest_row["applicability"],
        manifest_row["proposal_count"],
        manifest_row["edit_count"],
    )
    if row != expected:
        raise InvalidInputError("modifier metadata does not match provenance")
    return PreparedModifier(
        position=manifest_row["position"],
        modifier_id=row[0],
        modifier_version=row[1],
        parameters_json=row[2],
        applicability=row[3],
        proposal_count=row[4],
        edit_count=row[5],
    )


def _read_original_documents(
    documents: Sequence[InputDocument],
    limits: RunLimits,
    prepared_root: Path,
) -> tuple[_OriginalDocument, ...]:
    if not 2 <= len(documents) <= limits.max_documents:
        raise UnsupportedStudyScaleError("document count is outside the study envelope")
    ordered = tuple(sorted(documents, key=lambda item: item.document_id))
    document_ids = [item.document_id for item in ordered]
    if len(set(document_ids)) != len(document_ids):
        raise InvalidInputError("document_id values must be unique")
    if any(_DOCUMENT_ID_RE.fullmatch(value) is None for value in document_ids):
        raise InvalidInputError("document_id is invalid")

    originals: list[_OriginalDocument] = []
    total_bytes = 0
    total_codepoints = 0
    for document in ordered:
        try:
            path = document.path.resolve(strict=True)
        except OSError as exc:
            raise InvalidInputError(f"input {document.document_id} does not exist") from exc
        if not path.is_file() or path.is_relative_to(prepared_root):
            raise InvalidInputError(f"input {document.document_id} is not an approved file")
        try:
            raw = path.read_bytes()
            markdown = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InvalidInputError(f"input {document.document_id} is not valid UTF-8") from exc
        except OSError as exc:
            raise InvalidInputError(f"cannot read input {document.document_id}") from exc
        total_bytes += len(raw)
        total_codepoints += len(markdown)
        if (
            total_bytes > limits.max_input_bytes
            or total_codepoints > limits.max_input_codepoints
        ):
            raise UnsupportedStudyScaleError("input size exceeds the study envelope")
        originals.append(
            _OriginalDocument(
                document_id=document.document_id,
                path=path,
                raw=raw,
                markdown=markdown,
                sha256=hashlib.sha256(raw).hexdigest(),
            )
        )
    return tuple(originals)


def _profile_identity(repository_root: Path) -> dict[str, Any]:
    pipeline = build_pipeline()
    return {
        "profile_id": PROFILE_ID,
        "profile_version": PROFILE_VERSION,
        "mdpolish_version": MDPOLISH_VERSION,
        "implementation_sha256": _implementation_sha256(repository_root),
        "modifiers": [
            {
                "position": position,
                "modifier_id": modifier.modifier_id,
                "modifier_version": modifier.version,
                "parameters": _json_value(modifier.parameters),
                "applicability": modifier.applicability,
            }
            for position, modifier in enumerate(pipeline.modifiers)
        ],
    }


def _bundle_id(
    case_id: str,
    originals: tuple[_OriginalDocument, ...],
    profile: dict[str, Any],
) -> str:
    payload = {
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "case_id": case_id,
        "documents": [
            {
                "document_id": item.document_id,
                "original_sha256": item.sha256,
                "original_byte_size": len(item.raw),
                "original_codepoint_count": len(item.markdown),
            }
            for item in originals
        ],
        "profile": profile,
    }
    return hashlib.sha256(_json_bytes(payload)).hexdigest()


def _bundle_id_from_manifest(manifest: dict[str, Any]) -> str:
    rows = manifest["documents"]
    payload = {
        "bundle_schema_version": manifest["bundle_schema_version"],
        "case_id": manifest["case_id"],
        "documents": [
            {
                "document_id": item["document_id"],
                "original_sha256": item["original_sha256"],
                "original_byte_size": item["original_byte_size"],
                "original_codepoint_count": item["original_codepoint_count"],
            }
            for item in rows
        ],
        "profile": manifest["profile"],
    }
    return hashlib.sha256(_json_bytes(payload)).hexdigest()


def _validate_manifest_identity(
    manifest: dict[str, Any],
    *,
    case_id: str,
    bundle_id: str,
    repository_root: Path,
) -> None:
    if (
        manifest.get("bundle_schema_version") != BUNDLE_SCHEMA_VERSION
        or manifest.get("provenance_schema_version") != PROVENANCE_SCHEMA_VERSION
        or manifest.get("bundle_id") != bundle_id
        or manifest.get("case_id") != case_id
        or manifest.get("status") != "completed"
    ):
        raise InvalidInputError("prepared bundle manifest identity is invalid")
    if manifest.get("profile") != _profile_identity(repository_root):
        raise InvalidInputError("prepared bundle profile identity is invalid")
    if _bundle_id_from_manifest(manifest) != bundle_id:
        raise InvalidInputError("prepared bundle content identity is invalid")
    documents = manifest.get("documents")
    modifiers = manifest.get("modifiers")
    if (
        not isinstance(documents, list)
        or len(documents) != manifest.get("document_count")
        or not isinstance(modifiers, list)
        or len(modifiers) != 9
    ):
        raise InvalidInputError("prepared bundle manifest counts are invalid")
    document_ids = [item.get("document_id") for item in documents if isinstance(item, dict)]
    if (
        len(document_ids) != len(documents)
        or len(set(document_ids)) != len(document_ids)
        or any(_DOCUMENT_ID_RE.fullmatch(value or "") is None for value in document_ids)
        or [item.get("ordinal") for item in documents] != list(range(len(documents)))
    ):
        raise InvalidInputError("prepared bundle document identity is invalid")


def _validate_database_identity(
    connection: sqlite3.Connection,
    manifest: dict[str, Any],
) -> None:
    quick_check = connection.execute("PRAGMA quick_check").fetchone()
    if quick_check != ("ok",):
        raise InvalidInputError("prepared provenance database failed quick_check")
    metadata = dict(connection.execute("SELECT key, value FROM bundle_metadata"))
    expected = {
        "bundle_schema_version": str(BUNDLE_SCHEMA_VERSION),
        "provenance_schema_version": str(PROVENANCE_SCHEMA_VERSION),
        "bundle_id": manifest["bundle_id"],
        "case_id": manifest["case_id"],
        "profile_id": PROFILE_ID,
        "profile_version": PROFILE_VERSION,
        "mdpolish_version": MDPOLISH_VERSION,
        "implementation_sha256": manifest["profile"]["implementation_sha256"],
    }
    if metadata != expected:
        raise InvalidInputError("prepared provenance identity is invalid")
    counts = {
        "documents": connection.execute(
            "SELECT COUNT(*) FROM preprocessing_documents"
        ).fetchone()[0],
        "modifiers": connection.execute(
            "SELECT COUNT(*) FROM preprocessing_modifiers"
        ).fetchone()[0],
    }
    if counts != {
        "documents": manifest["document_count"],
        "modifiers": len(manifest["modifiers"]),
    }:
        raise InvalidInputError("prepared provenance row counts are invalid")


def _create_provenance_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE bundle_metadata(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        ) WITHOUT ROWID;
        CREATE TABLE preprocessing_documents(
            document_id TEXT PRIMARY KEY,
            ordinal INTEGER NOT NULL UNIQUE,
            original_sha256 TEXT NOT NULL,
            original_byte_size INTEGER NOT NULL CHECK(original_byte_size >= 0),
            original_codepoint_count INTEGER NOT NULL CHECK(original_codepoint_count >= 0),
            prepared_sha256 TEXT NOT NULL,
            prepared_byte_size INTEGER NOT NULL CHECK(prepared_byte_size >= 0),
            prepared_codepoint_count INTEGER NOT NULL CHECK(prepared_codepoint_count >= 0),
            status TEXT NOT NULL CHECK(status = 'success'),
            proposal_count INTEGER NOT NULL CHECK(proposal_count >= 0),
            edit_count INTEGER NOT NULL CHECK(edit_count >= 0)
        ) WITHOUT ROWID;
        CREATE TABLE preprocessing_modifiers(
            position INTEGER PRIMARY KEY,
            modifier_id TEXT NOT NULL UNIQUE,
            modifier_version TEXT NOT NULL,
            parameters_json TEXT NOT NULL,
            applicability TEXT NOT NULL,
            proposal_count INTEGER NOT NULL CHECK(proposal_count >= 0),
            edit_count INTEGER NOT NULL CHECK(edit_count >= 0)
        );
        CREATE TABLE preprocessing_map_segments(
            document_id TEXT NOT NULL REFERENCES preprocessing_documents(document_id),
            ordinal INTEGER NOT NULL,
            prepared_start INTEGER NOT NULL CHECK(prepared_start >= 0),
            prepared_end INTEGER NOT NULL CHECK(prepared_end > prepared_start),
            original_start INTEGER NOT NULL CHECK(original_start >= 0),
            original_end INTEGER NOT NULL CHECK(original_end > original_start),
            content_sha256 TEXT NOT NULL,
            PRIMARY KEY(document_id, ordinal)
        ) WITHOUT ROWID;
        """
    )


def _prepare_bundle_root(repository_root: Path, case_id: str) -> Path:
    experiments_root = repository_root / "experiments"
    profile_root = experiments_root / "prepared" / PROFILE_ID
    case_root = profile_root / case_id
    if experiments_root.is_symlink():
        raise InvalidInputError("experiment root must not be a symlink")
    try:
        case_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InvalidInputError("cannot prepare bundle root") from exc
    current = experiments_root
    for part in ("prepared", PROFILE_ID, case_id):
        current = current / part
        if current.is_symlink() or not current.is_dir():
            raise InvalidInputError("prepared bundle root contains a symlink")
        current.chmod(0o700)
    return case_root


def _require_private_file(path: Path) -> None:
    try:
        file_stat = path.lstat()
    except OSError as exc:
        raise InvalidInputError("prepared bundle file is unavailable") from exc
    if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_mode & 0o077:
        raise InvalidInputError("prepared bundle file is not private and regular")


def _require_private_directory(path: Path) -> None:
    try:
        directory_stat = path.lstat()
    except OSError as exc:
        raise InvalidInputError("prepared bundle directory is unavailable") from exc
    if not stat.S_ISDIR(directory_stat.st_mode) or directory_stat.st_mode & 0o077:
        raise InvalidInputError("prepared bundle directory is not private and regular")


def _atomic_publish_directory(source: Path, target: Path) -> None:
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is None:
        raise ResultInvariantError("atomic no-replace publication is unavailable")
    renameat2.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    renameat2.restype = ctypes.c_int
    result = renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1)
    if result == 0:
        return
    error_number = ctypes.get_errno()
    if error_number in {errno.EEXIST, errno.ENOTEMPTY}:
        raise InvalidInputError("prepared bundle already exists")
    if error_number in {errno.ENOSYS, errno.EINVAL}:
        if target.exists() or target.is_symlink():
            raise InvalidInputError("prepared bundle already exists")
        try:
            source.rename(target)
        except FileExistsError as exc:
            raise InvalidInputError("prepared bundle already exists") from exc
        return
    raise OSError(error_number, os.strerror(error_number))


def _implementation_sha256(repository_root: Path) -> str:
    root = repository_root / "src" / "govdoc_compare" / "preprocessing"
    files = [repository_root / "pyproject.toml", *sorted(root.rglob("*.py"))]
    if not files[0].is_file() or len(files) < 2:
        raise ResultInvariantError("preprocessing implementation files are unavailable")
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(repository_root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def _json_value(value: object) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _json_text(value: object) -> str:
    return _json_bytes(value).decode("utf-8")


def _json_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _validate_safe_id(value: str, name: str) -> None:
    if _SAFE_ID_RE.fullmatch(value) is None:
        raise InvalidInputError(f"{name} is invalid")


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[3]
