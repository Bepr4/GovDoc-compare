"""Safe counters, timing, and environment metadata for reproducible runs."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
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


PIPELINE_STAGES = (
    "created",
    "ingesting",
    "matching",
    "grouping",
    "validating",
    "completed",
)

PIPELINE_COMPONENTS = (
    "exact_matching",
    "stream_building",
    "fingerprinting",
    "candidate_search",
    "seed_pairing",
    "seed_chaining",
    "alignment",
    "region_filtering",
    "table_exact_matching",
    "table_stream_building",
    "table_fingerprinting",
    "table_candidate_search",
    "table_seed_pairing",
    "table_seed_chaining",
    "table_alignment",
    "table_region_filtering",
    "prose_exact_matching",
    "prose_stream_building",
    "prose_fingerprinting",
    "prose_candidate_search",
    "prose_seed_pairing",
    "prose_seed_chaining",
    "prose_alignment",
    "prose_region_filtering",
    "table_matching",
    "prose_matching",
)

SAFE_FAILURE_COUNT_NAMES = frozenset(
    {
        "documents",
        "blocks",
        "source_blocks",
        "short_prose_blocks",
        "short_table_rows",
        "layout_noise_blocks",
        "non_content_blocks",
        "table_parse_failed_blocks",
        "html_table_blocks",
        "html_table_recovered_blocks",
        "pipe_table_blocks",
        "implicitly_closed_table_rows",
        "skipped_empty_table_rows",
        "unrecoverable_table_rows",
        "match_items",
        "occurrences",
        "pruned_ungrouped_items",
        "exact_groups",
        "fingerprints",
        "candidate_pairs",
        "verified_pairs",
        "verified_edges",
        "similar_groups",
        "permanent_evidence_edges",
        "local_streams",
        "stream_chars",
        "selected_fingerprints",
        "fingerprint_streams_completed",
        "posting_keys_processed",
        "seed_pair_upper_bound",
        "context_seed_pair_upper_bound",
        "common_seed_keys",
        "common_seed_occurrences",
        "common_seed_extensions",
        "seed_pairs_emitted",
        "stream_pairs_processed",
        "chain_left_offsets_scanned",
        "chain_right_offsets_scanned",
        "chain_endpoint_candidates",
        "chains_completed",
        "alignment_candidates",
        "alignments_started",
        "alignments_completed",
        "alignment_cells",
        "max_alignment_cells",
        "current_alignment_cells",
        "current_alignment_left_chars",
        "current_alignment_right_chars",
        "accepted_regions",
        "dominated_regions",
        "overlapping_regions",
    }
)
SAFE_FAILURE_COUNT_NAMES = SAFE_FAILURE_COUNT_NAMES | frozenset(
    f"{prefix}_{name}"
    for prefix in ("table", "prose")
    for name in SAFE_FAILURE_COUNT_NAMES
)

SAFE_FAILURE_SIZE_NAMES = frozenset(
    {
        "input_bytes",
        "input_codepoints",
        "edge_spool_peak_bytes",
        "result_bytes",
        "result_budget_bytes",
        "max_page_view_bytes",
        "default_view_bytes",
    }
)
SAFE_FAILURE_SIZE_NAMES = SAFE_FAILURE_SIZE_NAMES | frozenset(
    f"{prefix}_{name}"
    for prefix in ("table", "prose")
    for name in SAFE_FAILURE_SIZE_NAMES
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
    component_seconds: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    sizes: dict[str, int] = field(default_factory=dict)
    _active_component: str | None = field(default=None, init=False, repr=False)
    _component_started: float | None = field(default=None, init=False, repr=False)

    def enter(self, stage: str) -> None:
        if stage not in PIPELINE_STAGES:
            raise ResultInvariantError("unknown pipeline stage")
        current_index = PIPELINE_STAGES.index(self.stage)
        next_index = PIPELINE_STAGES.index(stage)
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

    def add_component_seconds(self, name: str, elapsed: float) -> None:
        if name not in PIPELINE_COMPONENTS or elapsed < 0:
            raise ResultInvariantError("invalid pipeline component duration")
        if self._active_component is not None:
            raise ResultInvariantError("cannot record a nested pipeline component")
        self.component_seconds[name] = self.component_seconds.get(name, 0.0) + elapsed

    @contextmanager
    def component(self, name: str) -> Iterator[None]:
        """Measure one non-overlapping algorithm component, including failures."""

        if name not in PIPELINE_COMPONENTS:
            raise ResultInvariantError("unknown pipeline component")
        if self._active_component is not None:
            raise ResultInvariantError("pipeline components must not overlap")
        self._active_component = name
        self._component_started = time.monotonic()
        try:
            yield
        finally:
            started = self._component_started
            if started is None or self._active_component != name:
                raise ResultInvariantError("pipeline component timer is inconsistent")
            elapsed = time.monotonic() - started
            self.component_seconds[name] = self.component_seconds.get(name, 0.0) + elapsed
            self._active_component = None
            self._component_started = None

    def check_deadline(self) -> None:
        timeout_seconds = self.run_limits.timeout_seconds
        if (
            timeout_seconds is not None
            and time.monotonic() - self.start_monotonic > timeout_seconds
        ):
            raise BudgetExceededError("wall-clock deadline exceeded")

    def elapsed(self) -> float:
        return time.monotonic() - self.start_monotonic

    def stage_seconds_snapshot(self) -> dict[str, float]:
        values = dict(self.stage_seconds)
        if self.stage != "completed":
            values[self.stage] = time.monotonic() - self.stage_started
        return values

    def failure_snapshot(self) -> dict[str, Any]:
        """Return only approved numeric diagnostics safe for failure.json."""

        return {
            "elapsed_seconds": self.elapsed(),
            "stage_seconds": {
                name: value
                for name, value in self.stage_seconds_snapshot().items()
                if name in PIPELINE_STAGES
            },
            "component_seconds": {
                name: value
                for name, value in self.component_seconds.items()
                if name in PIPELINE_COMPONENTS
            },
            "counts": {
                name: value
                for name, value in self.counts.items()
                if name in SAFE_FAILURE_COUNT_NAMES
            },
            "sizes": {
                name: value
                for name, value in self.sizes.items()
                if name in SAFE_FAILURE_SIZE_NAMES
            },
            "peak_rss_bytes": _peak_rss_bytes(),
        }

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
            "component_seconds": self.component_seconds,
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
