# ⚡ Flux — Developer Intelligence System (MVP2)

A CLI-based, **time-aware** developer intelligence system that transforms a GitHub repository into deterministic engineering insights, risk analysis, and actionable recommendations.

Created by [Braden White](https://github.com/bwhite261) · [github.com/bwhite261/flux](https://github.com/bwhite261/flux)

---

## What's new in MVP2

MVP1 produced a single snapshot of repository health. **MVP2 is time-aware**: it compares the *last 30 days* against the *previous 30 days* and reports how things are changing.

| New in MVP2 | Why it matters |
|---|---|
| ⏱️ **Two-window snapshots** | "Is this repo getting healthier or worse?" — answered. |
| 📈 **Trend engine** | Health delta, trend direction, new + resolved hotspots, bus factor change. |
| 🎯 **Rule-based task generation** | Tasks emitted only when `new_hotspot ∧ high_risk ∧ low_contributors`. No noise. |
| 🧊 **Immutable snapshots** | `RepoSnapshot` is frozen — no accidental mutation downstream. |
| 🚦 **CI gate** (`flux check`) | Exit code 0 / 1 — drop straight into GitHub Actions. |
| 🧱 **Strict modular separation** | `ingestion → state → analysis → intelligence → output`. No back-channel leakage. |

---

## Design principles (strict)

1. **Deterministic-first** — every score and decision is rule-based. AI is *not* required.
2. **No infrastructure** — no databases, no servers, no dashboards.
3. **Single repository input** — analyze ONE repo at a time.
4. **Clean modular architecture** — strict pipeline, no circular deps.
5. **Time-aware** — current 30d vs previous 30d, always.

---

## Pipeline

```
CLI
 ↓
Ingestion (GitHub API)
 ↓
Time filtering (current 30d, previous 30d)
 ↓
State builder (RepoSnapshot — immutable)
 ↓
Analysis engine (health + risk + hotspots)
 ↓
Trend computation
 ↓
Task generation (deterministic rules)
 ↓
[Optional] AI explanation layer (additive — never affects above)
 ↓
Output (CLI / JSON / CI)
```

---

## Installation

Requires Python 3.10+.

```bash
git clone https://github.com/bwhite261/flux.git
cd flux
python -m pip install -e .
```

---

## CLI commands

```bash
# Full analysis pipeline + human-readable report
flux analyze --repo owner/repo
flux analyze --repo owner/repo --json    # also write JSON

# CI gate — exit code 0 if health ≥ threshold, exit 1 otherwise
flux check --repo owner/repo --threshold 60

# Just the recommended tasks
flux tasks --repo owner/repo            # text
flux tasks --repo owner/repo --json     # structured JSON
```

### Common flags

| Flag | Description |
|---|---|
| `--repo owner/repo` | Required. GitHub repo to analyze. |
| `--token TOKEN` | GitHub personal access token (overrides `GITHUB_TOKEN`). |
| `--threshold N` | (`check` only) Minimum acceptable health score. Default: 60. |
| `--json` | Emit JSON. |
| `--max-commits N` | Cap commits fetched (default: 1000). |
| `--output-dir DIR` | Where to save JSON exports (default: `./flux_reports`). |
| `--verbose` / `-v` | Debug logging. |

---

## Examples

```bash
export GITHUB_TOKEN="ghp_..."

# Quick health snapshot of a public repo
flux analyze --repo pallets/flask

# Use it in CI — fail the build if health drops below 60
flux check --repo myorg/service --threshold 60

# Get just actionable tasks as JSON for downstream tooling
flux tasks --repo myorg/service --json | jq .
```

### Use in GitHub Actions

```yaml
- name: Flux health gate
  env:
    GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
  run: |
    pip install -e .
    flux check --repo ${{ github.repository }} --threshold 60
```

---

## Data models (strict)

All models are dataclasses. `RepoSnapshot`, `FileMetrics`, `ContributorMetrics`, `Task`, and `TrendDelta` are **frozen** (immutable).

| Model | Fields |
|---|---|
| `RepoSnapshot` | `repo`, `start_date`, `end_date`, `total_commits`, `total_prs`, `total_issues`, `files`, `contributors`, `health_score` |
| `FileMetrics` | `path`, `commit_count`, `churn`, `contributors`, `last_modified`, `risk_score` |
| `ContributorMetrics` | `name`, `commit_count`, `files_touched` |
| `TrendDelta` | `health_delta`, `trend_direction`, `new_hotspots`, `resolved_hotspots`, `bus_factor_delta` |
| `Task` | `title`, `priority`, `reason`, `files`, `confidence` |

---

## Scoring (deterministic)

### Risk score (per file, 0–1)

```
risk_score =
    (normalized_churn * 0.5) +
    (commit_frequency * 0.3) +
    (contributor_concentration * 0.2)

contributor_concentration = 1 / number_of_contributors
```

Bucketed as: `low (< 0.25)`, `medium (< 0.5)`, `high (< 0.75)`, `critical (≥ 0.75)`.

### Health score (0–100)

```
health_score =
    (churn_score * 0.4) +
    (stability_score * 0.4) +
    (contributor_score * 0.2)
```

### Hotspots

Top N files ranked by `churn + commit_count`.

### Trend direction

```
if health_delta > 5:    "improving"
elif health_delta < -5: "declining"
else:                   "stable"
```

### Task generation rule

A task is emitted **only when all three** are true:

1. File is in `new_hotspots` (appeared this period, not last)
2. `risk_score >= 0.5` (high)
3. `contributor_count <= 2` (low)

This keeps output focused on signal, not noise.

---

## Optional AI explanation layer

Flux ships with an **optional** AI layer that produces human-readable explanations on top of the deterministic outputs. It is strictly additive:

- It runs only if `ANTHROPIC_API_KEY` is set in the environment
- It operates **only** on already-computed snapshots, trends, and tasks
- It **never** influences risk, health, hotspots, or task generation
- If the key is missing or any API call fails, the system runs identically to AI-disabled mode (no errors, no missing fields — just no extra commentary)

When enabled, you'll see additional content interleaved into existing sections:

```
  AI Summary
    Health is declining sharply this period. The biggest risk is auth.py …

  Top Hotspots
    CRITICAL  1.00  15 commits, 2235 churn  src/auth.py 🆕
       ↳ Solo-authored file with extreme blast radius. Add CODEOWNERS …

  Recommended Tasks
    1. [HIGH] Investigate hotspot: src/auth.py  (confidence: 1.00)
       ✓ Acceptance: Require CODEOWNERS-enforced second reviewer on every auth.py change.
```

To use it:

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
flux analyze --repo owner/repo            # AI on by default if key set
flux analyze --repo owner/repo --no-ai    # opt-out
flux tasks   --repo owner/repo --ai       # opt-in for tasks command
flux check   --repo owner/repo            # always AI-free (CI gate stays fast)
```

### Determinism guarantee

The contract is enforced by tests:

- `test_deterministic_outputs_unaffected_by_ai` proves snapshot/trend/tasks are byte-identical with or without AI
- `test_explainer_disabled_makes_no_network_calls` proves no API call happens when the key is unset
- `test_ai_failures_never_propagate` proves any AI failure mode silently yields empty explanations

---



```
flux/
├── cli/             # argparse dispatch + per-command modules
│   ├── main.py
│   ├── pipeline.py
│   └── commands/
│       ├── analyze.py
│       ├── check.py
│       └── tasks.py
├── ingestion/       # GitHub REST client + structured fetchers
│   ├── github_client.py
│   ├── fetch_commits.py
│   ├── fetch_prs.py
│   └── fetch_issues.py
├── state/           # Immutable snapshots and history builder
│   ├── repo_snapshot.py
│   └── history_builder.py
├── analysis/        # Pure deterministic analysis (no I/O)
│   ├── engine.py
│   ├── health.py
│   ├── risk.py
│   ├── hotspots.py
│   └── trends.py
├── intelligence/    # Rule-based task generation + reasoning
│   ├── task_generator.py
│   └── reasoning.py
├── ai/              # OPTIONAL — additive explanation layer (post-intelligence)
│   ├── client.py        # Tiny Anthropic client; never raises
│   ├── prompts.py       # Pure prompt builders
│   ├── explanations.py  # AIExplanations dataclass (additive output)
│   └── explainer.py     # Strictly post-processing; never affects scores
├── output/          # CLI / JSON / CI renderers
│   ├── cli_renderer.py
│   ├── json_exporter.py
│   └── ci_reporter.py
├── models/          # All dataclass models
│   ├── commit.py
│   ├── pr.py
│   ├── issue.py
│   ├── repo.py
│   ├── task.py
│   └── trend.py
├── config.py
└── main.py
```

Strict rules enforced:

- No circular imports.
- Snapshots are frozen after creation.
- Raw GitHub data never leaks past the `state/` layer.
- The `intelligence/` layer never calls AI services.

---

## Testing

```bash
python -m pip install -e ".[dev]"
pytest
```

The unit tests (29 of them) cover:

- Risk-score formula correctness
- Health-score components
- Hotspot ranking
- Time-windowed snapshot building
- Snapshot immutability
- Trend thresholds (the exact `±5` cutoffs)
- All four task-generation rules (positive + three negative cases)
- CI gate evaluation + exit codes
- JSON export round-trip

---

## Try it without GitHub access

```bash
python flux/demo.py
```

Runs the full pipeline against a synthetic two-window repo where new hotspots emerged in the current 30-day window. Exercises every layer end-to-end.

---

## License

MIT — [Braden White](https://github.com/bwhite261)
