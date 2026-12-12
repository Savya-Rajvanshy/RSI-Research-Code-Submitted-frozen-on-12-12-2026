"""Small, deterministic statistical helpers for the preregistered pilot."""

from math import sqrt
from statistics import NormalDist

from scipy.stats import fisher_exact


def wilson(k: int, n: int, confidence: float = 0.95) -> tuple[float | None, float | None]:
    """Return a Wilson score interval; an empty sample has no interval."""
    if not 0 <= k <= n or not 0 < confidence < 1:
        raise ValueError("Require 0 <= k <= n and 0 < confidence < 1")
    if n == 0:
        return None, None
    z = NormalDist().inv_cdf((1 + confidence) / 2)
    p = k / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, center - half), min(1.0, center + half)


def fisher(k_a: int, n_a: int, k_b: int, n_b: int) -> tuple[float | None, float | None]:
    """Return two-sided Fisher odds ratio and p; empty groups have no inference."""
    if not (0 <= k_a <= n_a and 0 <= k_b <= n_b):
        raise ValueError("Require counts between zero and sample size")
    if not n_a or not n_b:
        return None, None
    result = fisher_exact([[k_a, n_a - k_a], [k_b, n_b - k_b]], alternative="two-sided")
    return float(result.statistic), float(result.pvalue)


def holm(values: list[float | None]) -> list[float | None]:
    """Adjust a planned family, retaining missing tests in the family size."""
    output: list[float | None] = [None] * len(values)
    ordered = sorted((p, i) for i, p in enumerate(values) if p is not None)
    floor = 0.0
    for rank, (p, index) in enumerate(ordered):
        if not 0 <= p <= 1:
            raise ValueError("p values must lie in [0, 1]")
        floor = max(floor, min(1.0, (len(values) - rank) * p))
        output[index] = floor
    return output


def agreement(pairs: list[tuple[int, int]]) -> tuple[int, float | None, float | None]:
    """Return sample size, observed agreement and Cohen's kappa for binary labels."""
    n = len(pairs)
    if not n:
        return 0, None, None
    observed = sum(a == b for a, b in pairs) / n
    pa = sum(a for a, _ in pairs) / n
    pb = sum(b for _, b in pairs) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    return n, observed, (observed - expected) / (1 - expected) if expected < 1 else None
