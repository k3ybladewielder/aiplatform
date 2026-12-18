"""Domain constants for XYZ Fintech (RMSP, tenants, SLAs, drift thresholds)."""

from __future__ import annotations

from typing import Final

TENANTS: Final[tuple[str, ...]] = (
    "payments_fraud",
    "credit_risk",
    "internal_ops_agent",
)

RMSP_ZONES: Final[tuple[str, ...]] = (
    "centro_faria_lima",
    "zona_leste",
    "zona_sul",
    "zona_norte",
    "zona_oeste",
    "abc_santo_andre",
    "abc_sao_bernardo",
    "abc_sao_caetano",
    "guarulhos",
    "osasco",
    "barueri_alphaville",
    "taboao_cotia",
)

LATENCY_BUDGET_P99_MS: Final[float] = 50.0
ML_WORKER_BUDGET_MS: Final[float] = 10.0

PSI_WARN_THRESHOLD: Final[float] = 0.10
PSI_CRITICAL_THRESHOLD: Final[float] = 0.25
KS_ALPHA: Final[float] = 0.01
MIN_SAMPLES_PER_ZONE: Final[int] = 200
