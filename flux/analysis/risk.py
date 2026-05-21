"""
Per-file risk scoring.

risk_score = (normalized_weighted_churn * 0.5)
           + (commit_frequency * 0.3)
           + (contributor_concentration * 0.2)

where:
    weighted_churn = adjusted_churn × file_type_weight (analysis/file_type.py)
    adjusted_churn discounts bulk/scaffold commits (see _bulk_discount)
    contributor_concentration = 1 / number_of_contributors

File-type weighting prevents asset/config files from being ranked as real
engineering hotspots. Generated/vendored paths (node_modules, dist, etc.)
are dropped entirely during aggregation, so they never enter the snapshot.

Bulk commits (one commit touching many files with similar churn) are
treated as scaffolding events: each file gets a reduced share of the
commit's churn rather than the full amount, so a single `git add .` for
a new project doesn't make every scaffolded file look like a hotspot.

Normalization uses the 90th-percentile churn as the denominator (rather
than max), so a single outlier file cannot compress every other file's
score toward zero.
"""
from __future__ import annotations

from dataclasses import dataclass

from flux.config import FluxConfig
from flux.models import Commit
from flux.analysis.file_type import classify, file_type_weight, is_code_hotspot_eligible


# Threshold for treating a commit as "bulk/scaffold". Commits touching more
# files than this get per-file churn discounted so they don't disproportion-
# ately inflate every file's hotspot score.
_BULK_COMMIT_FILE_COUNT = 8

# Floor for the per-file fraction granted by bulk commits. We keep some
# signal so real high-impact bulk changes still surface.
_BULK_COMMIT_MIN_FRACTION = 0.15


@dataclass
class FileAggregate:
    """Intermediate per-file aggregate built from raw commits in a window."""
    path: str
    commit_count: int
    churn: int                     # raw churn (lines added + removed)
    adjusted_churn: float          # bulk-discounted churn used for scoring
    contributors: set[str]
    last_modified: object  # datetime -> kept loose to avoid circular import overhead

    @property
    def weighted_churn(self) -> float:
        """Adjusted churn × file-type weight. Used for ranking and risk scoring."""
        return self.adjusted_churn * file_type_weight(self.path)


def _bulk_discount(files_in_commit: int) -> float:
    """Return a per-file churn multiplier for a commit of this size.

    Single-file or small-batch commits are full-signal (1.0). Above the
    bulk threshold the multiplier decays inversely with file count, with
    a floor so we don't zero out genuine bulk refactors entirely.
    """
    if files_in_commit <= _BULK_COMMIT_FILE_COUNT:
        return 1.0
    raw = _BULK_COMMIT_FILE_COUNT / files_in_commit
    return max(_BULK_COMMIT_MIN_FRACTION, raw)


def aggregate_files(commits: list[Commit]) -> dict[str, FileAggregate]:
    """Aggregate commit-level data per file path.

    Two-stage filter applied before any file enters the scoring pipeline:
      1. IGNORED paths (node_modules/, dist/, vendored, etc.) — existing gate.
      2. Hotspot-eligibility gate: only files whose extension is in the
         explicit code allowlist (.py, .ts, .js, .jsx, .tsx, .rs, .go,
         .java, .cpp, .c) proceed further. Everything else — .html, .css,
         .json, .svg, .png, .lock, .config.*, docs, assets — is dropped
         silently here and never appears in hotspot rankings or tasks.

    This is the single insertion point for file-type filtering in the
    pipeline. Nothing downstream needs to re-implement this check.
    """
    agg: dict[str, FileAggregate] = {}
    for commit in commits:
        # Stage 1: drop generated/vendored paths.
        # Stage 2: drop non-code files (assets, config, markup, etc.).
        relevant_paths = [
            p for p in commit.files_changed
            if classify(p) != "IGNORED" and is_code_hotspot_eligible(p)
        ]
        if not relevant_paths:
            continue

        bulk_factor = _bulk_discount(len(relevant_paths))

        for path in relevant_paths:
            # Per-file churn from the commit's file_stats (the source of
            # truth). Falls back to even division of commit total for
            # un-enriched commits.
            raw_file_churn = commit.file_churn(path)
            adjusted_file_churn = raw_file_churn * bulk_factor

            if path not in agg:
                agg[path] = FileAggregate(
                    path=path,
                    commit_count=0,
                    churn=0,
                    adjusted_churn=0.0,
                    contributors=set(),
                    last_modified=commit.timestamp,
                )
            entry = agg[path]
            entry.commit_count += 1
            entry.churn += raw_file_churn
            entry.adjusted_churn += adjusted_file_churn
            entry.contributors.add(commit.author)
            if commit.timestamp > entry.last_modified:
                entry.last_modified = commit.timestamp
    return agg


