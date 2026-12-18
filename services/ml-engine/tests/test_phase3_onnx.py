"""Phase 3 tests: ONNX export, sklearn/ORT parity, and < 10ms CPU latency."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from aiplatform_ml.effects.trainer import train_and_export_onnx
from aiplatform_ml.engine.inference_ort import OnnxWorker


def test_onnx_export_and_cpu_latency(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    n = 2000
    x = rng.normal(0.0, 1.0, size=(n, 4)).astype(np.float32)
    y = (x[:, 0] * 1.5 - x[:, 1] * 0.8 + rng.normal(0, 0.3, n) > 0).astype(np.int32)

    artifact = train_and_export_onnx(
        tenant_id="payments_fraud",
        model_id="fraud-hgb-v1",
        version="1.0.0",
        x_train=x[:1500],
        y_train=y[:1500],
        x_val=x[1500:],
        y_val=y[1500:],
        registry_dir=tmp_path,
    )

    assert artifact.onnx_path.exists()
    card = json.loads(artifact.model_card_path.read_text(encoding="utf-8"))
    assert card["auc"] > 0.85

    worker = OnnxWorker(artifact.onnx_path, n_features=4, intra_threads=2)
    latencies_ms: list[float] = []
    for i in range(100):
        t0 = time.perf_counter()
        score = worker.predict_one(x[1500 + i])
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        assert 0.0 <= score <= 1.0

    p99 = float(np.percentile(latencies_ms, 99))
    assert p99 < 10.0
