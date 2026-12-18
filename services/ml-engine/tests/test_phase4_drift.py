"""Phase 4 tests: Localized RMSP drift detection (PSI/KS) & short-term proxies."""

from __future__ import annotations

import numpy as np
import polars as pl

from aiplatform_ml.engine.drift_kernels import compute_zone_ks, compute_zone_psi_numba
from aiplatform_ml.transformations.drift_prep import compute_zone_proxies


def test_localized_drift_detected_without_global_false_alarms() -> None:
    rng = np.random.default_rng(123)
    n_zones = 12
    n_per_zone = 1000
    n = n_zones * n_per_zone

    zones = np.repeat(np.arange(n_zones, dtype=np.uint8), n_per_zone)
    ref_vals = rng.normal(0.0, 1.0, size=n).astype(np.float32)

    cur_vals = rng.normal(0.0, 1.0, size=n).astype(np.float32)
    # Inject localized shock ONLY in zone 1 (zona_leste) and zone 6 (abc_sao_bernardo)
    cur_vals[(zones == 1) | (zones == 6)] += 1.5

    edges = np.linspace(-3.0, 3.0, 11, dtype=np.float32)
    psi = compute_zone_psi_numba(ref_vals, zones, cur_vals, zones, edges, n_zones)
    pvals = compute_zone_ks(ref_vals, zones, cur_vals, zones, n_zones)

    assert psi[1] > 0.25
    assert psi[6] > 0.25
    assert pvals[1] < 0.01
    assert pvals[6] < 0.01

    # Unshocked zones remain stable
    for z in range(n_zones):
        if z not in (1, 6):
            assert psi[z] < 0.10


def test_short_term_proxy_flags_shocked_zone() -> None:
    df = pl.DataFrame(
        {
            "zone_id": pl.Series([0, 0, 1, 1], dtype=pl.UInt8()),
            "score": pl.Series([0.1, 0.2, 0.85, 0.90], dtype=pl.Float32()),
        }
    )
    proxies = compute_zone_proxies(df, score_threshold=0.70)
    assert len(proxies) == 2
    assert proxies[0].high_risk_share == 0.0
    assert proxies[1].high_risk_share == 1.0
