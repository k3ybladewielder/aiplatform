"""Pure DOP offline point-in-time feature computation using Polars (zero I/O)."""

from __future__ import annotations

import polars as pl

from aiplatform_ml.domain.feature_catalog import SHARED_FEATURE_SPECS


def compute_offline_features_exact(df: pl.DataFrame) -> pl.DataFrame:
    """Compute exact point-in-time features for all SHARED_FEATURE_SPECS partitioned by tenant."""
    if "tenant_id" not in df.columns:
        raise ValueError("tenant_id column is required for tenant-isolated feature computation")

    invalid_tenants = df.filter(
        pl.col("tenant_id").is_null() | (pl.col("tenant_id").cast(pl.Utf8).str.strip_chars() == "")
    ).height
    if invalid_tenants > 0:
        raise ValueError("tenant_id values must be non-null and non-empty")

    if df.is_empty():
        return df.with_columns(
            [pl.lit(0.0, dtype=pl.Float32).alias(s.name) for s in SHARED_FEATURE_SPECS]
        )

    group_cols = ["tenant_id", "entity_id"]
    base = df.sort([*group_cols, "timestamp_ms", "event_id"]).with_columns(
        pl.from_epoch(pl.col("timestamp_ms"), time_unit="ms").alias("_ts_dt")
    )

    return (
        base.with_columns(
            [
                pl.col("amount_brl")
                .len()
                .rolling(index_column="_ts_dt", period="24h", closed="left")
                .over(group_cols)
                .cast(pl.Float32)
                .alias("cust_tx_count_24h"),
                pl.col("amount_brl")
                .sum()
                .rolling(index_column="_ts_dt", period="24h", closed="left")
                .over(group_cols)
                .fill_null(0.0)
                .cast(pl.Float32)
                .alias("cust_amount_sum_24h"),
                pl.col("amount_brl")
                .len()
                .rolling(index_column="_ts_dt", period="7d", closed="left")
                .over(group_cols)
                .alias("_n7d"),
                pl.col("amount_brl")
                .mean()
                .rolling(index_column="_ts_dt", period="7d", closed="left")
                .over(group_cols)
                .cast(pl.Float32)
                .alias("_mean7d"),
            ]
        )
        .with_columns(
            pl.when(pl.col("_n7d") == 0)
            .then(pl.lit(-1.0, dtype=pl.Float32))
            .otherwise(pl.col("_mean7d"))
            .cast(pl.Float32)
            .alias("cust_amount_mean_7d")
        )
        .drop(["_ts_dt", "_n7d", "_mean7d"])
    )
