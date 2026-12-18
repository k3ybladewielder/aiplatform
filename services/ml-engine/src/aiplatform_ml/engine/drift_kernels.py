"""DOD Numba-accelerated regional drift kernels (PSI & KS) across RMSP zones."""

from __future__ import annotations

import numpy as np
from numba import njit, prange
from numpy.typing import NDArray
from scipy.stats import ks_2samp

from aiplatform_ml.domain.constants import MIN_SAMPLES_PER_ZONE


@njit(cache=True)
def _fill_zone_hist(
    values: NDArray[np.float32],
    zones: NDArray[np.uint8],
    target_zone: int,
    bin_edges: NDArray[np.float32],
) -> tuple[NDArray[np.float32], int]:
    """Build histogram counts for a single zone."""
    n_bins = len(bin_edges) - 1
    hist = np.zeros(n_bins, dtype=np.float32)
    count = 0
    for i in range(len(values)):
        if zones[i] == target_zone:
            v = values[i]
            b = n_bins - 1
            for k in range(n_bins):
                if v < bin_edges[k + 1]:
                    b = k
                    break
            hist[b] += 1.0
            count += 1
    return hist, count


@njit(parallel=True, cache=True)
def compute_zone_psi_numba(
    ref_values: NDArray[np.float32],
    ref_zones: NDArray[np.uint8],
    cur_values: NDArray[np.float32],
    cur_zones: NDArray[np.uint8],
    bin_edges: NDArray[np.float32],
    n_zones: int,
) -> NDArray[np.float32]:
    """Compute Population Stability Index (PSI) per RMSP zone in parallel over SoA arrays."""
    n_bins = len(bin_edges) - 1
    psi_out = np.zeros(n_zones, dtype=np.float32)
    eps = np.float32(1e-6)

    for z in prange(n_zones):
        ref_hist, ref_cnt = _fill_zone_hist(ref_values, ref_zones, z, bin_edges)
        cur_hist, cur_cnt = _fill_zone_hist(cur_values, cur_zones, z, bin_edges)

        if ref_cnt >= MIN_SAMPLES_PER_ZONE and cur_cnt >= MIN_SAMPLES_PER_ZONE:
            psi = np.float32(0.0)
            for b in range(n_bins):
                p = max(ref_hist[b] / np.float32(ref_cnt), eps)
                q = max(cur_hist[b] / np.float32(cur_cnt), eps)
                psi += (q - p) * np.log(q / p)
            psi_out[z] = psi

    return psi_out


def compute_zone_ks(
    ref_values: NDArray[np.float32],
    ref_zones: NDArray[np.uint8],
    cur_values: NDArray[np.float32],
    cur_zones: NDArray[np.uint8],
    n_zones: int,
) -> NDArray[np.float32]:
    """Compute Kolmogorov-Smirnov (KS) p-values per RMSP zone."""
    pvals = np.ones(n_zones, dtype=np.float32)
    for z in range(n_zones):
        r = ref_values[ref_zones == z]
        c = cur_values[cur_zones == z]
        if len(r) >= MIN_SAMPLES_PER_ZONE and len(c) >= MIN_SAMPLES_PER_ZONE:
            res = ks_2samp(r, c)
            pvals[z] = np.float32(res.pvalue)
    return pvals
