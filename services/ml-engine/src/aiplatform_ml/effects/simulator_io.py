"""Vectorized 365-day synthetic data generator for XYZ Fintech (RMSP, 12 zones)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from aiplatform_ml.domain.constants import RMSP_ZONES, TENANTS
from aiplatform_ml.domain.result import Err, IOErrorInfo, Ok, Result
from aiplatform_ml.effects.io import _validate_path, sink_parquet

MS_PER_HOUR = 3_600_000
MS_PER_DAY = 86_400_000
START_EPOCH_MS = 1_735_689_600_000  # 2025-01-01T00:00:00Z


@dataclass(frozen=True, slots=True)
class SimConfig:
    """Parameters for the 365-day RMSP synthetic dataset."""

    seed: int = 42
    days: int = 365
    total_events: int = 600_000
    n_customers: int = 50_000
    n_merchants: int = 10_000
    n_pos: int = 15_000


def generate_bronze_dataset(
    bronze_dir: Path,
    cfg: SimConfig = SimConfig(),
    base_dir: Path | None = None,
) -> Result[dict[str, Path], IOErrorInfo]:
    """Generate vectorized XYZ dimensions and 365-day events into Parquet ZSTD."""
    effective_base = base_dir if base_dir is not None else bronze_dir
    dir_err = _validate_path(bronze_dir, effective_base)
    if dir_err is not None:
        return Err(dir_err)
    rng = np.random.default_rng(cfg.seed)
    n_zones = len(RMSP_ZONES)

    # 1. Dimensions: zones, customers, merchants (Zipf-like revenue tier), POS
    zone_ids = np.arange(n_zones, dtype=np.uint8)
    zones_df = pl.DataFrame(
        {
            "zone_id": zone_ids,
            "zone_name": list(RMSP_ZONES),
            "base_risk": np.linspace(0.015, 0.045, n_zones, dtype=np.float32),
        }
    )

    cust_zones = rng.integers(0, n_zones, size=cfg.n_customers, dtype=np.uint8)
    customers_df = pl.DataFrame(
        {
            "entity_id": np.arange(cfg.n_customers, dtype=np.uint32),
            "home_zone_id": cust_zones,
            "credit_score": rng.integers(300, 950, size=cfg.n_customers, dtype=np.uint16),
        }
    )

    merch_zones = rng.integers(0, n_zones, size=cfg.n_merchants, dtype=np.uint8)
    # Zipf-like popularity weights for merchants
    raw_weights = 1.0 / np.power(np.arange(1, cfg.n_merchants + 1, dtype=np.float64), 0.85)
    merch_probs = raw_weights / raw_weights.sum()
    merchants_df = pl.DataFrame(
        {
            "merchant_id": np.arange(cfg.n_merchants, dtype=np.uint32),
            "zone_id": merch_zones,
            "revenue_weight": merch_probs.astype(np.float32),
        }
    )

    pos_df = pl.DataFrame(
        {
            "pos_id": np.arange(cfg.n_pos, dtype=np.uint32),
            "merchant_id": rng.integers(0, cfg.n_merchants, size=cfg.n_pos, dtype=np.uint32),
        }
    )

    # 2. Events diluted across 365 days
    n = cfg.total_events
    tenant_probs = np.array([0.65, 0.25, 0.10], dtype=np.float64)
    tenant_idx = rng.choice(len(TENANTS), size=n, p=tenant_probs)
    tenant_arr = np.array(TENANTS, dtype=object)[tenant_idx]

    day_offsets = rng.integers(0, cfg.days, size=n, dtype=np.int64)
    hour_offsets = rng.integers(0, 24, size=n, dtype=np.int64)
    ms_jitter = rng.integers(0, MS_PER_HOUR, size=n, dtype=np.int64)
    timestamp_ms = (
        START_EPOCH_MS + day_offsets * MS_PER_DAY + hour_offsets * MS_PER_HOUR + ms_jitter
    )

    entity_id = rng.integers(0, cfg.n_customers, size=n, dtype=np.uint32)
    merchant_id = rng.choice(cfg.n_merchants, size=n, p=merch_probs).astype(np.uint32)
    pos_id = rng.integers(0, cfg.n_pos, size=n, dtype=np.uint32)
    zone_id = merch_zones[merchant_id]

    # Amount with payday & Q4 seasonality
    is_payday = ((day_offsets % 30) <= 5).astype(np.float32)
    is_q4 = (day_offsets >= 270).astype(np.float32)
    base_amount = rng.lognormal(mean=4.2, sigma=0.85, size=n).astype(np.float32)
    amount_brl = (base_amount * (1.0 + 0.15 * is_payday + 0.25 * is_q4)).astype(np.float32)

    # Risk & localized drift shocks (ABC + Zona Leste in Q4)
    shock_mask = (day_offsets >= 270) & ((zone_id == 1) | (zone_id == 6))
    prob_positive = np.where(
        tenant_idx == 0,
        0.025 + 0.015 * (amount_brl > 300.0) + 0.06 * shock_mask,
        np.where(tenant_idx == 1, 0.045 + 0.05 * shock_mask, 0.01),
    )
    label = (rng.random(n) < prob_positive).astype(np.uint8)

    # Delayed ground truth: 7-14d for fraud, 30-90d for credit, 0d for ops
    delay_days = np.where(
        tenant_idx == 0,
        rng.integers(7, 15, size=n, dtype=np.int64),
        np.where(tenant_idx == 1, rng.integers(30, 91, size=n, dtype=np.int64), 0),
    )
    label_available_ms = timestamp_ms + delay_days * MS_PER_DAY

    events_df = pl.DataFrame(
        {
            "event_id": np.arange(n, dtype=np.uint64),
            "tenant_id": pl.Series(tenant_arr, dtype=pl.Utf8()),
            "entity_id": entity_id,
            "merchant_id": merchant_id,
            "pos_id": pos_id,
            "zone_id": zone_id,
            "timestamp_ms": timestamp_ms,
            "amount_brl": amount_brl,
            "label": label,
            "label_available_ms": label_available_ms,
        }
    )

    outputs: dict[str, Path] = {}
    for name, df in (
        ("zones", zones_df),
        ("customers", customers_df),
        ("merchants", merchants_df),
        ("pos_terminals", pos_df),
        ("events", events_df),
    ):
        out_path = bronze_dir / f"{name}.parquet"
        res = sink_parquet(df.lazy(), out_path, base_dir=effective_base)
        if isinstance(res, Err):
            return res
        outputs[name] = res.value

    return Ok(outputs)
