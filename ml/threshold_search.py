"""Deterministic, dense three-way decision threshold search."""
from __future__ import annotations

import numpy as np


def dense_threshold_grid() -> np.ndarray:
    """0.01..0.99 by 0.01 plus the exact calibrated-probability LOW=1/3."""
    return np.unique(np.r_[np.arange(1, 100, dtype=np.float64) / 100.0, 1.0 / 3.0])


def weighted_cost_surface(y: np.ndarray, p: np.ndarray, grid: np.ndarray,
                          weights: np.ndarray | None = None, *, fp_cost: float = 10,
                          fn_cost: float = 3, review_cost: float = 1) -> np.ndarray:
    """Return cost matrix indexed [low_index, high_index], infinity when LOW>=HIGH."""
    y = np.asarray(y, dtype=np.int8)
    p = np.asarray(p, dtype=np.float64)
    w = np.ones(len(y), dtype=np.float64) if weights is None else np.asarray(weights, dtype=np.float64)
    order = np.argsort(p, kind="mergesort")
    ps, ys, ws = p[order], y[order], w[order]
    pos_prefix = np.r_[0.0, np.cumsum(ws * (ys == 1), dtype=np.float64)]
    neg_prefix = np.r_[0.0, np.cumsum(ws * (ys == 0), dtype=np.float64)]
    idx = np.searchsorted(ps, grid, side="left")
    pos_below, neg_below = pos_prefix[idx], neg_prefix[idx]
    total = float(w.sum())
    pos_total = float(pos_prefix[-1])
    neg_total = float(neg_prefix[-1])
    below_total = pos_below + neg_below
    low_below = below_total[:, None]
    high_below = below_total[None, :]
    fn = pos_below[:, None]
    fp = neg_total - neg_below[None, :]
    reviews = high_below - low_below
    surface = fp_cost * fp + fn_cost * fn + review_cost * reviews
    invalid = np.tril(np.ones(surface.shape, dtype=bool), k=0)
    surface[invalid] = np.inf  # strict LOW < HIGH
    return surface


def select_thresholds(surface: np.ndarray, grid: np.ndarray, y: np.ndarray | None = None,
                      p: np.ndarray | None = None,
                      weights: np.ndarray | None = None) -> tuple[int, int]:
    """Minimize total cost; ties minimize review volume, then prefer high HIGH."""
    valid = np.isfinite(surface)
    min_cost = float(np.min(surface[valid]))
    tied = np.argwhere(valid & (surface == min_cost))
    def tie_key(pair):
        i,j=pair
        review_mask = (p >= grid[i]) & (p < grid[j]) if p is not None else None
        review_count = float(np.sum(weights[review_mask])) if review_mask is not None and weights is not None else (
            int(np.count_nonzero(review_mask)) if review_mask is not None else 0)
        return (-review_count, grid[j], -grid[i])
    low_i, high_i = max(((int(i), int(j)) for i, j in tied), key=tie_key)
    return low_i, high_i


def surface_rows(y: np.ndarray, p: np.ndarray, grid: np.ndarray, source_records: int,
                 *, fp_cost: int = 10, fn_cost: int = 3, review_cost: int = 1) -> list[dict]:
    """Full auditable cost surface with confusion/policy counts and source record rate."""
    rows=[]
    for li, low in enumerate(grid):
        for hi, high in enumerate(grid):
            if not low < high:
                continue
            high_mask=p>=high; low_mask=p<low; review=~(high_mask|low_mask)
            fp=int(((y==0)&high_mask).sum()); fn=int(((y==1)&low_mask).sum()); rv=int(review.sum())
            total=fp_cost*fp+fn_cost*fn+review_cost*rv
            rows.append({"low":float(low),"high":float(high),"false_positives":fp,
              "false_negatives":fn,"reviews":rv,"total_cost":total,
              "cost_per_1000_source_records":total*1000/max(source_records,1)})
    return rows
