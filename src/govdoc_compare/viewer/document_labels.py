"""Resolve real Markdown basenames without exposing paths or document digests."""

from __future__ import annotations

import hashlib
from pathlib import Path
import threading
from typing import Mapping


class DocumentLabelResolver:
    """Match manifest digests to read-only source basenames, cached per case."""

    def __init__(self, data_root: Path) -> None:
        if not data_root.is_dir():
            raise ValueError("data root does not exist")
        self.data_root = data_root.resolve(strict=True)
        self._case_cache: dict[str, dict[str, str | None]] = {}
        self._lock = threading.Lock()

    def resolve(
        self,
        case_id: str,
        document_digests: Mapping[str, str],
    ) -> dict[str, str]:
        if not document_digests:
            return {}
        digest_labels = self._labels_by_digest(case_id)
        return {
            document_id: label
            for document_id, digest in document_digests.items()
            if (label := digest_labels.get(digest)) is not None
        }

    def _labels_by_digest(self, case_id: str) -> dict[str, str | None]:
        with self._lock:
            cached = self._case_cache.get(case_id)
            if cached is not None:
                return cached
            labels = self._scan_case(case_id)
            self._case_cache[case_id] = labels
            return labels

    def _scan_case(self, case_id: str) -> dict[str, str | None]:
        uploads = self.data_root / case_id / "uploads"
        try:
            resolved_uploads = uploads.resolve(strict=True)
        except OSError:
            return {}
        if not resolved_uploads.is_dir() or not resolved_uploads.is_relative_to(
            self.data_root
        ):
            return {}
        labels: dict[str, str | None] = {}
        try:
            paths = sorted(resolved_uploads.iterdir(), key=lambda path: path.name)
            for path in paths:
                if path.is_symlink() or not path.is_file() or path.suffix != ".md":
                    continue
                digest = _sha256(path)
                labels[digest] = path.name if digest not in labels else None
        except OSError:
            return {}
        return labels


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
