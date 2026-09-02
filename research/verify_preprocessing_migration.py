"""Verify the migrated GovDoc profile against frozen pilot outputs."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
import hashlib
import json
from pathlib import Path
import time
from typing import Protocol

from mdpolish import RunStatus

from govdoc_compare.preprocessing.profile import build_pipeline
from research.benchmark import CASES, discover_documents


class _Digest(Protocol):
    def update(self, data: bytes) -> object: ...


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--expected-cleaned-root", type=Path, required=True)
    args = parser.parse_args(argv)

    inputs = _read_inputs(args.data_root)
    input_digest = _aggregate_digest(inputs)
    output_digest = hashlib.sha256()
    modifier_edits: Counter[str] = Counter()
    proposal_keys: set[tuple[str, str, str, object]] = set()
    output_bytes = 0
    output_codepoints = 0
    started = time.monotonic()

    for case_id in CASES:
        case_started = time.monotonic()
        case_documents = [item for item in inputs if item[0] == case_id]
        for _, document_id, path, raw in case_documents:
            source = raw.decode("utf-8")
            result = build_pipeline().transform(source)
            if result.status is not RunStatus.SUCCESS:
                raise RuntimeError(
                    f"{case_id}/{document_id} preprocessing status is {result.status.value}"
                )
            if result.residual_proposals:
                raise RuntimeError(f"{case_id}/{document_id} has residual proposals")
            if result.output_markdown is None:
                raise RuntimeError(f"{case_id}/{document_id} has no successful output")

            prepared = result.output_markdown.encode("utf-8")
            expected_path = args.expected_cleaned_root / case_id / "uploads" / path.name
            if prepared != expected_path.read_bytes():
                raise RuntimeError(f"{case_id}/{document_id} differs from frozen output")

            relative = Path(case_id) / "uploads" / path.name
            _update_aggregate(output_digest, relative, prepared)
            output_bytes += len(prepared)
            output_codepoints += len(result.output_markdown)
            for change in result.changes:
                modifier_edits[change.modifier_id] += 1
                proposal_keys.add(
                    (case_id, document_id, change.modifier_id, change.proposal_ref)
                )

        print(
            json.dumps(
                {
                    "event": "case_verified",
                    "case_id": case_id,
                    "document_count": len(case_documents),
                    "elapsed_seconds": round(time.monotonic() - case_started, 3),
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            flush=True,
        )

    if _aggregate_digest(_read_inputs(args.data_root)) != input_digest:
        raise RuntimeError("read-only input digest changed during verification")

    print(
        json.dumps(
            {
                "event": "migration_verified",
                "document_count": len(inputs),
                "input_aggregate_sha256": input_digest,
                "output_aggregate_sha256": output_digest.hexdigest(),
                "output_bytes": output_bytes,
                "output_codepoints": output_codepoints,
                "proposal_count": len(proposal_keys),
                "edit_count": sum(modifier_edits.values()),
                "modifier_edits": dict(sorted(modifier_edits.items())),
                "elapsed_seconds": round(time.monotonic() - started, 3),
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        flush=True,
    )
    return 0


def _read_inputs(
    data_root: Path,
) -> list[tuple[str, str, Path, bytes]]:
    inputs: list[tuple[str, str, Path, bytes]] = []
    for case_id in CASES:
        for document in discover_documents(data_root, case_id):
            inputs.append(
                (case_id, document.document_id, document.path, document.path.read_bytes())
            )
    return inputs


def _aggregate_digest(inputs: list[tuple[str, str, Path, bytes]]) -> str:
    digest = hashlib.sha256()
    for case_id, _, path, raw in inputs:
        _update_aggregate(digest, Path(case_id) / "uploads" / path.name, raw)
    return digest.hexdigest()


def _update_aggregate(digest: _Digest, relative: Path, raw: bytes) -> None:
    digest.update(relative.as_posix().encode("utf-8"))
    digest.update(b"\0")
    digest.update(hashlib.sha256(raw).digest())
    digest.update(b"\0")


if __name__ == "__main__":
    raise SystemExit(main())
