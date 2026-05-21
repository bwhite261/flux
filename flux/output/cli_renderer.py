"""Human-readable terminal output for `flux analyze`."""
from __future__ import annotations

from flux.models import RepoSnapshot, TrendDelta, Task
from flux.analysis.risk import risk_label
from flux.ai import AIExplanations, EnrichedTask

# ----- ANSI -----
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
CYAN = "\033[36m"

_RISK_COLOR = {
    "critical": RED + BOLD,
    "high": RED,
    "medium": YELLOW,
    "low": GREEN,
}
_PRIORITY_COLOR = {
    "high": RED + BOLD,
    "medium": YELLOW,
    "low": GREEN,
}
_TREND_COLOR = {
    "improving": GREEN,
    "declining": RED,
    "stable": YELLOW,
}
_TREND_ARROW = {
    "improving": "↑",
    "declining": "↓",
    "stable": "→",
}


def _bar(value: float, max_value: float = 100.0, width: int = 20) -> str:
    if max_value == 0:
        return "░" * width
    filled = round(value / max_value * width)
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def _section(title: str) -> None:
    print(f"\n{BOLD}{CYAN}{'─' * 60}{RESET}")
    print(f"{BOLD}{CYAN}  {title}{RESET}")
    print(f"{BOLD}{CYAN}{'─' * 60}{RESET}")


def _color_for_health(score: float) -> str:
    if score >= 75:
        return GREEN
    if score >= 50:
        return YELLOW
    return RED