def _percentile(values: list[float], pct: float) -> float:
    """Compute a percentile (0–1) using simple nearest-rank interpolation.

    Returns 0 for empty input. Used to derive a stable normalization
    denominator that's robust to single-file outliers.
    """
    if not values:
        return 0.0
    sorted_values = sorted(values)
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = pct * (len(sorted_values) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = rank - lo
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac


def compute_risk_score(
    file_agg: FileAggregate,
    *,
    norm_churn_denominator: float,
    max_commits: int,
    config: FluxConfig,
) -> float:
    """Apply the spec formula. Output is clamped to [0, 1].

    Adjusted (bulk-discounted) churn is weighted by file type before
    normalization. The denominator is a percentile of weighted churn
    across all files (defaulting to p90), so a single outlier doesn't
    flatten the rest of the distribution.
    """
    if norm_churn_denominator <= 0:
        norm_churn = 0.0
    else:
        # Allow values >1.0 from outlier files — final score is clamped below.
        norm_churn = file_agg.weighted_churn / norm_churn_denominator

    if max_commits == 0:
        commit_frequency = 0.0
    else:
        commit_frequency = file_agg.commit_count / max_commits

    contrib_count = len(file_agg.contributors)
    contributor_concentration = 1.0 / contrib_count if contrib_count else 0.0

    raw_score = (
        config.risk_churn_weight * min(norm_churn, 1.0)
        + config.risk_frequency_weight * commit_frequency
        + config.risk_concentration_weight * contributor_concentration
    )

    weight = file_type_weight(file_agg.path)
    score = raw_score * weight
    return max(0.0, min(1.0, score))


# Per file-type, the *highest* risk label that may be assigned. Enforces the
# product contract: assets/configs do not become high/critical risk regardless
# of churn or contributor signal. Updated for the MVP3.1 6-tier scheme:
#   CORE/APP_ENTRY -> critical (real code)
#   CONFIG -> medium    (lockfiles, framework configs, etc.)
#   DOCS -> medium      (README, CHANGELOG)
#   ASSET/IGNORED -> low
_MAX_LABEL_BY_TYPE: dict[str, str] = {
    "CORE": "critical",
    "APP_ENTRY": "critical",
    "CODE": "critical",       # legacy alias preserved during migration
    "CONFIG": "medium",
    "DOCS": "medium",
    "ASSET": "low",
    "IGNORED": "low",
}

_LABEL_ORDER: tuple[str, ...] = ("low", "medium", "high", "critical")


def _cap_label(label: str, ceiling: str) -> str:
    """Return the lower of `label` and `ceiling` on the severity ladder."""
    return label if _LABEL_ORDER.index(label) <= _LABEL_ORDER.index(ceiling) else ceiling


def compute_maturity_factor(
    *,
    total_commits: int,
    contributor_count: int,
) -> float:
    """Return a [0.5, 1.0] multiplier reflecting repo maturity.

    Young/scaffold repos (few commits, single contributor) shouldn't have
    their early code immediately flagged as critical risk. We damp scores
    by up to 50% for the youngest repos and ramp back to 1.0 once the
    repo has meaningful history.

    Heuristic:
      - With ≥30 commits AND ≥2 contributors → full strength (1.0)
      - Below either threshold → linear damping toward 0.5
    """
    commit_strength = min(total_commits / 30.0, 1.0)
    contrib_strength = min(contributor_count / 2.0, 1.0)
    # Combine the two, both must be reasonable for full strength.
    combined = (commit_strength + contrib_strength) / 2.0
    return 0.5 + 0.5 * combined


def score_all_files(
    aggregates: dict[str, FileAggregate],
    config: FluxConfig,
    *,
    maturity_factor: float = 1.0,
) -> dict[str, float]:
    """Compute risk scores for every file in the aggregate map.

    Uses the 90th-percentile of weighted churn as the normalization
    denominator (more robust than max). With ≤ 5 files we fall back to
    the maximum since percentile interpolation is meaningless on tiny
    populations.

    `maturity_factor` (∈ [0.5, 1.0]) globally damps scores for young
    repos, suppressing the "scaffold-flagged-as-critical" failure mode.
    """
    if not aggregates:
        return {}

    weighted_churns = [a.weighted_churn for a in aggregates.values()]
    if len(weighted_churns) <= 5:
        denom = max(weighted_churns) if weighted_churns else 0.0
    else:
        denom = _percentile(weighted_churns, 0.9)
        # Guard against a heavily skewed distribution can produce p90 == 0 if the
        # bottom 90% of files have zero adjusted churn (rare but possible).
        if denom <= 0:
            denom = max(weighted_churns)

    max_commits = max(
        (a.commit_count for a in aggregates.values()), default=0,
    )

    return {
        path: compute_risk_score(
            agg,
            norm_churn_denominator=denom,
            max_commits=max_commits,
            config=config,
        ) * maturity_factor
        for path, agg in aggregates.items()
    }


def risk_label(score: float, path: str | None = None) -> str:
    """Convert a 0-1 risk score to a label.

    If `path` is given, the result is capped per file-type so asset,
    docs, and config files cannot be labeled `high` or `critical`
    regardless of raw score.
    """
    if score >= 0.75:
        label = "critical"
    elif score >= 0.5:
        label = "high"
    elif score >= 0.25:
        label = "medium"
    else:
        label = "low"

    if path is None:
        return label

    bucket = classify(path)
    ceiling = _MAX_LABEL_BY_TYPE.get(bucket, "critical")
    return _cap_label(label, ceiling)
