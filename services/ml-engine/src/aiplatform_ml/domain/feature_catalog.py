"""Declarative FeatureSpec catalog shared between offline Polars and online SoA."""

from __future__ import annotations

from typing import Final

from aiplatform_ml.domain.types import FeatureSpec

MS_PER_HOUR: Final[int] = 3_600_000
MS_PER_DAY: Final[int] = 86_400_000

SHARED_FEATURE_SPECS: Final[tuple[FeatureSpec, ...]] = (
    FeatureSpec(
        name="cust_tx_count_24h",
        window_seconds=24 * 3600,
        agg="count",
        null_policy="zero",
    ),
    FeatureSpec(
        name="cust_amount_sum_24h",
        window_seconds=24 * 3600,
        agg="sum",
        null_policy="zero",
    ),
    FeatureSpec(
        name="cust_amount_mean_7d",
        window_seconds=7 * 24 * 3600,
        agg="mean",
        null_policy="minus_one",
    ),
)
