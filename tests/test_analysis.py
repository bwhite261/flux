"""Unit tests for the analysis layer."""
from __future__ import annotations

import pytest

from flux.config import FluxConfig
from flux.analysis import (
    aggregate_files, score_all_files, compute_risk_score,
    compute_health_score, health_breakdown, rank_hotspots, risk_label,
)
from .fixtures import make_commit


def test_risk_score_formula():
    """Verify the spec formula directly: 0.5*churn + 0.3*freq + 0.2*concentration."""
    cfg = FluxConfig()
    # Use src/ path so file gets the CORE weight (1.0); a top-level a.py is CODE (0.8).
    commits = [
        make_commit("c1", files=["src/a.py"], additions=100, deletions=0, author="alice"),
        make_commit("c2", files=["src/a.py"], additions=100, deletions=0, author="alice"),
    ]
    aggs = aggregate_files(commits)
    scores = score_all_files(aggs, cfg)
    # one file (CORE) → norm_churn=1, freq=1, concentration=1 → score=1.0
    assert scores["src/a.py"] == pytest.approx(1.0)


def test_risk_score_concentration_decreases_with_more_contributors():
    cfg = FluxConfig()
    commits = [
        make_commit("c1", files=["src/a.py"], author="alice"),
        make_commit("c2", files=["src/a.py"], author="bob"),
        make_commit("c3", files=["src/a.py"], author="carol"),
        make_commit("c4", files=["src/a.py"], author="dave"),
    ]
    aggs = aggregate_files(commits)
    scores = score_all_files(aggs, cfg)
    # concentration = 1/4 = 0.25 → contributes 0.05 to score
    assert scores["src/a.py"] < 1.0


def test_risk_label_buckets():
    assert risk_label(0.0) == "low"
    assert risk_label(0.3) == "medium"
    assert risk_label(0.6) == "high"
    assert risk_label(0.8) == "critical"


def test_aggregate_files_counts():
    commits = [
        make_commit("c1", files=["a.py", "b.py"], author="alice", additions=10, deletions=2),
        make_commit("c2", files=["a.py"], author="bob", additions=5, deletions=1),
    ]
    aggs = aggregate_files(commits)
    assert aggs["a.py"].commit_count == 2
    # c1 contributes (5+1)=6 to a.py (per-file, not commit total), c2 contributes (5+1)=6
    assert aggs["a.py"].churn == 12
    assert aggs["a.py"].contributors == {"alice", "bob"}
    assert aggs["b.py"].commit_count == 1
    # c1 contributes (5+1)=6 to b.py
    assert aggs["b.py"].churn == 6


def test_health_score_in_range():
    cfg = FluxConfig()
    commits = [
        make_commit(f"c{i}", files=[f"src/{i % 3}.py"], author=f"u{i % 3}",
                    additions=20, deletions=5)
        for i in range(20)
    ]
    aggs = aggregate_files(commits)
    score = compute_health_score(aggs, cfg)
    assert 0 <= score <= 100


def test_health_breakdown_keys():
    aggs = aggregate_files([make_commit("c1", files=["a.py"])])
    bd = health_breakdown(aggs)
    assert set(bd.keys()) == {"churn_score", "stability_score", "contributor_score"}


def test_health_handles_empty():
    cfg = FluxConfig()
    score = compute_health_score({}, cfg)
    assert 0 <= score <= 100


def test_hotspots_ordered_by_churn_plus_commits():
    commits = [
        # hot.py: 5 commits, 500 churn
        *[make_commit(f"h{i}", files=["hot.py"], additions=100) for i in range(5)],
        # cool.py: 1 commit, 10 churn
        make_commit("c1", files=["cool.py"], additions=10),
    ]
    aggs = aggregate_files(commits)
    hotspots = rank_hotspots(aggs, top_n=2)
    assert hotspots[0] == "hot.py"
    assert hotspots[1] == "cool.py"


