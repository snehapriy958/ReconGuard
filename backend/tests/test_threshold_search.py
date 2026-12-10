import numpy as np

from ml.threshold_search import dense_threshold_grid, select_thresholds, weighted_cost_surface


def test_dense_grid_contains_theoretical_thresholds_and_enforces_strict_order():
    grid = dense_threshold_grid()
    assert np.isclose(grid, 1 / 3, rtol=0, atol=1e-15).any()
    assert np.isclose(grid, 0.90, rtol=0, atol=1e-15).any()
    assert np.all(np.diff(grid) > 0)
    y = np.array([0, 1, 1, 0], dtype=np.int8)
    p = np.array([0.1, 0.4, 0.8, 0.95])
    surface = weighted_cost_surface(y, p, grid)
    low_idx, high_idx = select_thresholds(surface, grid, y, p)
    assert grid[low_idx] < grid[high_idx]
    assert np.isinf(np.diag(surface)).all()
    lower_indices = np.tril_indices(len(grid), k=-1)
    assert np.isinf(surface[lower_indices]).all()
