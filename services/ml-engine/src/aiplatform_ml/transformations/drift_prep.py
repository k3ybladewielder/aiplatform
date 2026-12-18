"""Pure DOP short-term proxy signals for delayed ground truth (zero I/O)."""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl


@dataclass(frozen=True, slots=True)
class ZoneProxySummary:
    """Short-term proxy metrics per RMSP zone before delayed labels mature."""

    zone_id: int
    n_events: int
    mean_score: float
    high_risk_share: float


def compute_zone_proxies(df: pl.DataFrame, score_threshold: float = 0.70) -> list[ZoneProxySummary]:
    """Aggregate immediate score-shift and high-risk share per zone."""
    if df.is_empty():
        return []

    agg = (
        df.group_by("zone_id")
        .agg(
            [
                pl.len().alias("n_events"),
                pl.col("score").mean().alias("mean_score"),
                (pl.col("score") >= score_threshold).mean().alias("high_risk_share"),
            ]
        )
        .sort("zone_id")
    )

    return [
        ZoneProxySummary(
            zone_id=int(row["zone_id"]),
            n_events=int(row["n_events"]),
            mean_score=float(row["mean_score"]),
            high_risk_share=float(row["high_risk_share"]),
        )
        for row in agg.iter_rows(named=True)
    ]
