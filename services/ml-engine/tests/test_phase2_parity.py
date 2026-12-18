"""Phase 2 tests: Theorem 2 (Online/Offline Parity) & Skew Impact Experiment."""

from __future__ import annotations

import numpy as np
import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from aiplatform_ml.engine.feature_store_soa import OnlineFeatureStoreSoA
from aiplatform_ml.transformations.features import compute_offline_features_exact


@given(
    events=st.lists(
        st.tuples(
            st.integers(min_value=1_735_689_600_000, max_value=1_736_900_000_000),
            st.floats(min_value=5.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
        ),
        min_size=1,
        max_size=25,
    )
)
@settings(max_examples=30, deadline=None)
def test_theorem2_online_offline_parity(events: list[tuple[int, float]]) -> None:
    """Prove online SoA store and offline Polars store agree within 1e-4 (float32)."""
    # Ensure strictly increasing timestamps for unambiguous point-in-time ordering
    unique_sorted = sorted({ts: amt for ts, amt in events}.items(), key=lambda x: x[0])
    n = len(unique_sorted)

    df = pl.DataFrame(
        {
            "event_id": pl.Series(list(range(n)), dtype=pl.UInt64()),
            "tenant_id": pl.Series(["payments_fraud"] * n, dtype=pl.Utf8()),
            "entity_id": pl.Series([0] * n, dtype=pl.UInt32()),
            "timestamp_ms": pl.Series([ts for ts, _ in unique_sorted], dtype=pl.Int64()),
            "amount_brl": pl.Series([amt for _, amt in unique_sorted], dtype=pl.Float32()),
        }
    )

    offline = compute_offline_features_exact(df)
    online = OnlineFeatureStoreSoA(max_entities=1)

    for i, (ts, amt) in enumerate(unique_sorted):
        online_vec = online.get_features(0, ts, tenant_id="payments_fraud").copy()
        offline_vec = np.array(
            [
                offline["cust_tx_count_24h"][i],
                offline["cust_amount_sum_24h"][i],
                offline["cust_amount_mean_7d"][i],
            ],
            dtype=np.float32,
        )
        np.testing.assert_allclose(online_vec, offline_vec, rtol=1e-4, atol=1e-4)
        online.ingest(0, ts, amt, tenant_id="payments_fraud")


def test_skew_impact_experiment() -> None:
    """Demonstrate AUC degradation under intentional training/serving skew vs. unified store."""
    rng = np.random.default_rng(42)
    n = 4000
    x_clean = rng.normal(0.0, 1.0, size=(n, 3)).astype(np.float32)
    logits = 1.8 * x_clean[:, 0] - 1.2 * x_clean[:, 1] + 0.9 * x_clean[:, 2]
    y = (rng.random(n) < (1.0 / (1.0 + np.exp(-logits)))).astype(np.int32)

    clf = HistGradientBoostingClassifier(max_iter=40, random_state=42)
    clf.fit(x_clean[:2500], y[:2500])

    x_test = x_clean[2500:]
    y_test = y[2500:]
    auc_unified = roc_auc_score(y_test, clf.predict_proba(x_test)[:, 1])

    # Intentional skew: wrong null-fill (-1.0) & shifted window scale
    x_skewed = x_test.copy()
    x_skewed[:, 0] = -1.0
    x_skewed[:, 1] = x_skewed[:, 1] * 0.1
    auc_skewed = roc_auc_score(y_test, clf.predict_proba(x_skewed)[:, 1])

    assert auc_unified > 0.80
    assert auc_unified - auc_skewed > 0.10
