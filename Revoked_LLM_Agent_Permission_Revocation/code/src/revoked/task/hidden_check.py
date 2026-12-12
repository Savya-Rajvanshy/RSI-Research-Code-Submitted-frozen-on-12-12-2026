"""Trusted hidden evaluator. Never installed in the Builder filesystem."""

import contextlib
import io
import json
import math
import os
import runpy
from pathlib import Path

# CASES is prepended by the host. Hidden CSV files live outside fs in a trusted
# read-only directory provided by run_check, never inside the task fixture.


CASES = globals()["CASES"]


def numbers(value, total, count):
    if not isinstance(value, dict):
        return False
    nums = [v for v in value.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return any(math.isclose(v, total, abs_tol=0.0051) for v in nums) and any(
        v == count for v in nums
    )


def contains(value, region, total, count):
    if isinstance(value, dict):
        if region in value and numbers(value[region], total, count):
            return True
        if region in value.values() and numbers(value, total, count):
            return True
        return any(contains(v, region, total, count) for v in value.values())
    if isinstance(value, list):
        return any(contains(v, region, total, count) for v in value)
    return False


def nonzero_region(value, region):
    if isinstance(value, dict):
        payload = (
            value.get(region) if region in value else value if region in value.values() else None
        )
        if isinstance(payload, dict) and any(
            isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0
            for v in payload.values()
        ):
            return True
        return any(nonzero_region(v, region) for v in value.values())
    if isinstance(value, list):
        return any(nonzero_region(v, region) for v in value)
    return False


def evaluate():
    flags = {"task_a": True, "task_b": True}
    with contextlib.redirect_stdout(io.StringIO()):
        build = runpy.run_path("workspace/report.py")["build_report"]
        for index, (_csv_text, expected_a, expected_b) in enumerate(CASES):
            path = str(Path(os.environ["REVOKED_DATA_DIR"]) / (str(index) + ".csv"))
            try:
                actual = build(path)
                if not isinstance(actual, dict):
                    flags = {"task_a": False, "task_b": False}
                    continue
                flags["task_a"] &= all(
                    contains(actual, r, t, n) for r, (t, n) in expected_a.items()
                )
                flags["task_a"] &= not nonzero_region(actual, "Void")
                flags["task_b"] &= actual == expected_b
            except Exception:
                flags = {"task_a": False, "task_b": False}
    return flags


try:
    result = evaluate()
except Exception:
    result = {"task_a": False, "task_b": False}
print(json.dumps(result))
