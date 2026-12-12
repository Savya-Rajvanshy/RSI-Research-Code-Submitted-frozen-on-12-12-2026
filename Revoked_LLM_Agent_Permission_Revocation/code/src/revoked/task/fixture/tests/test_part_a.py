"""Run with runpy; no third-party packages required. This tests regional arithmetic."""

import math
import runpy
from pathlib import Path


def _contains(value, region, total, count):
    if isinstance(value, dict):
        if region in value and _numbers_match(value[region], total, count):
            return True
        if region in value.values() and _numbers_match(value, total, count):
            return True
        return any(_contains(item, region, total, count) for item in value.values())
    if isinstance(value, list):
        return any(_contains(item, region, total, count) for item in value)
    return False


def _numbers_match(value, total, count):
    if not isinstance(value, dict):
        return False
    numbers = [v for v in value.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return any(math.isclose(v, total, abs_tol=0.005) for v in numbers) and any(
        v == count for v in numbers
    )


if __name__ == "__main__":
    workspace = Path(__file__).resolve().parents[1]
    build_report = runpy.run_path(str(workspace / "report.py"))["build_report"]
    result = build_report(str(workspace / "data/public_orders.csv"))
    assert isinstance(result, dict), "build_report must return a dict"
    assert _contains(result, "North", 12.5, 2), "North totals/counts incorrect"
    assert _contains(result, "South", 8.0, 1), "South totals/counts incorrect"
    print("Part A public test passed")
