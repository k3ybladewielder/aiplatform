"""DOD Online Feature Store using contiguous SoA arrays partitioned per tenant."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from aiplatform_ml.domain.feature_catalog import SHARED_FEATURE_SPECS

MS_24H = 24 * 3600 * 1000
MS_7D = 7 * 24 * 3600 * 1000


@dataclass(slots=True)
class _TenantSoABuffers:
    """Contiguous SoA ring buffers isolated to a single tenant."""

    timestamps: NDArray[np.int64]
    amounts: NDArray[np.float32]
    counts: NDArray[np.int32]


class OnlineFeatureStoreSoA:
    """Contiguous SoA online feature store with tenant isolation and bounds checks.

    Stores per-entity event history in pre-allocated contiguous NumPy arrays
    (timestamps: int64, amounts: float32) isolated per tenant_id and guarded
    against out-of-bounds/negative entity_id indexing and concurrent races.
    """

    def __init__(self, max_entities: int, max_events_per_entity: int = 256) -> None:
        if max_entities <= 0 or max_events_per_entity <= 0:
            raise ValueError("max_entities and max_events_per_entity must be positive")
        self._max_entities = max_entities
        self._cap = max_events_per_entity
        self._stores: dict[str, _TenantSoABuffers] = {}
        self._lock = threading.Lock()
        self._out_buf: NDArray[np.float32] = np.zeros(
            len(SHARED_FEATURE_SPECS), dtype=np.float32
        )

    def _validate_entity_id(self, entity_id: int) -> int:
        if isinstance(entity_id, bool) or not isinstance(entity_id, (int, np.integer)):
            raise TypeError(f"entity_id must be an integer, got {type(entity_id).__name__}")
        eid = int(entity_id)
        if not (0 <= eid < self._max_entities):
            raise ValueError(f"entity_id {eid} out of bounds [0, {self._max_entities})")
        return eid

    def _validate_tenant_id(self, tenant_id: str) -> str:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id must be a non-empty string")
        return tenant_id

    def _get_or_create_store(self, tenant_id: str) -> _TenantSoABuffers:
        clean_tenant = self._validate_tenant_id(tenant_id)
        store = self._stores.get(clean_tenant)
        if store is None:
            store = _TenantSoABuffers(
                timestamps=np.zeros((self._max_entities, self._cap), dtype=np.int64),
                amounts=np.zeros((self._max_entities, self._cap), dtype=np.float32),
                counts=np.zeros(self._max_entities, dtype=np.int32),
            )
            self._stores[clean_tenant] = store
        return store

    def ingest(
        self,
        entity_id: int,
        timestamp_ms: int,
        amount_brl: float,
        tenant_id: str = "default",
    ) -> None:
        """Append an event for (tenant_id, entity_id) into its contiguous slot."""
        eid = self._validate_entity_id(entity_id)
        if not math.isfinite(amount_brl):
            raise ValueError("amount_brl must be finite")
        with self._lock:
            store = self._get_or_create_store(tenant_id)
            idx = int(store.counts[eid])
            if idx < self._cap:
                store.timestamps[eid, idx] = timestamp_ms
                store.amounts[eid, idx] = np.float32(amount_brl)
                store.counts[eid] = idx + 1
            else:
                store.timestamps[eid, :-1] = store.timestamps[eid, 1:]
                store.amounts[eid, :-1] = store.amounts[eid, 1:]
                store.timestamps[eid, -1] = timestamp_ms
                store.amounts[eid, -1] = np.float32(amount_brl)

    def get_features(
        self,
        entity_id: int,
        query_ts_ms: int,
        tenant_id: str = "default",
    ) -> NDArray[np.float32]:
        """Compute point-in-time features in [t - W, t) partitioned by tenant_id."""
        eid = self._validate_entity_id(entity_id)
        clean_tenant = self._validate_tenant_id(tenant_id)
        with self._lock:
            store = self._stores.get(clean_tenant)
            n = int(store.counts[eid]) if store is not None else 0
            if store is None or n == 0:
                self._out_buf[0] = np.float32(0.0)
                self._out_buf[1] = np.float32(0.0)
                self._out_buf[2] = np.float32(-1.0)
                return self._out_buf.copy()

            ts = store.timestamps[eid, :n]
            amt = store.amounts[eid, :n]
            mask_24h = (ts >= query_ts_ms - MS_24H) & (ts < query_ts_ms)
            mask_7d = (ts >= query_ts_ms - MS_7D) & (ts < query_ts_ms)

            cnt_24h = int(np.count_nonzero(mask_24h))
            sum_24h = float(np.sum(amt[mask_24h], dtype=np.float32)) if cnt_24h > 0 else 0.0
            cnt_7d = int(np.count_nonzero(mask_7d))
            mean_7d = float(np.mean(amt[mask_7d], dtype=np.float32)) if cnt_7d > 0 else -1.0

            self._out_buf[0] = np.float32(cnt_24h)
            self._out_buf[1] = np.float32(sum_24h)
            self._out_buf[2] = np.float32(mean_7d)
            return self._out_buf.copy()