def render_analyze(
    *,
    repo: str,
    current: RepoSnapshot,
    previous: RepoSnapshot,
    trend: TrendDelta,
    tasks: list[Task],
    top_n_hotspots: int = 10,
    ai_explanations: AIExplanations | None = None,
) -> None:
    """Pretty-print the full analyze output.

    `ai_explanations` is strictly additive, when provided and non-empty,
    extra sections are interleaved into the existing layout. Output is
    otherwise unchanged when AI is disabled.
    """
    print(f"\n{BOLD}{'═' * 60}{RESET}")
    print(f"{BOLD}  ⚡ Flux Report — {repo}{RESET}")
    print(f"{BOLD}{'═' * 60}{RESET}")

    print(f"\n  {DIM}Window:    {RESET}"
          f"{current.start_date.strftime('%Y-%m-%d')} → "
          f"{current.end_date.strftime('%Y-%m-%d')}")
    print(f"  {DIM}Commits:   {RESET}{current.total_commits}  "
          f"{DIM}(prev: {previous.total_commits}){RESET}")
    print(f"  {DIM}PRs:       {RESET}{current.total_prs}  "
          f"{DIM}(prev: {previous.total_prs}){RESET}")
    print(f"  {DIM}Issues:    {RESET}{current.total_issues}  "
          f"{DIM}(prev: {previous.total_issues}){RESET}")

    # ---- Health & trend ----
    _section("Health & Trend")
    hc = _color_for_health(current.health_score)
    print(f"\n  Health:    {hc}{_bar(current.health_score)} "
          f"{current.health_score}/100{RESET}")
    print(f"  Previous:  {_bar(previous.health_score)} "
          f"{DIM}{previous.health_score}/100{RESET}")
    tc = _TREND_COLOR.get(trend.trend_direction, "")
    arrow = _TREND_ARROW.get(trend.trend_direction, "→")
    sign = "+" if trend.health_delta >= 0 else ""
    print(f"\n  Trend:     {tc}{arrow} {trend.trend_direction.upper()}  "
          f"({sign}{trend.health_delta} pts){RESET}")
    if trend.bus_factor_delta != 0:
        sign = "+" if trend.bus_factor_delta > 0 else ""
        print(f"  Bus factor delta: {sign}{trend.bus_factor_delta} contributor(s)/file")

    # ---- AI repo summary (additive — only when explanations are present) ----
    if ai_explanations and ai_explanations.repo_summary:
        _section("AI Summary")
        print(f"\n  {BLUE}{ai_explanations.repo_summary}{RESET}")

    # ---- Hotspots ----
    _section(f"Top Hotspots (current window)")
    hotspots = current.hotspots(top_n_hotspots)
    if hotspots:
        print()
        for fm in hotspots:
            label = risk_label(fm.risk_score, fm.path)
            color = _RISK_COLOR.get(label, "")
            new_marker = " 🆕" if fm.path in trend.new_hotspots else ""
            print(f"  {color}{label.upper():8s}{RESET} {fm.risk_score:.2f}  "
                  f"{DIM}{fm.commit_count:3d} commits, "
                  f"{fm.churn:5d} churn, "
                  f"{len(fm.contributors)} contrib{RESET}  {fm.path}{new_marker}")
            # AI hotspot explanation, indented under the file (additive)
            if ai_explanations and (note := ai_explanations.hotspot_explanations.get(fm.path)):
                print(f"     {BLUE}{DIM}↳ {note}{RESET}")
    else:
        print(f"  {DIM}No commit-level data in the current window.{RESET}")

    # ---- Hotspot diff ----
    if trend.new_hotspots or trend.resolved_hotspots:
        _section("Hotspot Diff")
        if trend.new_hotspots:
            print(f"\n  {RED}🆕 NEW hotspots:{RESET}")
            for p in trend.new_hotspots:
                print(f"     {p}")
        if trend.resolved_hotspots:
            print(f"\n  {GREEN}✓ RESOLVED hotspots:{RESET}")
            for p in trend.resolved_hotspots:
                print(f"     {p}")

    # ---- Signal Coverage (Issue 6: surface non-hotspot generators) ----
    # Show which task-generator dimensions had signal vs clean. Helps users
    # see that PR flow / issue backlog / health trend systems are active
    # even when they didn't fire.
    _section("Signal Coverage")
    print()
    coverage = _signal_coverage(current=current, trend=trend, tasks=tasks)
    for label, status, detail in coverage:
        sym = f"{RED}●{RESET}" if status == "fired" else f"{GREEN}○{RESET}"
        print(f"  {sym} {label:24s} {DIM}{detail}{RESET}")

    # ---- Tasks ----
    _section("Recommended Tasks")
    if tasks:
        for i, task in enumerate(tasks, 1):
            pc = _PRIORITY_COLOR.get(task.priority, "")
            print(f"\n  {BOLD}{i}. [{pc}{task.priority.upper()}{RESET}{BOLD}] "
                  f"{task.title}{RESET}  "
                  f"{DIM}(confidence: {task.confidence:.2f}){RESET}")
            print(f"     {DIM}{task.reason}{RESET}")

            # Acceptance criterion: AI-generated wins, then deterministic
            # default from the task itself. Always show one if either is set.
            ai_criterion = (
                ai_explanations.task_acceptance_criteria.get(task.title)
                if ai_explanations else None
            )
            if ai_criterion:
                print(f"     {BLUE}✓ Acceptance: {ai_criterion}{RESET}")
            elif task.acceptance_criterion:
                print(f"     {BLUE}✓ Acceptance: {task.acceptance_criterion}{RESET}")
    else:
        print(f"\n  {GREEN}✓ No tasks across any signal — repo is healthy.{RESET}")

    print(f"\n{BOLD}{'═' * 60}{RESET}\n")


