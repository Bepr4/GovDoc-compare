from __future__ import annotations

import hashlib
import json

from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.document_labels import DocumentLabelResolver
from tests.viewer.support import create_completed_run


def test_document_labels_match_manifest_digests_without_returning_paths(tmp_path) -> None:
    results = tmp_path / "results"
    run = create_completed_run(results)
    data_root = tmp_path / "data"
    uploads = data_root / "synthetic-viewer" / "uploads"
    uploads.mkdir(parents=True)
    contents = {
        "真实文档甲.md": b"first input",
        "真实文档乙.md": b"second input",
    }
    for name, content in contents.items():
        (uploads / name).write_bytes(content)
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["documents"] = [
        {
            "document_id": "d0001",
            "sha256": hashlib.sha256(contents["真实文档甲.md"]).hexdigest(),
        },
        {
            "document_id": "d0002",
            "sha256": hashlib.sha256(contents["真实文档乙.md"]).hexdigest(),
        },
    ]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    catalog = ResultCatalog(results)

    labels = DocumentLabelResolver(data_root).resolve(
        "synthetic-viewer",
        catalog.read_document_digests("sample-run"),
    )

    assert labels == {
        "d0001": "真实文档甲.md",
        "d0002": "真实文档乙.md",
    }
    assert all("/" not in label for label in labels.values())


def test_document_labels_do_not_guess_duplicate_or_symlinked_inputs(tmp_path) -> None:
    data_root = tmp_path / "data"
    uploads = data_root / "case-1" / "uploads"
    uploads.mkdir(parents=True)
    content = b"same input"
    digest = hashlib.sha256(content).hexdigest()
    (uploads / "one.md").write_bytes(content)
    (uploads / "two.md").write_bytes(content)
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"outside")
    (uploads / "linked.md").symlink_to(outside)

    labels = DocumentLabelResolver(data_root).resolve(
        "case-1",
        {"d0001": digest, "d0002": hashlib.sha256(b"outside").hexdigest()},
    )

    assert labels == {}
