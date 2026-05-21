from .engine import run_analysis, AnalysisResult
from .risk import (
    FileAggregate, aggregate_files, score_all_files,
    compute_risk_score, risk_label, compute_maturity_factor,
)
from .health import compute_health_score, health_breakdown
from .hotspots import rank_hotspots
from .trends import compute_trend, HEALTH_DELTA_THRESHOLD
from .file_type import classify, file_type_weight, weighted_churn, WEIGHTS, is_code_hotspot_eligible

__all__ = [
    "run_analysis", "AnalysisResult",
    "FileAggregate", "aggregate_files", "score_all_files",
    "compute_risk_score", "risk_label", "compute_maturity_factor",
    "compute_health_score", "health_breakdown",
    "rank_hotspots",
    "compute_trend", "HEALTH_DELTA_THRESHOLD",
    "classify", "file_type_weight", "weighted_churn", "WEIGHTS",
    "is_code_hotspot_eligible",
]
