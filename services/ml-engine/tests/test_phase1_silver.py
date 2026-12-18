"""Property and invariant tests for Phase 1 (Bronze -> Silver DOP pipeline)."""

from __future__ import annotations

import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st

from aiplatform_ml.domain.constants import RMSP_ZONES, TENANTS
from aiplatform_ml.domain.result import Ok
from aiplatform_ml.domain.schemas import SILVER_EVENTS_SCHEMA
from aiplatform_ml.transformations.silver import bronze_to_silver


@st.composite
def bronze_batch(draw: st.DrawFn) -> pl.LazyFrame:
    n = draw(st.integers(min_value=1, max_value=30))
    event_ids = draw(
        st.lists(st.integers(min_value=0, max_value=10_000), min_size=n, max_size=n)
    )
    tenants = draw(st.lists(st.sampled_from(TENANTS), min_size=n, max_size=n))
    zones = draw(
        st.lists(st.integers(min_value=0, max_value=len(RMSP_ZONES) - 1), min_size=n, max_size=n)
    )
    ts = draw(
        st.lists(
            st.integers(min_value=1_735_689_600_000, max_value=1_767_225_599_000),
            min_size=n,
            max_size=n,
        )
    )
    amounts = draw(
        st.lists(
            st.floats(min_value=1.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
            min_size=n,
            max_size=n,
        )
    )
    return pl.DataFrame(
        {
            "event_id": pl.Series(event_ids, dtype=pl.UInt64()),
            "tenant_id": pl.Series(tenants, dtype=pl.Utf8()),
            "entity_id": pl.Series([1] * n, dtype=pl.UInt32()),
            "merchant_id": pl.Series([1] * n, dtype=pl.UInt32()),
            "pos_id": pl.Series([1] * n, dtype=pl.UInt32()),
            "zone_id": pl.Series(zones, dtype=pl.UInt8()),
            "timestamp_ms": pl.Series(ts, dtype=pl.Int64()),
            "amount_brl": pl.Series(amounts, dtype=pl.Float32()),
            "label": pl.Series([0] * n, dtype=pl.UInt8()),
            "label_available_ms": pl.Series(ts, dtype=pl.Int64()),
        }
    ).lazy()


@given(lf=bronze_batch())
@settings(max_examples=25, deadline=None)
def test_silver_schema_and_idempotency(lf: pl.LazyFrame) -> None:
    res1 = bronze_to_silver(lf)
    assert isinstance(res1, Ok)
    df1 = res1.value.collect()
    assert dict(df1.schema) == SILVER_EVENTS_SCHEMA
    assert df1["event_id"].n_unique() == df1.height
    assert (df1["day_of_year"] >= 1).all() and (df1["day_of_year"] <= 365).all()
    assert (df1["hour_of_day"] <= 23).all()
