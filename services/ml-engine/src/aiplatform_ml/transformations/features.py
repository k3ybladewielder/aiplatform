"""Pure DOP offline point-in-time feature computation using Polars (zero I/O)."""

from __future__ import annotations

import polars as pl

from aiplatform_ml.domain.feature_catalog import SHARED_FEATURE_SPECS


def compute_offline_features_exact(df: pl.DataFrame) -> pl.DataFrame:
    """Compute exact point-in-time features for all SHARED_FEATURE_SPECS using Polars rolling."""
    if df.is_empty():
        return df.with_columns(
            [pl.lit(0.0, dtype=pl.Float32).alias(s.name) for s in SHARED_FEATURE_SPECS]
        )

    base = df.sort(["entity_id", "timestamp_ms", "event_id"]).with_columns(
        pl.from_epoch(pl.col("timestamp_ms"), time_unit="ms").alias("_ts_dt")
    )

    r24 = base.rolling(
        index_column="_ts_dt",
        period="24h",
        group_by="entity_id",
        closed="left",
    ).agg(
        [
            pl.col("amount_brl").len().cast(pl.Float32).alias("cust_tx_count_24h"),
            pl.col("amount_brl").sum().fill_null(0.0).cast(pl.Float32).alias("cust_amount_sum_24h"),
        ]
    )

    r7d = base.rolling(
        index_column="_ts_dt",
        period="7d",
        group_by="entity_id",
        closed="left",
    ).agg(
        [
            pl.col("amount_brl").len().alias("_n7d"),
            pl.col("amount_brl").mean().cast(pl.Float32).alias("_mean7d"),
        ]
    )

    return (
        base.with_columns(
            [
                r24["cust_tx_count_24h"],
                r24["cust_amount_sum_24h"],
                pl.when(r7d["_n7d"] == 0)
                .then(pl.lit(-1.0, dtype=pl.Float32))
                .otherwise(r7d["_mean7d"])
                .cast(pl.Float32)
                .alias("cust_amount_mean_7d"),
            ]
        )
        .drop("_ts_dt")
    )
