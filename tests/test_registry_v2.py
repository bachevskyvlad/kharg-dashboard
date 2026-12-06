"""
Registry and config invariants.

Checks:
  - Kharg tanks are untouched (total count, first tank radius)
  - DB_FLOOR constant is defined in config
  - compute_volumes calibration freeze
"""
import sys
import os
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_db_floor_defined():
    from config import DB_FLOOR
    assert DB_FLOOR == -5.0


def test_registry_kharg_untouched():
    from tank_registry import LOCATIONS
    kharg = next(t for t in LOCATIONS if t["id"] == "kharg")
    assert len(kharg["tanks"]) == 47
    # First tank must remain a t60
    assert kharg["tanks"][0]["radius_m"] == 60


def test_compute_volumes_calibration_freeze():
    """db_min_override / db_max_override bypass percentile computation."""
    import pandas as pd
    import numpy as np
    from volume import compute_volumes

    rng = np.random.default_rng(42)
    n = 50
    df = pd.DataFrame({
        "date": pd.date_range("2020-01-01", periods=n, freq="6D"),
        "tank_id": [f"t_{i % 5}" for i in range(n)],
        "db_mean": rng.uniform(2, 10, n),
        "radius_m": [40.0] * n,
        "h_max": [14.0] * n,
    })

    _, dB_min_auto, dB_max_auto = compute_volumes(df.copy())

    frozen_min, frozen_max = 3.0, 9.0
    _, dB_min_frozen, dB_max_frozen = compute_volumes(
        df.copy(), db_min_override=frozen_min, db_max_override=frozen_max
    )

    assert dB_min_frozen == frozen_min
    assert dB_max_frozen == frozen_max
    # Auto values should differ from the frozen ones (unless unlucky with RNG)
    assert round(dB_min_auto, 3) != frozen_min or round(dB_max_auto, 3) != frozen_max
