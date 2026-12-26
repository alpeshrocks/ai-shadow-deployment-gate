"""Asymmetric dollar-weighted expected-loss scoring and promotion gates."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

from shadowgate.models import (
    Action,
    ClaimCase,
    ConfidenceInterval,
    DecisionRecord,
    DriftLevel,
    DriftReport,
    EconomicsConfig,
    GateDecision,
    GateStatus,
    Scorecard,
)

ACTIONS: tuple[Action, ...] = (
    Action.AUTO_APPROVE,
    Action.AUTO_DENY,
    Action.ESCALATE_TO_HUMAN,
)


def case_cost_usd(
    case: ClaimCase,
    action: Action,
    cfg: EconomicsConfig | None = None,
) -> float:
    """Compute realized dollar cost of an action on a single claim case.

    Economics:
    - ESCALATE_TO_HUMAN: fixed human review fee ($12 default).
    - AUTO_APPROVE on valid claim: $0 (saves $12 vs all-human baseline).
    - AUTO_APPROVE on invalid claim: loses full claim value (multiplier * amount_usd).
    - AUTO_DENY on invalid claim: $0 (saves $12 vs all-human baseline).
    - AUTO_DENY on valid claim: fixed rework + vendor churn % of claim value.
    """
    econ = cfg or EconomicsConfig()
    if action == Action.ESCALATE_TO_HUMAN:
        return econ.human_review_cost_usd
    if action == Action.AUTO_APPROVE:
        if case.true_valid_claim:
            return 0.0
        return round(econ.false_approve_multiplier * case.amount_usd, 2)
    # Action.AUTO_DENY
    if not case.true_valid_claim:
        return 0.0
    return round(econ.false_deny_fixed_usd + econ.false_deny_churn_pct * case.amount_usd, 2)


def case_loss_type(case: ClaimCase, decision: DecisionRecord) -> str:
    """Classify the outcome of a decision for diagnostic tables."""
    if not decision.parse_ok:
        return "invalid_output"
    if decision.action == Action.ESCALATE_TO_HUMAN:
        return "escalated"
    if decision.action == Action.AUTO_APPROVE and not case.true_valid_claim:
        return "false_approve"
    if decision.action == Action.AUTO_DENY and case.true_valid_claim:
        return "false_deny"
    return "exact_auto"


def wilson_ci(successes: int, n: int, z: float = 1.96) -> ConfidenceInterval:
    """Compute Wilson 95% score confidence interval for a binomial proportion."""
    if n <= 0:
        return ConfidenceInterval(point=0.0, low=0.0, high=0.0)
    p = successes / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return ConfidenceInterval(
        point=round(p, 4),
        low=round(max(0.0, center - half), 4),
        high=round(min(1.0, center + half), 4),
    )


def paired_bootstrap_ci(
    deltas: Sequence[float],
    n_boot: int = 2000,
    seed: int = 2026,
    alpha: float = 0.05,
) -> ConfidenceInterval:
    """Compute paired bootstrap 95% CI for mean of per-case deltas."""
    n = len(deltas)
    if n == 0:
        return ConfidenceInterval(point=0.0, low=0.0, high=0.0)
    point = sum(deltas) / n
    if n == 1:
        val = round(point, 2)
        return ConfidenceInterval(point=val, low=val, high=val)
    rng = random.Random(seed)  # noqa: S311
    means: list[float] = []
    for _ in range(n_boot):
        sample_sum = 0.0
        for _ in range(n):
            sample_sum += deltas[rng.randrange(n)]
        means.append(sample_sum / n)
    means.sort()
    lo_idx = int((alpha / 2.0) * (n_boot - 1))
    hi_idx = int((1.0 - alpha / 2.0) * (n_boot - 1))
    return ConfidenceInterval(
        point=round(point, 2),
        low=round(means[lo_idx], 2),
        high=round(means[hi_idx], 2),
    )


def _empty_matrix() -> dict[str, dict[str, int]]:
    return {r.value: {c.value: 0 for c in ACTIONS} for r in ACTIONS}


def _percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return round(ordered[idx], 2)


def compute_scorecard(
    cases: Sequence[ClaimCase],
    decisions: Sequence[DecisionRecord],
    legacy_decisions: Sequence[DecisionRecord],
    cfg: EconomicsConfig | None = None,
    slice_label: str | None = None,
    seed: int = 2026,
) -> Scorecard:
    """Build a dollar-weighted scorecard comparing candidate decisions to legacy."""
    econ = cfg or EconomicsConfig()
    dec_by_id = {d.case_id: d for d in decisions}
    leg_by_id = {d.case_id: d for d in legacy_decisions}

    matched_cases = [c for c in cases if c.case_id in dec_by_id and c.case_id in leg_by_id]
    n = len(matched_cases)
    model_name = decisions[0].model_name if decisions else "unknown"
    label = slice_label or (matched_cases[0].slice_name.value if matched_cases else "all")

    confusion = _empty_matrix()
    agreement = _empty_matrix()
    costs: list[float] = []
    deltas_per_1k: list[float] = []
    n_correct = 0
    n_escalated = 0
    n_fa = 0
    n_fd = 0
    n_parse_err = 0
    latencies: list[float] = []
    total_tokens = 0

    for case in matched_cases:
        cand = dec_by_id[case.case_id]
        leg = leg_by_id[case.case_id]
        cand_cost = case_cost_usd(case, cand.action, econ)
        leg_cost = case_cost_usd(case, leg.action, econ)
        costs.append(cand_cost)
        deltas_per_1k.append((leg_cost - cand_cost) * 1000.0)
        confusion[case.ground_truth.value][cand.action.value] += 1
        agreement[leg.action.value][cand.action.value] += 1
        if cand.action == case.ground_truth:
            n_correct += 1
        if cand.action == Action.ESCALATE_TO_HUMAN:
            n_escalated += 1
        if not cand.parse_ok:
            n_parse_err += 1
        ltype = case_loss_type(case, cand)
        if ltype == "false_approve":
            n_fa += 1
        elif ltype == "false_deny":
            n_fd += 1
        latencies.append(cand.latency_ms)
        total_tokens += cand.prompt_tokens + cand.completion_tokens

    total_cost = round(sum(costs), 2)
    mean_cost = round(total_cost / n, 2) if n else 0.0
    savings_vs_human = round((econ.human_review_cost_usd - mean_cost) * 1000.0, 2) if n else 0.0
    savings_vs_legacy_ci = paired_bootstrap_ci(deltas_per_1k, seed=seed)

    return Scorecard(
        model_name=model_name,
        slice_name=label,
        n_cases=n,
        n_correct=n_correct,
        accuracy=wilson_ci(n_correct, n),
        n_escalated=n_escalated,
        escalation_rate=round(n_escalated / n, 4) if n else 0.0,
        n_false_approve=n_fa,
        n_false_deny=n_fd,
        n_parse_error=n_parse_err,
        total_cost_usd=total_cost,
        mean_cost_usd=mean_cost,
        p95_loss_usd=_percentile(costs, 0.95),
        max_loss_usd=round(max(costs), 2) if costs else 0.0,
        savings_vs_human_per_1k=savings_vs_human,
        savings_vs_legacy_per_1k=savings_vs_legacy_ci,
        mean_latency_ms=round(sum(latencies) / n, 1) if n else 0.0,
        total_tokens=total_tokens,
        confusion_matrix=confusion,
        agreement_with_legacy=agreement,
    )


def evaluate_accuracy_gate(
    scorecard: Scorecard,
    cfg: EconomicsConfig | None = None,
) -> GateDecision:
    """Naive promotion gate that checks only 3-way accuracy (ignores dollar risk)."""
    econ = cfg or EconomicsConfig()
    acc = scorecard.accuracy.point
    reasons: list[str] = []
    if acc >= econ.min_accuracy_gate:
        status = GateStatus.PROMOTE
        reasons.append(f"Accuracy {acc:.1%} meets threshold {econ.min_accuracy_gate:.0%}")
    else:
        status = GateStatus.HOLD
        reasons.append(f"Accuracy {acc:.1%} below threshold {econ.min_accuracy_gate:.0%}")
    return GateDecision(
        gate_type="accuracy_only",
        model_name=scorecard.model_name,
        slice_name=scorecard.slice_name,
        status=status,
        reasons=reasons,
        accuracy=acc,
        savings_vs_legacy_per_1k=scorecard.savings_vs_legacy_per_1k.point,
        savings_ci_low=scorecard.savings_vs_legacy_per_1k.low,
        savings_ci_high=scorecard.savings_vs_legacy_per_1k.high,
        max_loss_usd=scorecard.max_loss_usd,
        drift_level=DriftLevel.OK,
    )


def evaluate_dollar_gate(
    scorecard: Scorecard,
    drift_report: DriftReport | None = None,
    cfg: EconomicsConfig | None = None,
) -> GateDecision:
    """Dollar-weighted canary promotion gate emitting PROMOTE/CANARY/HOLD/ROLLBACK."""
    econ = cfg or EconomicsConfig()
    reasons: list[str] = []
    drift_level = drift_report.level if drift_report is not None else DriftLevel.OK
    sav = scorecard.savings_vs_legacy_per_1k
    parse_err_rate = scorecard.n_parse_error / scorecard.n_cases if scorecard.n_cases else 0.0

    # Hard rollback conditions
    if sav.high < 0.0:
        reasons.append(
            f"Negative net savings vs legacy: ${sav.point:,.0f}/1k "
            f"(95% CI [${sav.low:,.0f}, ${sav.high:,.0f}])"
        )
        return _gate("dollar_weighted", scorecard, GateStatus.ROLLBACK, reasons, drift_level)
    if parse_err_rate > econ.max_parse_error_rate:
        reasons.append(
            f"Parse error rate {parse_err_rate:.1%} exceeds {econ.max_parse_error_rate:.0%} cap"
        )
        return _gate("dollar_weighted", scorecard, GateStatus.ROLLBACK, reasons, drift_level)
    if scorecard.max_loss_usd > econ.max_single_loss_for_canary_usd and sav.point <= 0.0:
        reasons.append(
            f"Uncompensated tail loss ${scorecard.max_loss_usd:,.0f} "
            f"with non-positive savings ${sav.point:,.0f}/1k"
        )
        return _gate("dollar_weighted", scorecard, GateStatus.ROLLBACK, reasons, drift_level)

    # Hold conditions (expected savings negative/inconclusive or severe tail/drift)
    if sav.point < 0.0:
        reasons.append(
            f"Expected savings vs legacy negative: ${sav.point:,.0f}/1k "
            f"(95% CI [${sav.low:,.0f}, ${sav.high:,.0f}])"
        )
        return _gate("dollar_weighted", scorecard, GateStatus.HOLD, reasons, drift_level)
    if scorecard.max_loss_usd > econ.max_single_loss_for_canary_usd:
        reasons.append(
            f"Single-case tail loss ${scorecard.max_loss_usd:,.0f} exceeds "
            f"${econ.max_single_loss_for_canary_usd:,.0f} canary cap"
        )
        return _gate("dollar_weighted", scorecard, GateStatus.HOLD, reasons, drift_level)
    if drift_level == DriftLevel.ALERT and sav.low <= 0.0:
        reasons.append(
            "Distribution drift ALERT active while 95% savings CI crosses zero "
            f"([${sav.low:,.0f}, ${sav.high:,.0f}])"
        )
        return _gate("dollar_weighted", scorecard, GateStatus.HOLD, reasons, drift_level)

    # Promote vs Canary
    if (
        sav.low > 0.0
        and scorecard.max_loss_usd <= econ.max_single_loss_for_promote_usd
        and drift_level == DriftLevel.OK
    ):
        reasons.append(
            f"Savings CI strictly positive: ${sav.point:,.0f}/1k "
            f"(95% CI [${sav.low:,.0f}, ${sav.high:,.0f}])"
        )
        reasons.append(
            f"Max single-case loss ${scorecard.max_loss_usd:,.0f} <= "
            f"${econ.max_single_loss_for_promote_usd:,.0f}"
        )
        reasons.append("No active drift alerts")
        return _gate("dollar_weighted", scorecard, GateStatus.PROMOTE, reasons, drift_level)

    reasons.append(f"Positive point savings vs legacy: ${sav.point:,.0f}/1k")
    if sav.low <= 0.0:
        reasons.append(f"Savings 95% CI crosses zero ([${sav.low:,.0f}, ${sav.high:,.0f}])")
    if scorecard.max_loss_usd > econ.max_single_loss_for_promote_usd:
        reasons.append(
            f"Max single-case loss ${scorecard.max_loss_usd:,.0f} exceeds "
            f"${econ.max_single_loss_for_promote_usd:,.0f} full-promote cap"
        )
    if drift_level != DriftLevel.OK:
        reasons.append(f"Drift level is {drift_level.value}; restrict rollout to canary traffic")
    return _gate("dollar_weighted", scorecard, GateStatus.CANARY, reasons, drift_level)


def _gate(
    gate_type: str,
    scorecard: Scorecard,
    status: GateStatus,
    reasons: list[str],
    drift_level: DriftLevel,
) -> GateDecision:
    return GateDecision(
        gate_type=gate_type,
        model_name=scorecard.model_name,
        slice_name=scorecard.slice_name,
        status=status,
        reasons=reasons,
        accuracy=scorecard.accuracy.point,
        savings_vs_legacy_per_1k=scorecard.savings_vs_legacy_per_1k.point,
        savings_ci_low=scorecard.savings_vs_legacy_per_1k.low,
        savings_ci_high=scorecard.savings_vs_legacy_per_1k.high,
        max_loss_usd=scorecard.max_loss_usd,
        drift_level=drift_level,
    )
