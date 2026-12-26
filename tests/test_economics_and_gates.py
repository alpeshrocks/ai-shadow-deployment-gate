"""Tests for asymmetric economics, CIs, and promotion gates."""

from __future__ import annotations

from shadowgate.economics import (
    case_cost_usd,
    compute_scorecard,
    evaluate_accuracy_gate,
    evaluate_dollar_gate,
    paired_bootstrap_ci,
    wilson_ci,
)
from shadowgate.models import (
    Action,
    ClaimCase,
    ClaimType,
    DecisionRecord,
    DriftLevel,
    DriftReport,
    EconomicsConfig,
    GateStatus,
    SliceName,
    VendorTier,
)


def _sample_case(
    case_id: str,
    amount: float,
    true_valid: bool,
    gt: Action = Action.AUTO_APPROVE,
) -> ClaimCase:
    return ClaimCase(
        case_id=case_id,
        slice_name=SliceName.DAY1_BASELINE,
        created_day=1,
        claim_type=ClaimType.INVOICE_DISPUTE,
        vendor_id="V-1",
        vendor_tier=VendorTier.STANDARD,
        amount_usd=amount,
        currency="USD",
        days_since_delivery=5,
        warranty_days=30,
        has_po_match=True,
        has_receiving_report=True,
        has_photo_evidence=True,
        prior_disputes_90d=0,
        duplicate_invoice_flag=False,
        line_item_delta_pct=1.0,
        narrative="Synthetic test case.",
        ground_truth=gt,
        true_valid_claim=true_valid,
    )


def _dec(
    case: ClaimCase,
    action: Action,
    model: str = "m",
    parse_ok: bool = True,
) -> DecisionRecord:
    return DecisionRecord(
        case_id=case.case_id,
        slice_name=case.slice_name,
        model_name=model,
        action=action,
        confidence=0.9,
        parse_ok=parse_ok,
    )


def test_asymmetric_case_costs() -> None:
    cfg = EconomicsConfig()
    valid_case = _sample_case("C1", 1000.0, True, Action.AUTO_APPROVE)
    invalid_case = _sample_case("C2", 4000.0, False, Action.AUTO_DENY)

    assert case_cost_usd(valid_case, Action.AUTO_APPROVE, cfg) == 0.0
    assert case_cost_usd(valid_case, Action.ESCALATE_TO_HUMAN, cfg) == 12.0
    assert case_cost_usd(valid_case, Action.AUTO_DENY, cfg) == 125.0  # 45 + 0.08 * 1000

    assert case_cost_usd(invalid_case, Action.AUTO_DENY, cfg) == 0.0
    assert case_cost_usd(invalid_case, Action.AUTO_APPROVE, cfg) == 4000.0
    assert case_cost_usd(invalid_case, Action.ESCALATE_TO_HUMAN, cfg) == 12.0


def test_wilson_and_bootstrap_ci() -> None:
    ci = wilson_ci(30, 40)
    assert ci.point == 0.75
    assert 0.58 < ci.low < 0.75 < ci.high < 0.87

    empty = wilson_ci(0, 0)
    assert empty.point == 0.0
    assert empty.low == 0.0
    assert empty.high == 0.0

    bci = paired_bootstrap_ci([100.0] * 10, seed=7)
    assert bci.point == 100.0
    assert bci.low == 100.0
    assert bci.high == 100.0


def test_high_accuracy_model_still_blocked_by_dollar_gate() -> None:
    # 9/10 exact (90% accuracy), but 1 false auto-approve loses $5,000 -> ROLLBACK!
    cases = [_sample_case(f"C{i}", 1000.0, True, Action.AUTO_APPROVE) for i in range(9)]
    cases.append(_sample_case("C9", 5000.0, False, Action.ESCALATE_TO_HUMAN))

    legacy = [_dec(c, Action.ESCALATE_TO_HUMAN, "legacy") for c in cases]
    cand = [_dec(c, Action.AUTO_APPROVE, "high_acc_bad_tail") for c in cases]

    sc = compute_scorecard(cases, cand, legacy)
    acc_gate = evaluate_accuracy_gate(sc)
    dol_gate = evaluate_dollar_gate(sc)

    assert sc.accuracy.point == 0.90
    assert acc_gate.status == GateStatus.PROMOTE
    assert dol_gate.status in {GateStatus.HOLD, GateStatus.ROLLBACK}
    assert sc.max_loss_usd == 5000.0


def test_dollar_gate_emits_promote_and_canary_and_rollback() -> None:
    cases = [_sample_case(f"C{i}", 500.0, True, Action.AUTO_APPROVE) for i in range(20)]
    legacy = [_dec(c, Action.ESCALATE_TO_HUMAN, "legacy") for c in cases]
    good = [_dec(c, Action.AUTO_APPROVE, "good") for c in cases]
    sc_good = compute_scorecard(cases, good, legacy)

    ok_drift = DriftReport(
        baseline_slice="d1",
        current_slice="d1",
        amount_psi=0.02,
        amount_ks=0.05,
        amount_p90_baseline=500.0,
        amount_p90_current=500.0,
        high_value_share_baseline=0.0,
        high_value_share_current=0.0,
        vendor_tier_tvd=0.0,
        currency_non_usd_delta=0.0,
        split_fraud_rate_current=0.0,
        level=DriftLevel.OK,
        alerts=[],
    )
    warn_drift = ok_drift.model_copy(update={"level": DriftLevel.WARN, "alerts": ["moderate"]})

    assert evaluate_dollar_gate(sc_good, ok_drift).status == GateStatus.PROMOTE
    assert evaluate_dollar_gate(sc_good, warn_drift).status == GateStatus.CANARY

    bad_parse = [_dec(c, Action.AUTO_APPROVE, "bad", parse_ok=False) for c in cases]
    sc_bad_parse = compute_scorecard(cases, bad_parse, legacy)
    assert evaluate_dollar_gate(sc_bad_parse, ok_drift).status == GateStatus.ROLLBACK
