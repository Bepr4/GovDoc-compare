"""Safe counters, timing, and environment metadata for reproducible runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import os
from pathlib import Path
import platform
import resource
import sqlite3
import subprocess
import time
from typing import Any

from govdoc_compare.config import AlgorithmConfig, RunLimits
from govdoc_compare.errors import BudgetExceededError, ResultInvariantError


_STAGES = (
    "created",
    "ingesting",
    "matching",
    "grouping",
    "validating",
    "completed",
)


@dataclass
class Telemetry:
    """Track one single-process run without retaining customer text."""

    case_id: str
    comparison_id: str
    algorithm_config: AlgorithmConfig
    run_limits: RunLimits
    start_monotonic: float = field(default_factory=time.monotonic)
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    stage: str = "created"
    stage_started: float = field(default_factory=time.monotonic)
    stage_seconds: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    sizes: dict[str, int] = field(default_factory=dict)

    def enter(self, stage: str) -> None:
        if stage not in _STAGES:
            raise ResultInvariantError("unknown pipeline stage")
        current_index = _STAGES.index(self.stage)
        next_index = _STAGES.index(stage)
        if next_index != current_index + 1:
            raise ResultInvariantError("invalid pipeline stage transition")
        now = time.monotonic()
        self.stage_seconds[self.stage] = now - self.stage_started
        self.stage = stage
        self.stage_started = now
        self.check_deadline()

    def finish(self) -> None:
        self.enter("completed")
        self.stage_seconds["completed"] = 0.0

    def set_count(self, name: str, value: int) -> None:
        self.counts[name] = int(value)

    def set_size(self, name: str, value: int) -> None:
        self.sizes[name] = int(value)

    def check_deadline(self) -> None:
        if time.monotonic() - self.start_monotonic > self.run_limits.timeout_seconds:
            raise BudgetExceededError("wall-clock deadline exceeded")

    def elapsed(self) -> float:
        return time.monotonic() - self.start_monotonic

    def manifest(
        self,
        *,
        repository_root: Path,
        documents: list[dict[str, Any]],
        algorithms: dict[str, Any],
        cache: dict[str, int],
        status: str,
    ) -> dict[str, Any]:
        return {
            "schema_version": 2,
            "case_id": self.case_id,
            "comparison_id": self.comparison_id,
            "algorithm": algorithms,
            "status": status,
            "started_at": self.started_at,
            "elapsed_seconds": self.elapsed(),
            "stage": self.stage,
            "stage_seconds": self.stage_seconds,
            "counts": self.counts,
            "sizes": self.sizes,
            "config": {
                "limits": self.run_limits.as_manifest(),
                "algorithm": self.algorithm_config.as_manifest(),
            },
            "documents": documents,
            "token_hash_cache": cache,
            "git": _git_state(repository_root),
            "environment": _environment(),
            "peak_rss_bytes": _peak_rss_bytes(),
        }


def _git_state(repository_root: Path) -> dict[str, Any]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repository_root,
            check=False,
            capture_output=True,
            text=True,
        ).stdout
    )
    return {"commit": commit or None, "dirty": dirty}


def _environment() -> dict[str, Any]:
    physical_memory = None
    try:
        physical_memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError):
        pass
    return {
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "os": platform.platform(),
        "cpu": platform.processor() or platform.machine(),
        "cpu_count": os.cpu_count(),
        "physical_memory_bytes": physical_memory,
        "processes": 1,
        "threads": 1,
    }


def _peak_rss_bytes() -> int:
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return peak * 1024 if platform.system() != "Darwin" else peak
