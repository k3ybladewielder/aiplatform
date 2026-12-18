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
from aiplatform_ml.effects.bootstrap import _verify_existing_artifact, ensure_serving_workers
from aiplatform_ml.effects.io import query_duckdb, scan_parquet, sink_parquet
from aiplatform_ml.effects.simulator_io import SimConfig, generate_bronze_dataset
from aiplatform_ml.effects.trainer import train_and_export_onnx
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
            "tenant_id": pl.Series([], dtype=pl.Utf8()),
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


def test_security_audit_remediations(tmp_path: Path) -> None:
    """Verify tenant isolation, SoA bounds, symlink/traversal blocks, and TOCTOU fixes."""
    # 1. OnlineFeatureStoreSoA bounds & tenant isolation
    store = OnlineFeatureStoreSoA(max_entities=4, max_events_per_entity=4)
    with pytest.raises(ValueError, match="out of bounds"):
        store.ingest(-1, 1000, 10.0, tenant_id="payments_fraud")
    with pytest.raises(ValueError, match="out of bounds"):
        store.get_features(4, 2000, tenant_id="payments_fraud")
    with pytest.raises(TypeError, match="integer"):
        store.get_features(True, 2000, tenant_id="payments_fraud")

    store.ingest(1, 1000, 500.0, tenant_id="payments_fraud")
    f_fraud = store.get_features(1, 2000, tenant_id="payments_fraud")
    f_credit = store.get_features(1, 2000, tenant_id="credit_risk")
    assert float(f_fraud[0]) == 1.0 and float(f_fraud[1]) == 500.0
    assert float(f_credit[0]) == 0.0 and float(f_credit[1]) == 0.0 and float(f_credit[2]) == -1.0

    # 2. Offline features require tenant_id and isolate tenants
    no_tenant_df = pl.DataFrame(
        {
            "event_id": pl.Series([1], dtype=pl.UInt64()),
            "entity_id": pl.Series([1], dtype=pl.UInt32()),
            "timestamp_ms": pl.Series([1000], dtype=pl.Int64()),
            "amount_brl": pl.Series([50.0], dtype=pl.Float32()),
        }
    )
    with pytest.raises(ValueError, match="tenant_id"):
        compute_offline_features_exact(no_tenant_df)

    multi_df = pl.DataFrame(
        {
            "event_id": pl.Series([1, 2], dtype=pl.UInt64()),
            "tenant_id": pl.Series(["payments_fraud", "credit_risk"], dtype=pl.Utf8()),
            "entity_id": pl.Series([1, 1], dtype=pl.UInt32()),
            "timestamp_ms": pl.Series([1_735_689_600_000, 1_735_689_660_000], dtype=pl.Int64()),
            "amount_brl": pl.Series([500.0, 20.0], dtype=pl.Float32()),
        }
    )
    off = compute_offline_features_exact(multi_df)
    credit_row = off.filter(pl.col("tenant_id") == "credit_risk")
    assert float(credit_row["cust_tx_count_24h"][0]) == 0.0
    assert float(credit_row["cust_amount_sum_24h"][0]) == 0.0

    # 3. scan_parquet immune to post-scan symlink swap TOCTOU
    confined = tmp_path / "confined"
    outside = tmp_path / "outside"
    confined.mkdir()
    outside.mkdir()
    inner_pq = confined / "safe.parquet"
    ext_pq = outside / "secret.parquet"
    pl.DataFrame({"x": [1]}).write_parquet(inner_pq)
    pl.DataFrame({"x": [999]}).write_parquet(ext_pq)
    lf_res = scan_parquet(inner_pq, base_dir=confined)
    assert isinstance(lf_res, Ok)
    inner_pq.unlink()
    inner_pq.symlink_to(ext_pq)
    assert lf_res.value.collect()["x"].to_list() == [1]

    # 4. Ancestor symlink blocked before generate_bronze_dataset writes files
    data_root = tmp_path / "data_root"
    data_root.mkdir()
    escape_dir = tmp_path / "bronze_escape"
    escape_dir.mkdir()
    (data_root / "bronze").symlink_to(escape_dir)
    gen_err = generate_bronze_dataset(
        data_root / "bronze", SimConfig(total_events=20), base_dir=data_root
    )
    assert isinstance(gen_err, Err)
    assert list(escape_dir.iterdir()) == []

    # 5. Registry symlink/traversal blocked before train_and_export_onnx or bootstrap fallback
    reg = tmp_path / "registry"
    reg_escape = tmp_path / "reg_escape"
    reg.mkdir()
    reg_escape.mkdir()
    (reg / "payments_fraud").symlink_to(reg_escape)
    with pytest.raises(ValueError, match="Symlink"):
        ensure_serving_workers(reg, n_features=3)
    assert list(reg_escape.iterdir()) == []

    rng = np.random.default_rng(1)
    x_dummy = rng.normal(size=(20, 3)).astype(np.float32)
    y_dummy = np.array([0, 1] * 10, dtype=np.int32)
    with pytest.raises(ValueError, match="Invalid"):
        train_and_export_onnx("../escape", "m1", "1.0.0", x_dummy, y_dummy, x_dummy, y_dummy, reg)

    # Verified bytes load cleanly without second disk open
    clean_reg = tmp_path / "clean_reg"
    workers = ensure_serving_workers(clean_reg, n_features=3)
    assert _verify_existing_artifact(
        clean_reg / "payments_fraud" / "1.0.0" / "model.onnx",
        clean_reg / "payments_fraud" / "1.0.0" / "model_card.json",
        clean_reg,
        expected_tenant_id="payments_fraud",
    ) is not None
    assert set(workers.keys()) == {"payments_fraud", "credit_risk"}
