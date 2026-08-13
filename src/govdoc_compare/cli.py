"""Explicit local CLI for the compare research baseline."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from govdoc_compare.config import CompareConfig
from govdoc_compare.errors import (
    BudgetExceededError,
    CompareError,
    InvalidInputError,
    UnsupportedStudyScaleError,
)
from govdoc_compare.models import InputDocument
from govdoc_compare.pipeline import run_compare


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="govdoc-compare")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser(
        "run", help="run one anonymous Markdown comparison"
    )
    run_parser.add_argument("--case-id", required=True)
    run_parser.add_argument(
        "--input",
        action="append",
        required=True,
        metavar="DOCUMENT_ID=PATH",
        help="repeat for every input document",
    )
    run_parser.add_argument("--output", required=True, type=Path)
    run_parser.add_argument("--hamming-threshold", type=int, default=10)
    run_parser.add_argument("--min-similar-chars", type=int, default=8)
    run_parser.add_argument("--timeout-seconds", type=float, default=300.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "run":
        parser.error("unknown command")

    try:
        documents = [_parse_input(value) for value in args.input]
        config = CompareConfig(
            hamming_threshold=args.hamming_threshold,
            min_similar_chars=args.min_similar_chars,
            timeout_seconds=args.timeout_seconds,
        )
        summary = run_compare(
            documents,
            args.output,
            config,
            case_id=args.case_id,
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
                "status": summary.status,
                "output": str(summary.output_dir),
                "counts": dict(summary.counts),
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


def _print_error(error: CompareError) -> None:
    print(f"{type(error).__name__}: {error}", file=sys.stderr)
