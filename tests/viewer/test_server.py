from __future__ import annotations

import hashlib
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.document_labels import DocumentLabelResolver
from govdoc_compare.viewer.server import create_server
from tests.viewer.support import create_completed_run, create_segment_run


def test_server_exposes_get_only_api_without_sensitive_manifest_data(tmp_path) -> None:
    results = tmp_path / "results"
    create_completed_run(results)
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<main>viewer</main>", encoding="utf-8")
    server = create_server(ResultCatalog(results), static, port=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urlopen(f"{base}/api/runs", timeout=5) as response:
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["Access-Control-Allow-Origin"] is None
            runs = json.loads(response.read())
        assert runs["items"][0]["case_id"] == "synthetic-viewer"

        with urlopen(f"{base}/api/runs/sample-run", timeout=5) as response:
            overview_text = response.read().decode("utf-8")
        assert "secret-document-digest" not in overview_text
        assert "physical_memory_bytes" not in overview_text
        assert json.loads(overview_text)["document_labels"] == {}

        with urlopen(
            f"{base}/api/runs/sample-run/groups?category=similar&page_size=20",
            timeout=5,
        ) as response:
            group_page = json.loads(response.read())
        assert group_page["items"][0]["group_id"] == "similar-000001"

        with urlopen(
            f"{base}/api/runs/sample-run/groups/similar/similar-000001",
            timeout=5,
        ) as response:
            detail = json.loads(response.read())
        assert detail["members"][1]["evidence"]["threshold"] == 10

        request = Request(f"{base}/api/runs", method="POST", data=b"{}")
        try:
            urlopen(request, timeout=5)
            raise AssertionError("POST should fail")
        except HTTPError as error:
            assert error.code == 405
            assert error.headers["Allow"] == "GET, HEAD, OPTIONS"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_server_returns_only_matched_document_basenames(tmp_path) -> None:
    results = tmp_path / "results"
    run = create_completed_run(results)
    data_root = tmp_path / "private-data"
    uploads = data_root / "synthetic-viewer" / "uploads"
    uploads.mkdir(parents=True)
    source = uploads / "真实输入甲.md"
    source.write_bytes(b"first input")
    digest = hashlib.sha256(b"first input").hexdigest()
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["documents"] = [
        {
            "document_id": "d0001",
            "sha256": digest,
            "path": "/customer/private/input.md",
        }
    ]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<main>viewer</main>", encoding="utf-8")
    server = create_server(
        ResultCatalog(results),
        static,
        port=0,
        label_resolver=DocumentLabelResolver(data_root),
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urlopen(f"{base}/api/runs/sample-run", timeout=5) as response:
            overview_text = response.read().decode("utf-8")
        overview = json.loads(overview_text)
        assert overview["document_labels"] == {"d0001": "真实输入甲.md"}
        assert str(data_root) not in overview_text
        assert digest not in overview_text
        assert "/customer/private/input.md" not in overview_text
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_server_rejects_invalid_query_and_serves_spa(tmp_path) -> None:
    results = tmp_path / "results"
    create_completed_run(results)
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<main>viewer</main>", encoding="utf-8")
    server = create_server(ResultCatalog(results), static, port=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        try:
            urlopen(
                f"{base}/api/runs/sample-run/groups?category=bad&page_size=20",
                timeout=5,
            )
            raise AssertionError("invalid category should fail")
        except HTTPError as error:
            assert error.code == 400
        with urlopen(f"{base}/runs/sample-run", timeout=5) as response:
            assert response.read() == b"<main>viewer</main>"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_server_exposes_read_only_segment_page_and_detail(tmp_path) -> None:
    results = tmp_path / "results"
    run = create_segment_run(results)
    database = run / "result.sqlite3"
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<main>viewer</main>", encoding="utf-8")
    server = create_server(ResultCatalog(results), static, port=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    run_id = "structured-simhash%3Asegment-run"
    pair = "left_document_id=d0001&right_document_id=d0002"
    try:
        with urlopen(f"{base}/api/runs/{run_id}", timeout=5) as response:
            overview = json.loads(response.read())
        assert overview["documents"] == [
            {"document_id": "d0001", "ordinal": 0},
            {"document_id": "d0002", "ordinal": 1},
        ]

        with urlopen(
            f"{base}/api/runs/{run_id}/segments?category=similar&{pair}"
            "&page=1&page_size=20&sort=source",
            timeout=5,
        ) as response:
            page = json.loads(response.read())
        assert page["total"] == 1
        assert page["items"][0]["unit_count"] == 2
        assert page["items"][0]["track_count"] == 2

        segment_id = page["items"][0]["segment_id"]
        with urlopen(
            f"{base}/api/runs/{run_id}/segments/similar/{segment_id}?{pair}",
            timeout=5,
        ) as response:
            detail = json.loads(response.read())
        assert detail["active_track"]["locations"]["total"] == 1
        assert detail["active_track"]["units"][1]["primary_value"] == 8
        assert detail["active_track"]["locations"]["items"][0]["units"][0][
            "left_occurrence"
        ]["source_spans"]
        other_track_id = detail["tracks"][1]["track_id"]
        with urlopen(
            f"{base}/api/runs/{run_id}/segments/similar/{segment_id}?{pair}"
            f"&track_id={other_track_id}",
            timeout=5,
        ) as response:
            other = json.loads(response.read())
        assert other["active_track"]["track_id"] == other_track_id
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
