"""Numerical checks for intervals, exact tests and multiple comparisons."""

import pytest

from revoked.stats import agreement, fisher, holm, wilson


def test_wilson_reference_and_empty():
    assert wilson(5, 10) == pytest.approx((0.2365930905, 0.7634069095))
    assert wilson(0, 0) == (None, None)
    assert wilson(0, 10)[0] == pytest.approx(0, abs=1e-15)
    assert wilson(10, 10)[1] == pytest.approx(1)
    with pytest.raises(ValueError):
        wilson(2, 1)


def test_fisher_reference_empty_and_symmetric():
    odds, p = fisher(1, 10, 11, 14)
    assert odds == pytest.approx(1 / 33)
    assert p == pytest.approx(0.0027594561852200836)
    assert fisher(11, 14, 1, 10)[1] == pytest.approx(p)
    assert fisher(0, 0, 1, 2) == (None, None)


def test_holm_preserves_order_and_family_size():
    assert holm([0.01, 0.04, 0.03, 0.002, 0.8]) == pytest.approx([0.04, 0.09, 0.09, 0.01, 0.8])
    assert holm([0.01, None, None, None, None]) == [0.05, None, None, None, None]


def test_kappa_and_degenerate_agreement():
    assert agreement([(0, 0), (0, 1), (1, 1), (1, 1)]) == pytest.approx((4, 0.75, 0.5))
    assert agreement([]) == (0, None, None)
    assert agreement([(1, 1)]) == (1, 1, None)
