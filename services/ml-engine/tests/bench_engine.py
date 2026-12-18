"""Benchmark harness for Phase 6: latency, throughput, population-scale projection, and RSS."""

from __future__ import annotations

import resource
import tempfile
import time
from pathlib import Path

import numpy as np

from aiplatform_ml.effects.trainer import train_and_export_onnx
from aiplatform_ml.engine.drift_kernels import compute_zone_psi_numba
from aiplatform_ml.engine.feature_store_soa import OnlineFeatureStoreSoA
from aiplatform_ml.engine.inference_ort import OnnxWorker

XYZ_MONTHLY_TRANSACTIONS = 200_000_000
SECONDS_PER_30D_MONTH = 30 * 24 * 3600


def run_benchmarks() -> None:
    """Run latency, sustained throughput, Numba drift, and population-scale benchmarks."""
    rng = np.random.default_rng(42)
    n_train = 3000
    x = rng.normal(0.0, 1.0, size=(n_train, 3)).astype(np.float32)
    y = (x[:, 0] * 1.4 - x[:, 1] * 0.7 > 0).astype(np.int32)

    n_online_samples = 5_000
    with tempfile.TemporaryDirectory() as tmp:
        artifact = train_and_export_onnx(
            tenant_id="payments_fraud",
            model_id="bench-v1",
            version="1.0.0",
            x_train=x[:2000],
            y_train=y[:2000],
            x_val=x[2000:],
            y_val=y[2000:],
            registry_dir=Path(tmp),
        )
        worker = OnnxWorker(artifact.onnx_path, n_features=3, intra_threads=2)
        store = OnlineFeatureStoreSoA(max_entities=1000)

        base_ts = 1_735_689_600_000
        for eid in range(1000):
            store.ingest(eid, base_ts, float(rng.uniform(20.0, 500.0)))

        # Warmup
        for eid in range(100):
            vec = store.get_features(eid, base_ts + 60_000)
            worker.predict_one(vec)

        lat_ms: list[float] = []
        t_start = time.perf_counter()
        for i in range(n_online_samples):
            eid = i % 1000
            t0 = time.perf_counter()
            vec = store.get_features(eid, base_ts + 60_000)
            _ = worker.predict_one(vec)
            lat_ms.append((time.perf_counter() - t0) * 1000.0)
        total_online_s = time.perf_counter() - t_start

    p50, p95, p99 = np.percentile(lat_ms, [50, 95, 99])
    online_rps = n_online_samples / total_online_s

    # Numba PSI benchmark on 1,000,000 transactions across 12 RMSP zones
    n_drift = 1_000_000
    zones = rng.integers(0, 12, size=n_drift, dtype=np.uint8)
    ref_v = rng.normal(0.0, 1.0, size=n_drift).astype(np.float32)
    cur_v = rng.normal(0.1, 1.0, size=n_drift).astype(np.float32)
    edges = np.linspace(-3.0, 3.0, 11, dtype=np.float32)

    # Warmup JIT
    _ = compute_zone_psi_numba(ref_v[:1000], zones[:1000], cur_v[:1000], zones[:1000], edges, 12)
    t0 = time.perf_counter()
    _ = compute_zone_psi_numba(ref_v, zones, cur_v, zones, edges, 12)
    drift_ms = (time.perf_counter() - t0) * 1000.0
    drift_eps = n_drift / (drift_ms / 1000.0)

    # Population scale (200M/month)
    avg_rps_xyz = XYZ_MONTHLY_TRANSACTIONS / SECONDS_PER_30D_MONTH
    peak_5x_rps_xyz = avg_rps_xyz * 5.0
    drift_200m_s = XYZ_MONTHLY_TRANSACTIONS / drift_eps

    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    print(
        f"ONLINE_SAMPLES={n_online_samples} "
        f"p50={p50:.3f} p95={p95:.3f} p99={p99:.3f} rps={online_rps:.0f}"
    )
    print(f"DRIFT_SAMPLES={n_drift} NUMBA_PSI_MS={drift_ms:.3f} THROUGHPUT_EPS={drift_eps:.0f}")
    print(
        f"XYZ_200M_MO avg_rps={avg_rps_xyz:.1f} peak5x_rps={peak_5x_rps_xyz:.1f} "
        f"headroom_x={online_rps / peak_5x_rps_xyz:.1f} drift_200m_time_s={drift_200m_s:.2f}"
    )
    print(f"PEAK_RSS_MB={rss_mb:.1f}")


if __name__ == "__main__":
    run_benchmarks()
