"""`flux config` — show current config and optionally create a starter file."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from flux.config import FluxConfig, _config_path


_STARTER_TOML = """\
# Flux configuration file
# Place this at ~/.flux/config.toml
# All values shown are defaults.

[github]
# token = "ghp_..."     # or set GITHUB_TOKEN env var

[analysis]
window_days = 30        # days per analysis window (current vs previous)
hotspot_top_n = 10      # max hotspots shown in the report

[risk]
# Weights for the per-file risk score formula. Must sum to 1.0.
# risk_score = (churn_weight × normalized_churn)
#            + (frequency_weight × commit_frequency)
#            + (concentration_weight × contributor_concentration)
churn_weight = 0.5
frequency_weight = 0.3
concentration_weight = 0.2

# ------------------- MVP3 task generator thresholds ---------------------
# Flux generates tasks from FIVE deterministic signals. Each generator has
# its own thresholds — tune any of them independently.

[tasks]
# 🔥 Hotspot risk tasks: a file is a NEW hotspot, high-risk, low-author.
risk_threshold = 0.5    # min risk_score to trigger a hotspot task
max_contributors = 2    # files with more contributors are skipped

[bus_factor]
# 🧠 Bus factor tasks: high-risk files owned by very few people, even
# if they aren't a NEW hotspot. Catches solo-owned legacy code.
risk_threshold = 0.4    # min risk_score
max_contributors = 2    # ≤ this many → flagged

[pr_flow]
# 🚧 PR flow bottlenecks: low merge rate, declining throughput, or
# stale open PRs.
min_pr_count = 5         # don't fire on tiny samples
merge_rate_floor = 0.5   # absolute merge rate below this → fire
merge_rate_drop = 0.15   # window-over-window drop ≥ this → fire
max_open_age_days = 14.0 # any single PR older than this → fire

[issue_backlog]
# 🧹 Issue backlog growth: net-positive opens vs closes, or stale
# open issues.
min_open = 5             # don't fire on tiny backlogs
growth_threshold = 3     # net new issues ≥ this → fire
max_open_age_days = 60.0 # oldest open issue beyond this → fire

[health_trend]
# 📉 Health regression: sustained drop in repo health.
decline_points = 5.0     # health-score drop ≥ this points → fire

# ----------------------------------------------------------------------- #

[ai]
max_tasks = 10          # how many tasks get AI acceptance criteria
max_hotspots = 5        # how many hotspots get AI explanations

[output]
dir = "./flux_reports"  # where --json exports are written
max_commits = 1000      # cap on commits fetched (increase for large repos)
"""


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--create",
        action="store_true",
        help="Write a starter config file to ~/.flux/config.toml",
    )


def run(args: argparse.Namespace) -> int:
    if args.create:
        config_dir = Path.home() / ".flux"
        config_dir.mkdir(exist_ok=True)
        config_file = config_dir / "config.toml"
        if config_file.exists():
            print(f"Config file already exists: {config_file}")
            print("Delete it first if you want to regenerate it.")
            return 1
        config_file.write_text(_STARTER_TOML)
        print(f"✓ Created {config_file}")
        print(f"  Edit it to customise Flux behaviour.")
        return 0

    # Show current resolved config
    cfg = FluxConfig.from_env()
    path = _config_path()

    print("\n⚡ Flux — current configuration\n")

    if path:
        print(f"  Config file:  {path}")
    else:
        print(f"  Config file:  (none — using defaults)")
        print(f"  Run `flux config --create` to generate ~/.flux/config.toml")

    print()

    token_set = bool(cfg.github_token or os.getenv("GITHUB_TOKEN"))
    print(f"  [github]")
    print(f"    token              {'✓ set' if token_set else '✗ not set (60 req/hr limit)'}")

    print()
    print(f"  [analysis]")
    print(f"    window_days        {cfg.window_days}")
    print(f"    hotspot_top_n      {cfg.hotspot_top_n}")

    print()
    print(f"  [risk]")
    print(f"    churn_weight       {cfg.risk_churn_weight}")
    print(f"    frequency_weight   {cfg.risk_frequency_weight}")
    print(f"    concentration_wt   {cfg.risk_concentration_weight}")

    print()
    print(f"  [tasks]  (🔥 hotspot)")
    print(f"    risk_threshold     {cfg.task_risk_threshold}")
    print(f"    max_contributors   {cfg.task_max_contributors}")

    print()
    print(f"  [bus_factor]  (🧠)")
    print(f"    risk_threshold     {cfg.bus_factor_risk_threshold}")
    print(f"    max_contributors   {cfg.bus_factor_max_contributors}")

    print()
    print(f"  [pr_flow]  (🚧)")
    print(f"    min_pr_count       {cfg.pr_flow_min_pr_count}")
    print(f"    merge_rate_floor   {cfg.pr_flow_merge_rate_floor}")
    print(f"    merge_rate_drop    {cfg.pr_flow_merge_rate_drop}")
    print(f"    max_open_age_days  {cfg.pr_flow_max_open_age_days}")

    print()
    print(f"  [issue_backlog]  (🧹)")
    print(f"    min_open           {cfg.issue_backlog_min_open}")
    print(f"    growth_threshold   {cfg.issue_backlog_growth_threshold}")
    print(f"    max_open_age_days  {cfg.issue_backlog_max_open_age_days}")

    print()
    print(f"  [health_trend]  (📉)")
    print(f"    decline_points     {cfg.health_trend_decline_points}")

    print()
    print(f"  [ai]")
    ai_key = bool(os.getenv("ANTHROPIC_API_KEY"))
    print(f"    ANTHROPIC_API_KEY  {'✓ set' if ai_key else '✗ not set (AI disabled)'}")
    print(f"    max_tasks          {cfg.ai_max_tasks}")
    print(f"    max_hotspots       {cfg.ai_max_hotspots}")

    print()
    print(f"  [output]")
    print(f"    dir                {cfg.output_dir}")
    print(f"    max_commits        {cfg.max_commits}")
    print()

    return 0
