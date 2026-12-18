"""Contract regression, boundary error paths, and FastAPI/bootstrap coverage tests."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import polars as pl
import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError

from aiplatform_ml.cli import _cmd_generate
from aiplatform_ml.domain.result import Err, Ok
from aiplatform_ml.domain.schemas import BRONZE_EVENTS_SCHEMA
from aiplatform_ml.domain.types import FeatureSpec
from aiplatform_ml.effects.api import PredictionRequest, create_app
from aiplatform_ml.effects.bootstrap import ensure_serving_workers
from aiplatform_ml.effects.io import query_duckdb, scan_parquet, sink_parquet
from aiplatform_ml.engine.feature_store_soa import OnlineFeatureStoreSoA
from aiplatform_ml.transformations.drift_prep import compute_zone_proxies
from aiplatform_ml.transformations.features import compute_offline_features_exact
from aiplatform_ml.transformations.silver import bronze_to_silver
from aiplatform_ml.transformations.validation import validate_schema


def test_prediction_schema_json_matches_pydantic_contract() -> None:
    """Ensure PredictionRequest stays synced with contracts/prediction.schema.json."""
    schema_path = Path(__file__).resolve().parents[3] / "contracts" / "prediction.schema.json"
    contract = json.loads(schema_path.read_text(encoding="utf-8"))

    assert set(contract["required"]) == set(PredictionRequest.model_fields.keys())
    assert contract["additionalProperties"] is False

    req = PredictionRequest(
        request_id="r-1",
        tenant_id="payments_fraud",
        entity_id=1,
        zone_id=11,
        timestamp_epoch_ms=100,
        features=[0.5, 1.0, 2.0],
    )
    assert req.zone_id == 11

    with pytest.raises(ValidationError):
        PredictionRequest(
            request_id="r-nan",
            tenant_id="payments_fraud",
            entity_id=1,
            zone_id=0,
            timestamp_epoch_ms=100,
            features=[float("nan"), 1.0, 2.0],
        )


def test_validation_and_io_error_branches(tmp_path: Path) -> None:
    missing_df = pl.DataFrame({"event_id": pl.Series([1], dtype=pl.UInt64())}).lazy()
    res_missing = validate_schema(missing_df, BRONZE_EVENTS_SCHEMA, layer="bronze")
    assert isinstance(res_missing, Err)
    assert "tenant_id" in res_missing.error.missing_columns

    wrong_type = pl.DataFrame(
        {
            "event_id": pl.Series(["bad"], dtype=pl.Utf8()),
            "tenant_id": pl.Series(["payments_fraud"], dtype=pl.Utf8()),
            "entity_id": pl.Series([1], dtype=pl.UInt32()),
            "merchant_id": pl.Series([1], dtype=pl.UInt32()),
            "pos_id": pl.Series([1], dtype=pl.UInt32()),
            "zone_id": pl.Series([0], dtype=pl.UInt8()),
            "timestamp_ms": pl.Series([1], dtype=pl.Int64()),
            "amount_brl": pl.Series([10.0], dtype=pl.Float32()),
            "label": pl.Series([0], dtype=pl.UInt8()),
            "label_available_ms": pl.Series([1], dtype=pl.Int64()),
        }
    ).lazy()
    res_type = validate_schema(wrong_type, BRONZE_EVENTS_SCHEMA, layer="bronze")
    assert isinstance(res_type, Err)
    assert len(res_type.error.type_mismatches) == 1
    assert isinstance(bronze_to_silver(wrong_type), Err)

    assert isinstance(scan_parquet(tmp_path / "missing.parquet"), Err)
    assert isinstance(scan_parquet(tmp_path / ".." / "outside.parquet", base_dir=tmp_path), Err)

    out = tmp_path / "sub" / "test.parquet"
    sink_res = sink_parquet(pl.DataFrame({"a": [1, 2]}).lazy(), out, base_dir=tmp_path)
    assert isinstance(sink_res, Ok)
    scan_res = scan_parquet(out, base_dir=tmp_path)
    assert isinstance(scan_res, Ok)
    rows = query_duckdb(
        "SELECT COUNT(*) FROM read_parquet(?)",
        params=[str(out)],
        allowed_dir=tmp_path,
    )
    assert rows[0] == (2,)

    # DuckDB external access outside allowed_dir must fail
    with pytest.raises(duckdb.Error):
        query_duckdb("SELECT * FROM read_csv('/etc/passwd')", allowed_dir=tmp_path)


def test_empty_inputs_and_api_bootstrap(tmp_path: Path) -> None:
    empty_df = pl.DataFrame(
        {
            "event_id": pl.Series([], dtype=pl.UInt64()),
            "entity_id": pl.Series([], dtype=pl.UInt32()),
            "timestamp_ms": pl.Series([], dtype=pl.Int64()),
            "amount_brl": pl.Series([], dtype=pl.Float32()),
        }
    )
    feat_empty = compute_offline_features_exact(empty_df)
    assert feat_empty.is_empty()
    assert compute_zone_proxies(pl.DataFrame({"zone_id": [], "score": []})) == []

    workers = ensure_serving_workers(tmp_path, n_features=3)
    assert set(workers.keys()) == {"payments_fraud", "credit_risk"}
    app = create_app(workers)

    routes = {r.path: r.endpoint for r in app.routes if isinstance(r, APIRoute)}
    assert routes["/health"]() == {"status": "ok"}
    assert routes["/"].__name__ == "root"

    pred = routes["/predict"](
        PredictionRequest(
            request_id="req-api-1",
            tenant_id="credit_risk",
            entity_id=7,
            zone_id=2,
            timestamp_epoch_ms=1000,
            features=list(np.array([0.5, 1.0, -0.5], dtype=np.float32)),
        )
    )
    assert 0.0 <= pred.score <= 1.0

    # Arity mismatch returns HTTP 422 instead of unhandled ValueError
    with pytest.raises(HTTPException) as arity_exc:
        routes["/predict"](
            PredictionRequest(
                request_id="req-bad-arity",
                tenant_id="credit_risk",
                entity_id=7,
                zone_id=2,
                timestamp_epoch_ms=1000,
                features=[0.5, 1.0],
            )
        )
    assert arity_exc.value.status_code == 422

    # Float64 -> float32 overflow returns HTTP 422 instead of HTTP 500
    with pytest.raises(HTTPException) as overflow_exc:
        routes["/predict"](
            PredictionRequest(
                request_id="req-bad-overflow",
                tenant_id="credit_risk",
                entity_id=7,
                zone_id=2,
                timestamp_epoch_ms=1000,
                features=[1e39, 1.0, 2.0],
            )
        )
    assert overflow_exc.value.status_code == 422

    # Tampered ONNX digest is rejected on reload
    tampered = tmp_path / "payments_fraud" / "1.0.0" / "model.onnx"
    tampered.write_bytes(b"corrupted-onnx")
    with pytest.raises(ValueError, match="digest mismatch"):
        ensure_serving_workers(tmp_path, n_features=3)

    empty_app = create_app({})
    empty_routes = {r.path: r.endpoint for r in empty_app.routes if isinstance(r, APIRoute)}
    with pytest.raises(HTTPException) as exc_info:
        empty_routes["/predict"](
            PredictionRequest(
                request_id="req-api-2",
                tenant_id="payments_fraud",
                entity_id=1,
                zone_id=0,
                timestamp_epoch_ms=1000,
                features=[1.0, 2.0, 3.0],
            )
        )
    assert exc_info.value.status_code == 404


def test_cli_generate_and_soa_ring_eviction(tmp_path: Path) -> None:
    """Cover simulator_io, cli._cmd_generate, FeatureSpec default, and SoA ring shift."""
    spec = FeatureSpec(name="f", window_seconds=60, agg="count", null_policy="zero")
    assert spec.default_value() == 0.0

    store = OnlineFeatureStoreSoA(max_entities=1, max_events_per_entity=2)
    store.ingest(0, 1000, 10.0)
    store.ingest(0, 2000, 20.0)
    store.ingest(0, 3000, 30.0)
    vec = store.get_features(0, 4000)
    assert float(vec[0]) == 2.0
    assert float(vec[1]) == 50.0

    assert _cmd_generate(tmp_path, total_events=0) == 1
    assert _cmd_generate(tmp_path, total_events=300) == 0
    assert (tmp_path / "silver" / "events.parquet").exists()
