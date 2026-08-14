"""Command-line entry point for the local result viewer."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from govdoc_compare.viewer.catalog import CatalogError, ResultCatalog
from govdoc_compare.viewer.document_labels import DocumentLabelResolver
from govdoc_compare.viewer.server import create_server


def main() -> int:
    repository_root = Path(__file__).resolve().parents[3]
    approved_results_root = repository_root / "experiments" / "results"
    default_static_root = repository_root / "viewer-ui" / "dist"
    parser = argparse.ArgumentParser(description="本地只读 compare 结果查看器")
    parser.add_argument(
        "--results-root", type=Path, default=approved_results_root
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=(
            Path(value)
            if (value := os.environ.get("GOVDOC_COMPARE_DATA_ROOT"))
            else None
        ),
        help="可选：真实 compare 测试集根目录，仅用于解析输入 Markdown 文件名",
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        requested_root = args.results_root.resolve(strict=True)
        if requested_root != approved_results_root.resolve(strict=True):
            parser.error("results root 必须是仓库内 experiments/results")
        catalog = ResultCatalog(requested_root)
        label_resolver = (
            DocumentLabelResolver(args.data_root) if args.data_root is not None else None
        )
        server = create_server(
            catalog,
            default_static_root,
            port=args.port,
            label_resolver=label_resolver,
        )
    except (CatalogError, OSError, ValueError) as error:
        parser.error(str(error))
    host, port = server.server_address[:2]
    print(f"只读结果查看器：http://{host}:{port}")
    print("按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
