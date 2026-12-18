"""Immutable domain ADTs and declarative FeatureSpec."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

TenantId = Literal["payments_fraud", "credit_risk", "internal_ops_agent"]
NullPolicy = Literal["zero", "minus_one"]
AggOp = Literal["count", "sum", "mean"]


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    """Declarative feature definition shared between offline Polars and online SoA."""

    name: str
    window_seconds: int
    agg: AggOp
    null_policy: NullPolicy
    dtype: Literal["float32"] = "float32"

    def default_value(self) -> float:
        """Return deterministic default value under the declared null policy."""
        return 0.0 if self.null_policy == "zero" else -1.0