# ---------------------------------------------------------------- #
# Issue 5: Repo maturity awareness
# ---------------------------------------------------------------- #

def test_maturity_factor_full_for_mature_repo():
    from flux.analysis import compute_maturity_factor
    assert compute_maturity_factor(total_commits=100, contributor_count=5) == 1.0


def test_maturity_factor_damped_for_scaffold_repo():
    from flux.analysis import compute_maturity_factor
    # 1 commit, 1 contributor — extreme scaffold
    factor = compute_maturity_factor(total_commits=1, contributor_count=1)
    assert factor < 0.7
    assert factor >= 0.5  # never below the floor


def test_maturity_damping_reduces_scaffold_repo_risk_scores():
    """A 1-commit scaffold should not produce critical-risk scores."""
    cfg = FluxConfig()
    # One bulk scaffold commit, single author, multiple core files
    bulk_commit = make_commit(
        "init",
        files=[f"src/file_{i}.py" for i in range(8)],
        additions=400, deletions=0, author="alice",
    )
    from flux.analysis import run_analysis
    result = run_analysis([bulk_commit], cfg)
    # Maturity should be heavily damped (1 commit, 1 author)
    assert result.maturity_factor < 0.7
    # No file should reach critical (score >= 0.75)
    for path, score in result.risk_scores.items():
        assert score < 0.75, (
            f"{path}: scaffold repo file got critical-tier score {score:.2f}"
        )


def test_full_maturity_for_active_repo():
    """A repo with many commits and multiple authors gets full strength."""
    cfg = FluxConfig()
    commits = []
    authors = ["alice", "bob", "carol", "dave"]
    for i in range(50):
        commits.append(make_commit(
            f"c{i}",
            files=["src/main.py", "src/utils.py"],
            additions=50, deletions=20,
            author=authors[i % 4],
        ))
    from flux.analysis import run_analysis
    result = run_analysis(commits, cfg)
    assert result.maturity_factor == 1.0


# ---------------------------------------------------------------- #
# Per-file churn correctness (the root cause fix)
# ---------------------------------------------------------------- #

def test_per_file_churn_is_distinct_not_commit_total():
    """The original bug: a commit with total churn 600 touching 3 files would
    credit each file with 600. After the fix, each file gets only its own
    per-file diff contribution."""
    # Enriched commit with explicit per-file stats
    c = Commit(
        sha="multi",
        message="refactor",
        author="alice",
        timestamp=datetime.now(tz=timezone.utc),
        files_changed=["src/a.py", "src/b.py", "src/c.py"],
        additions=600,
        deletions=0,
        file_stats={
            "src/a.py": (400, 0),   # big change
            "src/b.py": (150, 0),   # medium change
            "src/c.py": (50, 0),    # small change
        },
    )
    aggs = aggregate_files([c])

    # Each file should have DISTINCT churn matching its own diff
    assert aggs["src/a.py"].churn == 400
    assert aggs["src/b.py"].churn == 150
    assert aggs["src/c.py"].churn == 50

    # They should NOT all be 600 (the old bug)
    assert len({aggs[p].churn for p in aggs}) > 1, (
        "All files have identical churn — the commit-total bug is back"
    )


def test_unenriched_commit_falls_back_to_even_division():
    """Commits without file_stats (un-enriched) divide churn evenly as
    a best-effort estimate — never credit the full total to each file."""
    c = Commit(
        sha="unenriched",
        message="change",
        author="alice",
        timestamp=datetime.now(tz=timezone.utc),
        files_changed=["src/x.py", "src/y.py"],
        additions=100,
        deletions=0,
        # file_stats intentionally empty — simulates un-enriched commit
    )
    aggs = aggregate_files([c])
    # Each file gets 100/2 = 50, NOT 100
    assert aggs["src/x.py"].churn == 50
    assert aggs["src/y.py"].churn == 50


from datetime import datetime, timezone
from flux.models import Commit
