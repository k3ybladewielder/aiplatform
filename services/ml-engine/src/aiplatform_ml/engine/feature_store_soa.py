"""DOD Online Feature Store using contiguous SoA arrays and dense entity indexing."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from aiplatform_ml.domain.feature_catalog import SHARED_FEATURE_SPECS

MS_24H = 24 * 3600 * 1000
MS_7D = 7 * 24 * 3600 * 1000


class OnlineFeatureStoreSoA:
    """Contiguous SoA online feature store with zero-allocation hot-path lookups.

    Stores per-entity event history in pre-allocated contiguous NumPy arrays
    (timestamps: int64, amounts: float32) indexed by dense entity_id -> slot.
    """

    def __init__(self, max_entities: int, max_events_per_entity: int = 256) -> None:
        self._max_entities = max_entities
        self._cap = max_events_per_entity
        # Dense SoA buffers: Hot data contiguous in memory
        self._timestamps: NDArray[np.int64] = np.zeros(
            (max_entities, max_events_per_entity), dtype=np.int64
        )
        self._amounts: NDArray[np.float32] = np.zeros(
            (max_entities, max_events_per_entity), dtype=np.float32
        )
        self._counts: NDArray[np.int32] = np.zeros(max_entities, dtype=np.int32)
        self._out_buf: NDArray[np.float32] = np.zeros(
            len(SHARED_FEATURE_SPECS), dtype=np.float32
        )

    def ingest(self, entity_id: int, timestamp_ms: int, amount_brl: float) -> None:
        """Append an event for entity_id into its contiguous slot."""
        idx = int(self._counts[entity_id])
        if idx < self._cap:
            self._timestamps[entity_id, idx] = timestamp_ms
            self._amounts[entity_id, idx] = np.float32(amount_brl)
            self._counts[entity_id] = idx + 1
        else:
            # Shift window left when ring capacity reached
            self._timestamps[entity_id, :-1] = self._timestamps[entity_id, 1:]
            self._amounts[entity_id, :-1] = self._amounts[entity_id, 1:]
            self._timestamps[entity_id, -1] = timestamp_ms
            self._amounts[entity_id, -1] = np.float32(amount_brl)

    def get_features(self, entity_id: int, query_ts_ms: int) -> NDArray[np.float32]:
        """Compute point-in-time features in [t - W, t) into pre-allocated buffer."""
        n = int(self._counts[entity_id])
        if n == 0:
            self._out_buf[0] = np.float32(0.0)
            self._out_buf[1] = np.float32(0.0)
            self._out_buf[2] = np.float32(-1.0)
            return self._out_buf

        ts = self._timestamps[entity_id, :n]
        amt = self._amounts[entity_id, :n]

        mask_24h = (ts >= query_ts_ms - MS_24H) & (ts < query_ts_ms)
        mask_7d = (ts >= query_ts_ms - MS_7D) & (ts < query_ts_ms)

        cnt_24h = int(np.count_nonzero(mask_24h))
        sum_24h = float(np.sum(amt[mask_24h], dtype=np.float32)) if cnt_24h > 0 else 0.0

        cnt_7d = int(np.count_nonzero(mask_7d))
        mean_7d = float(np.mean(amt[mask_7d], dtype=np.float32)) if cnt_7d > 0 else -1.0

        self._out_buf[0] = np.float32(cnt_24h)
        self._out_buf[1] = np.float32(sum_24h)
        self._out_buf[2] = np.float32(mean_7d)
        return self._out_buf
