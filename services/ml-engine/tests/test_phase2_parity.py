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
            st.sampled_from(["credit_risk", "payments_fraud", "tenant_c"]),
            st.integers(min_value=0, max_value=1),
            st.integers(min_value=1_735_689_600_000, max_value=1_736_900_000_000),
            st.floats(min_value=5.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
        ),
        min_size=1,
        max_size=30,
    )
)
@settings(max_examples=30, deadline=None)
def test_theorem2_online_offline_parity(events: list[tuple[str, int, int, float]]) -> None:
    """Prove online SoA store and offline Polars store agree per (tenant_id, entity_id)."""
    # Deduplicate timestamps per (tenant_id, entity_id) for unambiguous point-in-time ordering
    dedup = {(ten, eid, ts): amt for ten, eid, ts, amt in events}
    sorted_rows = sorted(
        ((ten, eid, ts, amt) for (ten, eid, ts), amt in dedup.items()),
        key=lambda x: (x[0], x[1], x[2]),
    )
    n = len(sorted_rows)

    df = pl.DataFrame(
        {
            "event_id": pl.Series(list(range(n)), dtype=pl.UInt64()),
            "tenant_id": pl.Series([ten for ten, _, _, _ in sorted_rows], dtype=pl.Utf8()),
            "entity_id": pl.Series([eid for _, eid, _, _ in sorted_rows], dtype=pl.UInt32()),
            "timestamp_ms": pl.Series([ts for _, _, ts, _ in sorted_rows], dtype=pl.Int64()),
            "amount_brl": pl.Series([amt for _, _, _, amt in sorted_rows], dtype=pl.Float32()),
        }
    )

    offline = compute_offline_features_exact(df)
    online = OnlineFeatureStoreSoA(max_entities=2)

    for i, (ten, eid, ts, amt) in enumerate(sorted_rows):
        online_vec = online.get_features(eid, ts, tenant_id=ten).copy()
        offline_vec = np.array(
            [
                offline["cust_tx_count_24h"][i],
                offline["cust_amount_sum_24h"][i],
                offline["cust_amount_mean_7d"][i],
            ],
            dtype=np.float32,
        )
        np.testing.assert_allclose(online_vec, offline_vec, rtol=1e-4, atol=1e-4)
        online.ingest(eid, ts, amt, tenant_id=ten)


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
