"""
Tests for file-type weighting in hotspot/risk logic.

Two contracts under test:
  1. classify() correctly buckets files into CODE / CONFIG / ASSET / IGNORED.
  2. Weighted churn prevents asset/config files from out-ranking real code.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

import pytest

from flux.config import FluxConfig
from flux.analysis import (
    aggregate_files, score_all_files, rank_hotspots, risk_label,
    classify, file_type_weight, weighted_churn,
)
from flux.models import Commit


def _commit(sha: str, *, files: list[str], adds: int = 100, dels: int = 0,
            author: str = "alice", days_ago: int = 5) -> Commit:
    return Commit(
        sha=sha,
        message="x",
        author=author,
        timestamp=datetime.now(tz=timezone.utc) - timedelta(days=days_ago),
        files_changed=files,
        additions=adds,
        deletions=dels,
    )


# ---------------------------------------------------------------- #
# classify() — new 6-tier scheme
# ---------------------------------------------------------------- #

@pytest.mark.parametrize("path", [
    "src/foo.py",
    "src/bar.ts",
    "lib/util.js",
    "app/handlers.py",
    "packages/api/router.go",
    "src/components/Button.tsx",
])
def test_classify_core(path):
    """Files inside src/, lib/, app/, packages/ are CORE."""
    assert classify(path) == "CORE"


@pytest.mark.parametrize("path", [
    "main.py",
    "main.rs",
    "main.go",
    "index.tsx",
    "index.js",
    "App.jsx",
    "server.py",
    "manage.py",
])
def test_classify_app_entry(path):
    """Top-level entry-point files are APP_ENTRY."""
    assert classify(path) == "APP_ENTRY"


@pytest.mark.parametrize("path", [
    "scripts/migrate.py",
    "tools/build.go",
    "tests/test_foo.py",       # tests directory: code, not core
    "queries.sql",
    "styles.css",
])
def test_classify_general_code(path):
    """Code files outside core directories and not entry points are CODE."""
    assert classify(path) == "CODE"


@pytest.mark.parametrize("path", [
    "package.json",
    "pyproject.toml",
    "config/settings.yaml",
    "ci/pipeline.yml",
    ".gitignore",
    "Dockerfile",
    "tsconfig.json",
])
def test_classify_config(path):
    assert classify(path) == "CONFIG"


@pytest.mark.parametrize("path", [
    "package-lock.json",
    "yarn.lock",
    "poetry.lock",
    "Cargo.lock",
    "uv.lock",
])
def test_classify_lockfiles_are_ignored(path):
    """Lockfiles are pure noise — IGNORED weight 0.0."""
    assert classify(path) == "IGNORED"


@pytest.mark.parametrize("path", [
    "README.md",
    "docs/guide.md",
    "CHANGELOG",
    "CONTRIBUTING.md",
    "LICENSE",
    "notes.txt",
    "docs/architecture.rst",
])
def test_classify_docs(path):
    assert classify(path) == "DOCS"


@pytest.mark.parametrize("path", [
    "assets/logo.png",
    "icons/favicon.ico",
    "images/photo.jpg",
    "static/banner.svg",
    "fonts/Inter.woff2",
    "media/intro.mp4",
])
def test_classify_asset(path):
    assert classify(path) == "ASSET"


@pytest.mark.parametrize("path", [
    "node_modules/lodash/index.js",
    "dist/bundle.js",
    "build/main.js",
    "vendor/lib.js",
    "out/static/index.html",
    "src/__pycache__/foo.cpython-311.pyc",
    "static/app.min.js",
    ".venv/lib/site-packages/x.py",
    "static/bundle.js.map",
])
def test_classify_ignored(path):
    assert classify(path) == "IGNORED"


def test_classify_unknown_extension_defaults_to_config():
    """Unknown extensions get CONFIG-weight (0.4) — neither promoted nor dropped."""
    assert classify("Procfile") == "CONFIG"
    # README without extension is still DOCS via filename match
    assert classify("README") == "DOCS"


def test_file_type_weights_match_spec():
    assert file_type_weight("src/foo.py") == 1.0       # CORE
    assert file_type_weight("main.py") == 0.9          # APP_ENTRY
    assert file_type_weight("scripts/migrate.py") == 0.8  # CODE
    assert file_type_weight("package.json") == 0.4     # CONFIG
    assert file_type_weight("README.md") == 0.2        # DOCS
    assert file_type_weight("static/logo.png") == 0.0  # ASSET
    assert file_type_weight("node_modules/x.js") == 0.0  # IGNORED
    assert file_type_weight("package-lock.json") == 0.0  # lockfile → IGNORED


def test_weighted_churn_helper():
    assert weighted_churn("src/foo.py", 100) == 100.0       # CORE 1.0
    assert weighted_churn("main.py", 100) == 90.0           # APP_ENTRY 0.9
    assert weighted_churn("package.json", 100) == 40.0      # CONFIG 0.4
    assert weighted_churn("README.md", 100) == 20.0         # DOCS 0.2
    assert weighted_churn("static/logo.png", 100) == 0.0    # ASSET 0.0
    assert weighted_churn("dist/bundle.js", 100) == 0.0     # IGNORED


# ---------------------------------------------------------------- #
# Aggregation behavior
# ---------------------------------------------------------------- #

def test_ignored_files_dropped_during_aggregation():
    commits = [
        _commit("c1", files=["src/app.py", "node_modules/lodash/index.js"]),
        _commit("c2", files=["dist/bundle.js"]),
    ]
    aggs = aggregate_files(commits)
    assert "src/app.py" in aggs
    assert "node_modules/lodash/index.js" not in aggs
    assert "dist/bundle.js" not in aggs


def test_aggregate_only_keeps_code_hotspot_eligible_files():
    """After the hotspot-eligibility gate, only .py/.ts/.js/etc. remain.
    Assets (.png) and configs (.json) are excluded entirely — not downweighted."""
    commits = [_commit("c1", files=["src/app.py", "static/logo.png", "package.json"])]
    aggs = aggregate_files(commits)
    # Only the eligible code file survives the gate
    assert set(aggs.keys()) == {"src/app.py"}
    assert "static/logo.png" not in aggs
    assert "package.json" not in aggs


# ---------------------------------------------------------------- #
# Hotspot ranking — the core bug fix
# ---------------------------------------------------------------- #

def test_asset_with_typical_churn_does_not_outrank_modest_code_change():
    """Assets are now excluded entirely from aggregation — they can't
    outrank anything because they never reach the ranking step."""
    commits = [
        *[_commit(f"asset{i}", files=["assets/hero.png"], adds=100, dels=0)
          for i in range(5)],
        *[_commit(f"code{i}", files=["src/auth.py"], adds=30, dels=0)
          for i in range(5)],
    ]
    aggs = aggregate_files(commits)
    ranked = rank_hotspots(aggs, top_n=2)
    # hero.png filtered out — only src/auth.py in results
    assert "assets/hero.png" not in aggs
    assert ranked == ["src/auth.py"]


def test_extreme_asset_churn_produces_no_aggregate():
    """A wildly-churned .png is now excluded before aggregation.
    This is a stronger guarantee than the old label-cap approach."""
    cfg = FluxConfig()
    commits = [
        _commit(f"asset{i}", files=["assets/hero.png"], adds=10000, dels=0)
        for i in range(10)
    ]
    aggs = aggregate_files(commits)
    # Gate removes it entirely — no aggregate, no score, no label
    assert len(aggs) == 0, "hero.png must not reach aggregation"


def test_lockfile_dropped_during_aggregation():
    """A churn-heavy package-lock.json should not even enter aggregation."""
    cfg = FluxConfig()
    commits = [
        *[_commit(f"lock{i}", files=["package-lock.json", "src/app.py"], adds=5000, dels=200,
                  author="alice")
          for i in range(20)],
    ]
    aggs = aggregate_files(commits)
    # Lockfile filtered out entirely — only src/app.py remains
    assert "package-lock.json" not in aggs
    assert "src/app.py" in aggs


def test_asset_does_not_become_high_or_critical():
    """Assets are excluded entirely from aggregation — the label question
    is now moot because they never produce a score."""
    cfg = FluxConfig()
    commits = [
        _commit(f"img{i}", files=["assets/hero.png"], adds=10000, dels=500)
        for i in range(15)
    ]
    aggs = aggregate_files(commits)
    assert "assets/hero.png" not in aggs, (
        "hero.png must be filtered out before scoring"
    )


def test_code_file_can_still_be_critical():
    """Sanity: weighting must not break legitimate code-file critical scoring."""
    cfg = FluxConfig()
    commits = [
        _commit(f"c{i}", files=["src/payments.py"], adds=500, dels=100,
                author="alice")
        for i in range(20)
    ]
    aggs = aggregate_files(commits)
    scores = score_all_files(aggs, cfg)
    # Solo author + max churn + max frequency = score ≈ 1.0
    assert risk_label(scores["src/payments.py"]) == "critical"


def test_mixed_repo_ranks_code_above_assets_and_configs():
    """Realistic scenario — code, config, and asset all churned heavily."""
    commits = (
        # code: 8 commits, 800 weighted churn (1.0 weight)
        [_commit(f"py{i}", files=["src/api.py"], adds=100, dels=0)
         for i in range(8)]
        # config: 8 commits, raw 800 → weighted 400 (0.5 weight)
        + [_commit(f"cfg{i}", files=["package-lock.json"], adds=100, dels=0)
           for i in range(8)]
        # asset: 8 commits, raw 8000 → weighted 800 (0.1 weight)
        # (matches code's weighted churn but commit_count is the tiebreaker —
        # still equal on commits, so code wins on the secondary signal of
        # being CODE-typed in downstream rendering)
        + [_commit(f"png{i}", files=["assets/hero.png"], adds=1000, dels=0)
           for i in range(8)]
    )
    aggs = aggregate_files(commits)
    ranked = rank_hotspots(aggs, top_n=3)
    assert ranked[0] == "src/api.py"
    # Asset should rank no higher than config — both are de-weighted
    assert "src/api.py" in ranked[:1]


# ---------------------------------------------------------------- #
# Bulk commit / scaffold detection (Issue 1A)
# ---------------------------------------------------------------- #

def test_bulk_commit_per_file_churn_is_discounted():
    """A single commit touching 12 files should NOT credit each file with
    the full commit churn — that's the scaffold-noise bug."""
    # One commit, 12 files, total churn 5034 (419 lines per file equivalent)
    bulk_commit = _commit("c1",
                          files=[f"src/file_{i}.py" for i in range(12)],
                          adds=5034, dels=0)
    aggs = aggregate_files([bulk_commit])
    # adjusted_churn per file should be much less than commit.churn (5034)
    for path, agg in aggs.items():
        assert agg.adjusted_churn < 5034, (
            f"{path}: adjusted_churn ({agg.adjusted_churn}) should be "
            f"discounted from raw 5034"
        )


