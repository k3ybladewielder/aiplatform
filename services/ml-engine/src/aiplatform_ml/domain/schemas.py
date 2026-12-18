"""Explicit Polars schema contracts for Bronze, Silver, and Gold layers."""

from __future__ import annotations

import polars as pl

BRONZE_EVENTS_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.UInt64(),
    "tenant_id": pl.Utf8(),
    "entity_id": pl.UInt32(),
    "merchant_id": pl.UInt32(),
    "pos_id": pl.UInt32(),
    "zone_id": pl.UInt8(),
    "timestamp_ms": pl.Int64(),
    "amount_brl": pl.Float32(),
    "label": pl.UInt8(),
    "label_available_ms": pl.Int64(),
}

SILVER_EVENTS_SCHEMA: dict[str, pl.DataType] = {
    **BRONZE_EVENTS_SCHEMA,
    "day_of_year": pl.UInt16(),
    "hour_of_day": pl.UInt8(),
}
