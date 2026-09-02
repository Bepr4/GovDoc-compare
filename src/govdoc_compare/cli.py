"""Explicit local CLI for the compare research candidate."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from govdoc_compare.config import (
    HybridTableProseConfig,
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
)
from govdoc_compare.errors import (
    BudgetExceededError,
    CompareError,
    InvalidInputError,
    UnsupportedStudyScaleError,
)
from govdoc_compare.models import InputDocument
from govdoc_compare.pipeline import run_compare
from govdoc_compare.preprocessing.bundle import (
    load_prepared_bundle,
    prepare_documents,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="govdoc-compare")
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare_parser = subparsers.add_parser(
        "prepare", help="prepare one immutable GovDoc Markdown case bundle"
    )
    prepare_parser.add_argument("--case-id", required=True)
    prepare_parser.add_argument(
        "--preprocessing-profile",
        required=True,
        choices=("govdoc-v1",),
    )
    prepare_parser.add_argument(
        "--input",
        action="append",
        required=True,
        metavar="DOCUMENT_ID=PATH",
        help="repeat for every input document",
    )
    run_parser = subparsers.add_parser(
        "run", help="run one anonymous Markdown comparison"
    )
    run_parser.add_argument("--case-id", required=True)
    run_parser.add_argument(
        "--algorithm",
        required=True,
        choices=("structured-simhash", "local-reuse", "hybrid-table-prose"),
    )
    run_parser.add_argument("--comparison-id", required=True)
    run_parser.add_argument(
        "--preprocessing-profile",
        required=True,
        choices=("none", "govdoc-v1"),
    )
    run_parser.add_argument(
        "--input",
        action="append",
        metavar="DOCUMENT_ID=PATH",
        help="repeat for every input document",
    )
    run_parser.add_argument("--prepared-bundle")
    run_parser.add_argument("--output", required=True, type=Path)
    run_parser.add_argument("--hamming-threshold", type=int)
    run_parser.add_argument("--stream-scope", choices=("all", "prose"))
    run_parser.add_argument("--kgram-chars", type=int)
    run_parser.add_argument("--window-hashes", type=int)
    run_parser.add_argument("--min-match-chars", type=int)
    run_parser.add_argument("--max-seed-gap-chars", type=int)
    run_parser.add_argument("--max-diagonal-drift-chars", type=int)
    run_parser.add_argument("--alignment-band-chars", type=int)
    run_parser.add_argument("--max-edit-ratio", type=float)
    run_parser.add_argument("--max-seed-pair-product-per-key", type=int)
    run_parser.add_argument("--max-seed-pairs", type=int)
    run_parser.add_argument("--max-alignment-candidates", type=int)
    timeout_group = run_parser.add_mutually_exclusive_group()
    timeout_group.add_argument(
        "--timeout-seconds",
        type=float,
        default=RunLimits().timeout_seconds,
    )
    timeout_group.add_argument("--no-timeout", action="store_true")
    run_parser.add_argument("--no-result-byte-limit", action="store_true")
    run_parser.add_argument("--max-blocks", type=int, default=RunLimits().max_blocks)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "prepare":
            documents = [_parse_input(value) for value in args.input]
            bundle = prepare_documents(
                documents,
                case_id=args.case_id,
                limits=RunLimits(),
            )
            print(
                json.dumps(
                    {
                        "case_id": bundle.case_id,
                        "preprocessing_profile": bundle.profile_id,
                        "bundle_id": bundle.bundle_id,
                        "bundle_path": str(bundle.path),
                        "status": "reused" if bundle.reused else "completed",
                        "document_count": len(bundle.documents),
                        "prepare_elapsed_seconds": bundle.prepare_elapsed_seconds,
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        algorithm = _algorithm_config(args, parser)
        if args.preprocessing_profile == "none":
            if not args.input or args.prepared_bundle is not None:
                raise InvalidInputError(
                    "none preprocessing requires --input and rejects --prepared-bundle"
                )
            documents: list[InputDocument] | None = [
                _parse_input(value) for value in args.input
            ]
            bundle = None
        else:
            if args.input or args.prepared_bundle is None:
                raise InvalidInputError(
                    "govdoc-v1 requires --prepared-bundle and rejects --input"
                )
            documents = None
            bundle = load_prepared_bundle(
                case_id=args.case_id,
                bundle_id=args.prepared_bundle,
            )
        summary = run_compare(
            documents,
            args.output,
            case_id=args.case_id,
            comparison_id=args.comparison_id,
            limits=RunLimits(
                max_blocks=args.max_blocks,
                max_result_bytes=(
                    None if args.no_result_byte_limit else RunLimits().max_result_bytes
                ),
                timeout_seconds=None if args.no_timeout else args.timeout_seconds,
            ),
            algorithm=algorithm,
            preprocessing_profile=args.preprocessing_profile,
            prepared_bundle=bundle,
        )
    except InvalidInputError as exc:
        _print_error(exc)
        return 2
    except UnsupportedStudyScaleError as exc:
        _print_error(exc)
        return 3
    except BudgetExceededError as exc:
        _print_error(exc)
        return 4
    except CompareError as exc:
        _print_error(exc)
        return 5

    print(
        json.dumps(
            {
                "case_id": summary.case_id,
                "comparison_id": args.comparison_id,
                "algorithm_id": args.algorithm,
                "status": summary.status,
                "output": str(summary.output_dir),
                "counts": dict(summary.counts),
                "preprocessing_profile": args.preprocessing_profile,
                **(
                    {"prepared_bundle_id": bundle.bundle_id}
                    if bundle is not None
                    else {}
                ),
            },
            ensure_ascii=False,
        )
    )
    return 0


def _parse_input(value: str) -> InputDocument:
    document_id, separator, path = value.partition("=")
    if not separator or not document_id or not path:
        raise InvalidInputError("input must use DOCUMENT_ID=PATH")
    return InputDocument(document_id=document_id, path=Path(path))


def _algorithm_config(args: argparse.Namespace, parser: argparse.ArgumentParser):
    local_numeric_names = (
        "kgram_chars",
        "window_hashes",
        "min_match_chars",
        "max_seed_gap_chars",
        "max_diagonal_drift_chars",
        "alignment_band_chars",
        "max_edit_ratio",
        "max_seed_pair_product_per_key",
        "max_seed_pairs",
        "max_alignment_candidates",
    )
    local_names = ("stream_scope", *local_numeric_names)
    if args.algorithm == "structured-simhash":
        supplied_local = [name for name in local_names if getattr(args, name) is not None]
        if supplied_local:
            parser.error("local-reuse parameters cannot be used with structured-simhash")
        return StructuredSimHashConfig(
            hamming_threshold=(
                args.hamming_threshold
                if args.hamming_threshold is not None
                else StructuredSimHashConfig().hamming_threshold
            )
        )
    if args.algorithm == "local-reuse":
        if args.hamming_threshold is not None:
            parser.error("--hamming-threshold cannot be used with local-reuse")
        missing = [name for name in local_names if getattr(args, name) is None]
        if missing:
            flags = ", ".join(f"--{name.replace('_', '-')}" for name in missing)
            parser.error(f"local-reuse requires explicit parameters: {flags}")
        return LocalReuseConfig(**{name: getattr(args, name) for name in local_names})

    if args.stream_scope is not None:
        parser.error("--stream-scope cannot be used with hybrid-table-prose")
    missing = [
        name
        for name in ("hamming_threshold", *local_numeric_names)
        if getattr(args, name) is None
    ]
    if missing:
        flags = ", ".join(f"--{name.replace('_', '-')}" for name in missing)
        parser.error(f"hybrid-table-prose requires explicit parameters: {flags}")
    return HybridTableProseConfig(
        table=StructuredSimHashConfig(hamming_threshold=args.hamming_threshold),
        prose=LocalReuseConfig(
            stream_scope="prose",
            **{name: getattr(args, name) for name in local_numeric_names},
        ),
    )


def _print_error(error: CompareError) -> None:
    print(f"{type(error).__name__}: {error}", file=sys.stderr)
