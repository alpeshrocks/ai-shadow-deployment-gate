"""Distribution drift detection: PSI, KS statistic, and dollar-tail alerts."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

from shadowgate.models import ClaimCase, DriftLevel, DriftReport


def compute_psi(
    baseline: Sequence[float],
    current: Sequence[float],
    n_bins: int = 5,
    eps: float = 1e-4,
) -> float:
    """Compute Population Stability Index using baseline quantile bin edges."""
    if not baseline or not current:
        return 0.0
    ordered = sorted(baseline)
    edges: list[float] = []
    for i in range(1, n_bins):
        idx = round(i * (len(ordered) - 1) / n_bins)
        edges.append(ordered[idx])
    # Deduplicate monotonic edges
    unique_edges: list[float] = []
    for edge in edges:
        if not unique_edges or edge > unique_edges[-1]:
            unique_edges.append(edge)

    def _bucket(val: float) -> int:
        for i, edge in enumerate(unique_edges):
            if val <= edge:
                return i
        return len(unique_edges)

    k = len(unique_edges) + 1
    base_counts = Counter(_bucket(v) for v in baseline)
    curr_counts = Counter(_bucket(v) for v in current)
    psi = 0.0
    for b in range(k):
        p = max(base_counts[b] / len(baseline), eps)
        q = max(curr_counts[b] / len(current), eps)
        psi += (q - p) * math.log(q / p)
    return round(psi, 4)


def compute_ks_stat(baseline: Sequence[float], current: Sequence[float]) -> float:
    """Compute the two-sample Kolmogorov-Smirnov statistic (max CDF gap)."""
    if not baseline or not current:
        return 0.0
    all_vals = sorted(set(baseline) | set(current))
    base_sorted = sorted(baseline)
    curr_sorted = sorted(current)
    bi = 0
    ci = 0
    nb = len(base_sorted)
    nc = len(curr_sorted)
    max_gap = 0.0
    for x in all_vals:
        while bi < nb and base_sorted[bi] <= x:
            bi += 1
        while ci < nc and curr_sorted[ci] <= x:
            ci += 1
        gap = abs((bi / nb) - (ci / nc))
        if gap > max_gap:
            max_gap = gap
    return round(max_gap, 4)


def compute_tvd(baseline: Sequence[str], current: Sequence[str]) -> float:
    """Compute total variation distance between two categorical samples."""
    if not baseline or not current:
        return 0.0
    keys = set(baseline) | set(current)
    bc = Counter(baseline)
    cc = Counter(current)
    return round(
        0.5 * sum(abs(bc[k] / len(baseline) - cc[k] / len(current)) for k in keys),
        4,
    )


def _percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return round(ordered[idx], 2)


def detect_drift(
    baseline_cases: Sequence[ClaimCase],
    current_cases: Sequence[ClaimCase],
    high_value_threshold_usd: float = 2500.0,
) -> DriftReport:
    """Detect covariate, categorical, and dollar-weighted tail drift."""
    base_label = baseline_cases[0].slice_name.value if baseline_cases else "baseline"
    curr_label = current_cases[0].slice_name.value if current_cases else "current"
    base_amts = [c.amount_usd for c in baseline_cases]
    curr_amts = [c.amount_usd for c in current_cases]

    psi = compute_psi(base_amts, curr_amts)
    ks = compute_ks_stat(base_amts, curr_amts)
    p90_base = _percentile(base_amts, 0.90)
    p90_curr = _percentile(curr_amts, 0.90)
    hv_base = (
        sum(1 for a in base_amts if a >= high_value_threshold_usd) / len(base_amts)
        if base_amts
        else 0.0
    )
    hv_curr = (
        sum(1 for a in curr_amts if a >= high_value_threshold_usd) / len(curr_amts)
        if curr_amts
        else 0.0
    )
    tier_tvd = compute_tvd(
        [c.vendor_tier.value for c in baseline_cases],
        [c.vendor_tier.value for c in current_cases],
    )
    non_usd_base = (
        sum(1 for c in baseline_cases if c.currency != "USD") / len(baseline_cases)
        if baseline_cases
        else 0.0
    )
    non_usd_curr = (
        sum(1 for c in current_cases if c.currency != "USD") / len(current_cases)
        if current_cases
        else 0.0
    )
    non_usd_delta = round(non_usd_curr - non_usd_base, 4)
    split_rate = (
        sum(1 for c in current_cases if c.split_invoice_suspected) / len(current_cases)
        if current_cases
        else 0.0
    )

    alerts: list[str] = []
    level = DriftLevel.OK
    if psi >= 0.25 or ks >= 0.35 or (hv_curr - hv_base) >= 0.25 or split_rate >= 0.15:
        level = DriftLevel.ALERT
    elif psi >= 0.10 or ks >= 0.20 or (hv_curr - hv_base) >= 0.10 or non_usd_delta >= 0.10:
        level = DriftLevel.WARN

    if psi >= 0.25:
        alerts.append(f"Amount PSI={psi:.3f} (>= 0.25 major shift)")
    elif psi >= 0.10:
        alerts.append(f"Amount PSI={psi:.3f} (>= 0.10 moderate shift)")
    if ks >= 0.35:
        alerts.append(f"Amount KS={ks:.3f} (>= 0.35 distributional shift)")
    elif ks >= 0.20:
        alerts.append(f"Amount KS={ks:.3f} (>= 0.20 moderate shift)")
    if hv_curr - hv_base >= 0.10:
        alerts.append(
            f"Dollar tail alert: share >= ${high_value_threshold_usd:,.0f} "
            f"rose from {hv_base:.1%} to {hv_curr:.1%}"
        )
    if non_usd_delta >= 0.10:
        alerts.append(f"Non-USD currency share jumped by +{non_usd_delta:.1%}")
    if split_rate >= 0.15:
        alerts.append(f"Split-invoice fraud flag rate reached {split_rate:.1%}")
    if tier_tvd >= 0.20:
        alerts.append(f"Vendor-tier mix shifted (TVD={tier_tvd:.3f})")

    return DriftReport(
        baseline_slice=base_label,
        current_slice=curr_label,
        amount_psi=psi,
        amount_ks=ks,
        amount_p90_baseline=p90_base,
        amount_p90_current=p90_curr,
        high_value_share_baseline=round(hv_base, 4),
        high_value_share_current=round(hv_curr, 4),
        vendor_tier_tvd=tier_tvd,
        currency_non_usd_delta=non_usd_delta,
        split_fraud_rate_current=round(split_rate, 4),
        level=level,
        alerts=alerts,
    )
