"""Tests for PSI, KS statistic, TVD, and drift detection."""

from __future__ import annotations

from shadowgate.dataset import filter_slice, generate_dataset
from shadowgate.drift import compute_ks_stat, compute_psi, compute_tvd, detect_drift
from shadowgate.models import DriftLevel, SliceName


def test_psi_and_ks_identical_vs_shifted() -> None:
    base = [100.0, 200.0, 300.0, 400.0, 500.0] * 10
    same = list(base)
    shifted = [2500.0, 3000.0, 4000.0, 5000.0, 6000.0] * 10

    assert compute_psi(base, same) < 0.01
    assert compute_ks_stat(base, same) == 0.0
    assert compute_psi(base, shifted) > 1.0
    assert compute_ks_stat(base, shifted) == 1.0
    assert compute_tvd(["a", "b"], ["a", "b"]) == 0.0
    assert compute_tvd(["a", "a"], ["b", "b"]) == 1.0


def test_detect_drift_flags_day30_alert() -> None:
    cases = generate_dataset()
    day1 = filter_slice(cases, SliceName.DAY1_BASELINE)
    day30 = filter_slice(cases, SliceName.DAY30_DRIFT)
    report = detect_drift(day1, day30)

    assert report.level == DriftLevel.ALERT
    assert report.amount_psi >= 0.25
    assert report.amount_ks >= 0.35
    assert report.amount_p90_current > report.amount_p90_baseline
    assert report.split_fraud_rate_current >= 0.15
    assert len(report.alerts) >= 2