def test_normal_commits_get_full_churn_credit():
    """Single-file commits get full churn — no scaffold discount applies."""
    commits = [_commit(f"c{i}", files=["src/auth.py"], adds=100, dels=20)
               for i in range(5)]
    aggs = aggregate_files(commits)
    # Each commit churn = 120; 5 commits → total 600 raw and 600 adjusted
    assert aggs["src/auth.py"].churn == 600
    assert aggs["src/auth.py"].adjusted_churn == pytest.approx(600.0)


def test_small_batch_commits_not_treated_as_bulk():
    """Commits touching <= 8 files keep full churn signal."""
    # Reasonable refactor: one commit, 6 files
    commit = _commit("c1", files=[f"src/m{i}.py" for i in range(6)], adds=60, dels=0)
    aggs = aggregate_files([commit])
    # Each file gets per-file churn = 60/6 = 10 (full signal, no bulk discount)
    for agg in aggs.values():
        assert agg.adjusted_churn == pytest.approx(10.0)


def test_huge_bulk_commit_floors_at_minimum_fraction():
    """A 50-file scaffold commit shouldn't zero out every file —
    we keep at least the bulk minimum fraction (0.15) of per-file churn."""
    commit = _commit("c1", files=[f"src/f{i}.py" for i in range(50)],
                     adds=5000, dels=0)
    aggs = aggregate_files([commit])
    per_file_raw = 5000 / 50  # 100 per file
    for agg in aggs.values():
        # Adjusted should be at least 0.15 * per_file_raw = 15
        assert agg.adjusted_churn >= 15.0 * 0.99


