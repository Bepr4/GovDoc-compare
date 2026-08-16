"""Loopback-only HTTP server for the read-only result viewer."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sqlite3
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from govdoc_compare.viewer.catalog import CatalogError, ResultCatalog
from govdoc_compare.viewer.document_labels import DocumentLabelResolver
from govdoc_compare.viewer.queries import ViewerQueries, ViewerQueryError


_SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


class ViewerHTTPServer(ThreadingHTTPServer):
    """HTTP server carrying immutable viewer dependencies."""

    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        catalog: ResultCatalog,
        static_root: Path,
        label_resolver: DocumentLabelResolver | None = None,
    ) -> None:
        if server_address[0] not in {"127.0.0.1", "::1"}:
            raise ValueError("viewer must bind to a loopback address")
        if static_root.is_symlink() or not static_root.is_dir():
            raise ValueError("viewer UI build does not exist")
        self.catalog = catalog
        self.static_root = static_root.resolve(strict=True)
        self.label_resolver = label_resolver
        super().__init__(server_address, ViewerRequestHandler)


class ViewerRequestHandler(BaseHTTPRequestHandler):
    """Serve a small GET-only API and the pre-built single-page UI."""

    server: ViewerHTTPServer

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        self._dispatch(send_body=True)

    def do_HEAD(self) -> None:  # noqa: N802 - stdlib handler API
        self._dispatch(send_body=False)

    def do_OPTIONS(self) -> None:  # noqa: N802 - stdlib handler API
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Allow", "GET, HEAD, OPTIONS")
        self._send_security_headers()
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        self._method_not_allowed()

    def do_PUT(self) -> None:  # noqa: N802 - stdlib handler API
        self._method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802 - stdlib handler API
        self._method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802 - stdlib handler API
        self._method_not_allowed()

    def log_message(self, format: str, *args: object) -> None:
        """Do not put run IDs, queries, or text-bearing URLs in terminal logs."""

    def _dispatch(self, *, send_body: bool) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/") or parsed.path == "/api":
            self._serve_api(parsed.path, parse_qs(parsed.query), send_body)
        else:
            self._serve_static(parsed.path, send_body)

    def _serve_api(
        self,
        path: str,
        query: dict[str, list[str]],
        send_body: bool,
    ) -> None:
        try:
            segments = _decode_segments(path)
            if segments == ["api", "runs"]:
                payload = self.server.catalog.list_runs(
                    page=_query_int(query, "page", 1),
                    page_size=_query_int(query, "page_size", 50),
                )
                self._send_json(HTTPStatus.OK, payload, send_body)
                return
            if len(segments) >= 3 and segments[:2] == ["api", "runs"]:
                run_id = segments[2]
                if len(segments) == 3:
                    self._send_json(
                        HTTPStatus.OK, self._run_overview(run_id), send_body
                    )
                    return
                if len(segments) == 4 and segments[3] == "groups":
                    payload = self._group_page(run_id, query)
                    self._send_json(HTTPStatus.OK, payload, send_body)
                    return
                if len(segments) == 6 and segments[3] == "groups":
                    payload = self._group_detail(
                        run_id, segments[4], segments[5]
                    )
                    self._send_json(HTTPStatus.OK, payload, send_body)
                    return
                if len(segments) == 4 and segments[3] == "context":
                    payload = self._context(run_id, query)
                    self._send_json(HTTPStatus.OK, payload, send_body)
                    return
            self._send_error(HTTPStatus.NOT_FOUND, "接口不存在", send_body)
        except KeyError:
            self._send_error(HTTPStatus.NOT_FOUND, "结果不存在", send_body)
        except (CatalogError, ViewerQueryError, ValueError) as error:
            self._send_error(HTTPStatus.BAD_REQUEST, str(error), send_body)
        except (OSError, json.JSONDecodeError, socket.error, sqlite3.Error):
            self._send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "读取结果失败", send_body)

    def _run_overview(self, run_id: str) -> dict[str, Any]:
        record = self.server.catalog.get_record(run_id)
        manifest = self.server.catalog.read_safe_manifest(run_id)
        reader = self._open_queries(run_id)
        try:
            counts = reader.counts()
        finally:
            reader.close()
        document_labels: dict[str, str] = {}
        if self.server.label_resolver is not None and record.case_id is not None:
            document_labels = self.server.label_resolver.resolve(
                record.case_id,
                self.server.catalog.read_document_digests(run_id),
            )
        return {
            "run": record.as_dict(),
            "comparison_runs": self.server.catalog.comparison_runs(run_id),
            "manifest": manifest,
            "database_counts": counts,
            "document_labels": document_labels,
        }

    def _group_page(
        self, run_id: str, query: dict[str, list[str]]
    ) -> dict[str, Any]:
        reader = self._open_queries(run_id)
        try:
            return reader.fetch_group_page(
                _query_string(query, "category", "exact"),
                page=_query_int(query, "page", 1),
                page_size=_query_int(query, "page_size", 50),
                min_length=_query_int(query, "min_length", 0),
                min_documents=_query_int(query, "min_documents", 2),
                sort=_query_string(query, "sort", "default"),
            )
        finally:
            reader.close()

    def _group_detail(
        self, run_id: str, category: str, group_id: str
    ) -> dict[str, Any]:
        reader = self._open_queries(run_id)
        try:
            return reader.fetch_group_detail(category, group_id)
        finally:
            reader.close()

    def _context(
        self, run_id: str, query: dict[str, list[str]]
    ) -> dict[str, Any]:
        document_id = _required_query_string(query, "document_id")
        reader = self._open_queries(run_id)
        try:
            return reader.fetch_context(
                document_id,
                _query_int(query, "block_index"),
                radius=_query_int(query, "radius", 2),
                expanded_block=_optional_query_int(query, "expanded_block"),
                occurrence_id=_optional_query_int(query, "occurrence_id"),
            )
        finally:
            reader.close()

    def _open_queries(self, run_id: str) -> ViewerQueries:
        run_dir = self.server.catalog.resolve_run(run_id)
        return ViewerQueries(run_dir / "result.sqlite3")

    def _serve_static(self, request_path: str, send_body: bool) -> None:
        if request_path == "/" or not request_path.startswith("/assets/"):
            target = self.server.static_root / "index.html"
        else:
            relative = request_path.removeprefix("/")
            target = self.server.static_root / relative
            if ".." in Path(relative).parts:
                self._send_error(HTTPStatus.NOT_FOUND, "资源不存在", send_body)
                return
        if target.is_symlink() or not target.is_file():
            self._send_error(HTTPStatus.NOT_FOUND, "资源不存在", send_body)
            return
        resolved = target.resolve(strict=True)
        if self.server.static_root not in resolved.parents:
            self._send_error(HTTPStatus.NOT_FOUND, "资源不存在", send_body)
            return
        content_type = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
        }.get(resolved.suffix, "application/octet-stream")
        body = resolved.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def _send_json(self, status: HTTPStatus, payload: Any, send_body: bool) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        if send_body:
            self.wfile.write(body)

    def _send_error(self, status: HTTPStatus, message: str, send_body: bool) -> None:
        self._send_json(status, {"error": message}, send_body)

    def _method_not_allowed(self) -> None:
        body = json.dumps({"error": "只读查看器不接受写请求"}, ensure_ascii=False).encode(
            "utf-8"
        )
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "GET, HEAD, OPTIONS")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_security_headers(self) -> None:
        for name, value in _SECURITY_HEADERS.items():
            self.send_header(name, value)


def create_server(
    catalog: ResultCatalog,
    static_root: Path,
    *,
    port: int = 8765,
    label_resolver: DocumentLabelResolver | None = None,
) -> ViewerHTTPServer:
    if not 0 <= port <= 65535:
        raise ValueError("invalid port")
    return ViewerHTTPServer(
        ("127.0.0.1", port),
        catalog,
        static_root,
        label_resolver,
    )


def _decode_segments(path: str) -> list[str]:
    decoded = [unquote(segment) for segment in path.split("/") if segment]
    if any(not segment or "/" in segment or segment in {".", ".."} for segment in decoded):
        raise ValueError("invalid path")
    return decoded


def _query_string(
    query: dict[str, list[str]], name: str, default: str
) -> str:
    values = query.get(name)
    if values is None:
        return default
    if len(values) != 1 or not values[0]:
        raise ValueError(f"invalid {name}")
    return values[0]


def _required_query_string(query: dict[str, list[str]], name: str) -> str:
    values = query.get(name)
    if values is None or len(values) != 1 or not values[0]:
        raise ValueError(f"missing {name}")
    return values[0]


def _query_int(
    query: dict[str, list[str]], name: str, default: int | None = None
) -> int:
    values = query.get(name)
    if values is None:
        if default is None:
            raise ValueError(f"missing {name}")
        return default
    if len(values) != 1:
        raise ValueError(f"invalid {name}")
    try:
        return int(values[0])
    except ValueError as error:
        raise ValueError(f"invalid {name}") from error


def _optional_query_int(
    query: dict[str, list[str]], name: str
) -> int | None:
    values = query.get(name)
    if values is None:
        return None
    if len(values) != 1:
        raise ValueError(f"invalid {name}")
    try:
        return int(values[0])
    except ValueError as error:
        raise ValueError(f"invalid {name}") from error
