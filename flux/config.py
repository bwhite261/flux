"""
Flux configuration.

Priority order (highest wins):
  1. CLI flags (--token, --threshold, etc.)
  2. Environment variables (GITHUB_TOKEN, FLUX_*)
  3. Config file (~/.flux/config.toml, or FLUX_CONFIG path)
  4. Built-in defaults

Config file format (TOML):

    [github]
    token = "ghp_..."          # same as GITHUB_TOKEN

    [analysis]
    window_days = 30           # how many days per window
    hotspot_top_n = 10         # how many hotspots to show

    [risk]
    # Weights must sum to 1.0
    churn_weight = 0.5         # how much file churn matters
    frequency_weight = 0.3     # how much commit frequency matters
    concentration_weight = 0.2 # how much solo-authorship matters

    [tasks]
    risk_threshold = 0.5       # minimum risk score to generate a task (0.0–1.0)
    max_contributors = 2       # files with more contributors than this are skipped

    [ai]
    max_tasks = 10             # how many tasks to enrich with AI criteria
    max_hotspots = 5           # how many hotspots to generate AI explanations for

    [output]
    dir = "./flux_reports"     # where JSON exports are written
    max_commits = 1000         # cap on commits fetched per run
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #

def _load_toml(path: Path) -> dict:
    """Load a TOML file. Returns {} if the file is missing or malformed."""
    if not path.exists():
        return {}
    try:
        # tomllib is stdlib in Python 3.11+; fall back to tomli for 3.10.
        try:
            import tomllib  # type: ignore
            with open(path, "rb") as f:
                return tomllib.load(f)
        except ImportError:
            try:
                import tomli  # type: ignore
                with open(path, "rb") as f:
                    return tomli.load(f)
            except ImportError:
                # Neither available — silently skip TOML loading.
                return {}
    except Exception:
        return {}


def _config_path() -> Path | None:
    """Resolve the config file path (env override or default)."""
    if env := os.getenv("FLUX_CONFIG"):
        return Path(env)
    default = Path.home() / ".flux" / "config.toml"
    return default if default.exists() else None


# ------------------------------------------------------------------ #
# Config dataclass
# ------------------------------------------------------------------ #

@dataclass
class FluxConfig:
    # ---- GitHub ----
    github_token: str = ""
    github_api_base: str = "https://api.github.com"

    # ---- Ingestion limits ----
    max_commits: int = 1000
    max_prs: int = 300
    max_issues: int = 300

    # ---- Analysis window ----
    window_days: int = 30

    # ---- Risk score weights (must sum to 1.0) ----
    risk_churn_weight: float = 0.5
    risk_frequency_weight: float = 0.3
    risk_concentration_weight: float = 0.2

    # ---- Health score weights (must sum to 1.0) ----
    health_churn_weight: float = 0.4
    health_stability_weight: float = 0.4
    health_contributor_weight: float = 0.2

    # ---- Hotspot display ----
    hotspot_top_n: int = 10

    # ---- Task generation thresholds ----
    task_risk_threshold: float = 0.5   # minimum risk score to emit a task
    task_max_contributors: int = 2     # files with more contributors are skipped

    # ---- MVP3: Bus factor task thresholds ----
    bus_factor_risk_threshold: float = 0.4   # files at/above this risk are bus-factor candidates
    bus_factor_max_contributors: int = 2     # ≤ this many → flagged

    # ---- MVP3: PR flow task thresholds ----
    pr_flow_min_pr_count: int = 5            # don't fire on tiny samples
    pr_flow_merge_rate_floor: float = 0.5    # absolute merge rate below this → fire
    pr_flow_merge_rate_drop: float = 0.15    # window-over-window drop ≥ this → fire
    pr_flow_max_open_age_days: float = 14.0  # any single PR older than this → fire

    # ---- MVP3: Issue backlog task thresholds ----
    issue_backlog_min_open: int = 5          # don't fire on tiny samples
    issue_backlog_growth_threshold: int = 3  # net new issues ≥ this → fire
    issue_backlog_max_open_age_days: float = 60.0  # oldest open issue beyond this → fire

    # ---- MVP3: Health trend task threshold ----
    health_trend_decline_points: float = 5.0  # health drop ≥ this (points/window) → fire

    # ---- AI layer caps ----
    ai_max_tasks: int = 10        # max task criteria to generate
    ai_max_hotspots: int = 5      # max hotspot explanations to generate

    # ---- Output ----
    output_dir: Path = field(default_factory=lambda: Path("./flux_reports"))

    # ---------------------------------------------------------------- #
    # Constructors
    # ---------------------------------------------------------------- #

    @classmethod
    def from_env(cls) -> "FluxConfig":
        """Build config: defaults → config file → env vars."""
        cfg = cls()

        # 1. Config file
        if path := _config_path():
            cfg._apply_toml(_load_toml(path))

        # 2. Environment variables (override config file)
        cfg._apply_env()

        return cfg

    # ---------------------------------------------------------------- #
    # Internal loaders
    # ---------------------------------------------------------------- #

    def _apply_toml(self, data: dict) -> None:
        g = data.get("github", {})
        if v := g.get("token"):
            self.github_token = str(v)

        a = data.get("analysis", {})
        if v := a.get("window_days"):
            self.window_days = int(v)
        if v := a.get("hotspot_top_n"):
            self.hotspot_top_n = int(v)

        r = data.get("risk", {})
        if v := r.get("churn_weight"):
            self.risk_churn_weight = float(v)
        if v := r.get("frequency_weight"):
            self.risk_frequency_weight = float(v)
        if v := r.get("concentration_weight"):
            self.risk_concentration_weight = float(v)

        t = data.get("tasks", {})
        if v := t.get("risk_threshold"):
            self.task_risk_threshold = float(v)
        if v := t.get("max_contributors"):
            self.task_max_contributors = int(v)

        bf = data.get("bus_factor", {})
        if v := bf.get("risk_threshold"):
            self.bus_factor_risk_threshold = float(v)
        if v := bf.get("max_contributors"):
            self.bus_factor_max_contributors = int(v)

        pf = data.get("pr_flow", {})
        if v := pf.get("min_pr_count"):
            self.pr_flow_min_pr_count = int(v)
        if v := pf.get("merge_rate_floor"):
            self.pr_flow_merge_rate_floor = float(v)
        if v := pf.get("merge_rate_drop"):
            self.pr_flow_merge_rate_drop = float(v)
        if v := pf.get("max_open_age_days"):
            self.pr_flow_max_open_age_days = float(v)

        ib = data.get("issue_backlog", {})
        if v := ib.get("min_open"):
            self.issue_backlog_min_open = int(v)
        if v := ib.get("growth_threshold"):
            self.issue_backlog_growth_threshold = int(v)
        if v := ib.get("max_open_age_days"):
            self.issue_backlog_max_open_age_days = float(v)

        ht = data.get("health_trend", {})
        if v := ht.get("decline_points"):
            self.health_trend_decline_points = float(v)

        ai = data.get("ai", {})
        if v := ai.get("max_tasks"):
            self.ai_max_tasks = int(v)
        if v := ai.get("max_hotspots"):
            self.ai_max_hotspots = int(v)

        o = data.get("output", {})
        if v := o.get("dir"):
            self.output_dir = Path(v)
        if v := o.get("max_commits"):
            self.max_commits = int(v)

    def _apply_env(self) -> None:
        if v := os.getenv("GITHUB_TOKEN"):
            self.github_token = v
        if v := os.getenv("FLUX_MAX_COMMITS"):
            self.max_commits = int(v)
        if v := os.getenv("FLUX_OUTPUT_DIR"):
            self.output_dir = Path(v)
        if v := os.getenv("FLUX_WINDOW_DAYS"):
            self.window_days = int(v)
        if v := os.getenv("FLUX_RISK_THRESHOLD"):
            self.task_risk_threshold = float(v)
        if v := os.getenv("FLUX_MAX_CONTRIBUTORS"):
            self.task_max_contributors = int(v)
        if v := os.getenv("FLUX_AI_MAX_TASKS"):
            self.ai_max_tasks = int(v)

    # ---------------------------------------------------------------- #
    # Properties
    # ---------------------------------------------------------------- #

    @property
    def github_headers(self) -> dict:
        h = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.github_token:
            h["Authorization"] = f"Bearer {self.github_token}"
        return h