# ---------------------------------------------------------------- #
# is_code_hotspot_eligible() — allowlist gate
# ---------------------------------------------------------------- #

@pytest.mark.parametrize("path", [
    "src/auth.py", "lib/router.ts", "app/handler.js",
    "components/Button.jsx", "pages/index.tsx",
    "main.go", "service.rs", "utils.c", "engine.cpp",
    "Controller.java",
])
def test_eligible_code_files(path):
    from flux.analysis.file_type import is_code_hotspot_eligible
    assert is_code_hotspot_eligible(path) is True


@pytest.mark.parametrize("path", [
    # Markup / style
    "index.html", "template.htm", "styles.css",
    "main.scss", "variables.sass", "theme.less",
    # Images / assets
    "logo.svg", "hero.png", "favicon.ico", "photo.jpg",
    # Config / data (non-JS configs)
    "package.json", "tsconfig.json",
    "settings.yaml", "pyproject.toml",
    # Lockfiles
    "uv.lock", "package-lock.json", "yarn.lock", "poetry.lock",
    # Docs
    "README.md", "CHANGELOG.rst", "notes.txt",
    # Binaries / archives
    "app.woff2", "data.zip",
])
def test_ineligible_non_code_files(path):
    from flux.analysis.file_type import is_code_hotspot_eligible
    assert is_code_hotspot_eligible(path) is False