def _signal_coverage(
    *,
    current: RepoSnapshot,
    trend: TrendDelta,
    tasks: list,
) -> list[tuple[str, str, str]]:
    """Return [(label, status, detail), ...] for each task-generator dimension.

    status is "fired" if a task of that type was generated, "clean" otherwise.
    detail is a human-readable note to show alongside.
    """
    titles = " ".join(t.title.lower() for t in tasks) if tasks else ""

    # Hotspot
    hotspot_fired = "hotspot" in titles
    hotspot_detail = (
        f"{len(trend.new_hotspots)} new hotspot(s) this period"
        if trend.new_hotspots else "no new hotspots"
    )

    # Bus factor (look for the dedicated title or the merged variant)
    bus_factor_fired = (
        "ownership" in titles or "single-owner" in titles
    )
    solo_files = [f for f in current.files.values() if len(f.contributors) == 1]
    bus_factor_detail = (
        f"{len(solo_files)} solo-owned file(s) in window"
        if solo_files else "no solo-owned files"
    )

    # PR flow
    pr_flow_fired = "pr bottleneck" in titles or "pr flow" in titles
    pr = current.pr_metrics
    if pr.opened > 0:
        pr_detail = (
            f"{pr.merged}/{pr.opened} merged "
            f"({pr.merge_rate:.0%}); "
            f"{pr.open_at_window_end} still open"
        )
    else:
        pr_detail = "no PRs created in window"

    # Issue backlog
    backlog_fired = "triage" in titles or "backlog" in titles
    iss = current.issue_metrics
    backlog_detail = (
        f"{iss.opened} opened, {iss.closed} closed; "
        f"{iss.open_at_window_end} still open"
    ) if (iss.opened or iss.closed) else "no issue activity"

    # Health trend
    health_fired = "regression" in titles or "engineering regression" in titles
    health_detail = f"trend: {trend.trend_direction} ({trend.health_delta:+.1f} pts)"

    return [
        ("🔥 Hotspot",       "fired" if hotspot_fired else "clean",     hotspot_detail),
        ("🧠 Bus factor",    "fired" if bus_factor_fired else "clean",  bus_factor_detail),
        ("🚧 PR flow",       "fired" if pr_flow_fired else "clean",     pr_detail),
        ("🧹 Issue backlog", "fired" if backlog_fired else "clean",     backlog_detail),
        ("📉 Health trend",  "fired" if health_fired else "clean",      health_detail),
    ]


def render_check(
    *,
    repo: str,
    current: RepoSnapshot,
    threshold: float,
    passed: bool,
) -> None:
    if passed:
        print(f"{GREEN}✓ PASS{RESET}  {repo}  "
              f"health={current.health_score}/100  threshold={threshold}")
    else:
        print(f"{RED}✗ FAIL{RESET}  {repo}  "
              f"health={current.health_score}/100  threshold={threshold}")


def render_tasks_text(
    tasks,
    *,
    ai_explanations: AIExplanations | None = None,
) -> None:
    """Render tasks as plain text.

    `tasks` may be a list of Task or EnrichedTask. If EnrichedTask is
    given, the per-task `acceptance_criterion` is rendered inline. If
    plain Task is given and `ai_explanations` is provided, the sidecar
    lookup is used (legacy path).
    """
    if not tasks:
        print(f"{GREEN}✓ No tasks generated.{RESET}")
        return
    for i, t in enumerate(tasks, 1):
        # Pull the underlying Task. Works for both EnrichedTask and Task.
        underlying = t.task if isinstance(t, EnrichedTask) else t
        pc = _PRIORITY_COLOR.get(underlying.priority, "")
        print(f"{i}. [{pc}{underlying.priority.upper()}{RESET}] {underlying.title} "
              f"{DIM}(confidence: {underlying.confidence:.2f}){RESET}")
        print(f"   {DIM}{underlying.reason}{RESET}")
        for f in underlying.files:
            print(f"   - {f}")

        # Inline acceptance criterion. EnrichedTask already resolves AI/
        # deterministic via attach_explanations_to_tasks. For plain Task
        # input we resolve here: AI sidecar wins, then deterministic default.
        if isinstance(t, EnrichedTask):
            if t.acceptance_criterion:
                print(f"   {BLUE}✓ Acceptance: {t.acceptance_criterion}{RESET}")
        else:
            ai_criterion = (
                ai_explanations.task_acceptance_criteria.get(underlying.title)
                if ai_explanations else None
            )
            if ai_criterion:
                print(f"   {BLUE}✓ Acceptance: {ai_criterion}{RESET}")
            elif underlying.acceptance_criterion:
                print(f"   {BLUE}✓ Acceptance: {underlying.acceptance_criterion}{RESET}")
