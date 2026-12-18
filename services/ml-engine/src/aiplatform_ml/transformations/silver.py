"""Pure DOP Bronze -> Silver transformation pipeline (zero I/O)."""

from __future__ import annotations

import polars as pl

from aiplatform_ml.domain.result import Err, Ok, Result, SchemaValidationError
from aiplatform_ml.domain.schemas import BRONZE_EVENTS_SCHEMA, SILVER_EVENTS_SCHEMA
from aiplatform_ml.transformations.validation import validate_schema

MS_PER_DAY = 86_400_000
MS_PER_HOUR = 3_600_000
START_EPOCH_MS = 1_735_689_600_000


def _deduplicate_events(lf: pl.LazyFrame) -> pl.LazyFrame:
    return lf.unique(subset=["event_id"], keep="first", maintain_order=False)


def _enrich_temporal_columns(lf: pl.LazyFrame) -> pl.LazyFrame:
    return lf.with_columns(
        [
            (((pl.col("timestamp_ms") - START_EPOCH_MS) // MS_PER_DAY) % 365 + 1)
            .cast(pl.UInt16)
            .alias("day_of_year"),
            (((pl.col("timestamp_ms") - START_EPOCH_MS) // MS_PER_HOUR) % 24)
            .cast(pl.UInt8)
            .alias("hour_of_day"),
        ]
    )


def bronze_to_silver(lf: pl.LazyFrame) -> Result[pl.LazyFrame, SchemaValidationError]:
    """Validate Bronze events, deduplicate idempotently, enrich, and validate Silver."""
    bronze_check = validate_schema(lf, BRONZE_EVENTS_SCHEMA, layer="bronze")
    if isinstance(bronze_check, Err):
        return bronze_check

    silver_lf = (
        bronze_check.value.pipe(_deduplicate_events)
        .pipe(_enrich_temporal_columns)
        .filter(pl.col("amount_brl") > 0.0)
    )

    silver_check = validate_schema(silver_lf, SILVER_EVENTS_SCHEMA, layer="silver")
    if isinstance(silver_check, Err):
        return silver_check

    return Ok(silver_check.value)