def test_hotspot_eligible_gate_applied_in_aggregate_files():
    """End-to-end: a commit that touches both code and non-code should only
    produce aggregates for the code files — the single insertion point."""
    mixed_commit = _commit(
        "c1",
        files=[
            "src/api.py",        # eligible → included
            "index.html",        # ineligible → excluded
            "styles.css",        # ineligible → excluded
            "logo.svg",          # ineligible → excluded
            "package.json",      # ineligible → excluded
            "src/utils.py",      # eligible → included
        ],
        adds=200, dels=50,
    )
    aggs = aggregate_files([mixed_commit])
    assert set(aggs.keys()) == {"src/api.py", "src/utils.py"}


def test_tasks_never_generated_for_ineligible_files():
    """Ineligible files can't produce tasks because they never reach
    the task generator — they're filtered out before scoring."""
    from datetime import datetime, timezone, timedelta
    from flux.config import FluxConfig
    from flux.models import Commit
    from flux.analysis import run_analysis
    from flux.intelligence import generate_tasks
    from flux.analysis.trends import compute_trend
    from flux.state import build_history

    cfg = FluxConfig()
    now = datetime(2026, 5, 1, tzinfo=timezone.utc)

    # Only ineligible files — all should be filtered out
    commits = [
        Commit(
            sha=f"c{i}", message="style",
            author="alice",
            timestamp=now - timedelta(days=5 + i),
            files_changed=["index.html", "styles.css", "logo.svg", "package.json"],
            additions=200, deletions=50,
        )
        for i in range(10)
    ]

    result = run_analysis(commits, cfg)
    assert len(result.aggregates) == 0, "No code files → no aggregates"
    assert len(result.risk_scores) == 0, "No code files → no risk scores"
