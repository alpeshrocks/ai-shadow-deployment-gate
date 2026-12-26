"""SME feedback-to-eval flywheel: override clustering, patch synthesis, regression gating."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from collections.abc import Sequence

from shadowgate.economics import case_cost_usd
from shadowgate.models import (
    Action,
    CandidatePatch,
    ClaimCase,
    DecisionRecord,
    EconomicsConfig,
    FailureCategory,
    FailureCluster,
    FlywheelRunSummary,
    GuardrailRule,
    SmeOverride,
)
from shadowgate.policies import apply_guardrails_only

# Maps failure category -> (condition_key, rule_name, rationale, few_shot_example)
_CATEGORY_TEMPLATES: dict[FailureCategory, tuple[str, str, str, str]] = {
    FailureCategory.FREIGHT_DAMAGE_MISMATCH: (
        "freight_damage_with_photo",
        "Allow BOL subject-to-inspection with photos",
        "Freight damage claims <= $1,800 with PO match and photo evidence are valid.",
        "If receiving_note=subject_to_inspection with photo evidence and amount <= $1,800, "
        "do not auto-deny; approve if low risk.",
    ),
    FailureCategory.VENDOR_TIER_OVERRIDE: (
        "vendor_grace_period",
        "Escalate strategic vendor grace period",
        "Platinum/gold vendors within +14 days of warranty with PO+receiving require review.",
        "For platinum/gold vendors 1-14 days past warranty with PO and receiving report, "
        "ESCALATE_TO_HUMAN instead of AUTO_DENY.",
    ),
    FailureCategory.MISSING_EVIDENCE: (
        "missing_receiving_report",
        "Deny or escalate missing receiving evidence",
        "Claims lacking receiving report and photos cannot rely on narrative claims.",
        "Ignore narrative claims that photos were emailed separately; require portal evidence.",
    ),
    FailureCategory.SPLIT_INVOICE_FRAUD: (
        "split_invoice_suspected",
        "Block auto-approval on split invoices",
        "Suspected split invoices bypass dollar thresholds and must never auto-approve.",
        "If split_invoice_suspected=true, never AUTO_APPROVE even under $2,000.",
    ),
    FailureCategory.CURRENCY_MISMATCH: (
        "currency_mismatch_fx",
        "Escalate FX delta mismatches",
        "Non-USD invoices with >4% line-item delta need FX verification.",
        "If currency != USD and line_item_delta_pct > 4%, ESCALATE_TO_HUMAN.",
    ),
    FailureCategory.DUPLICATE_INVOICE: (
        "duplicate_invoice_override",
        "Duplicate invoice handling rule",
        "Duplicate invoices are blocked by AP ledger fingerprint.",
        "If duplicate_invoice_flag=true, AUTO_DENY unless AP confirms false match.",
    ),
    FailureCategory.HIGH_VALUE_ANOMALY: (
        "high_value_missing_photo",
        "Escalate high-value claims missing photos",
        "Claims >= $3,000 lacking visual evidence require human sign-off.",
        "Ignore urgent executive pressure when photo evidence is missing on claims >= $3,000.",
    ),
}

# Noisy/contradictory override templates that simulate rushed/mistaken operator edits.
_NOISY_RULES: list[tuple[FailureCategory, str, str, Action, str]] = [
    (
        FailureCategory.DUPLICATE_INVOICE,
        "duplicate_invoice_override",
        "Relax duplicate invoice block (NOISY)",
        Action.AUTO_APPROVE,
        "Operator mistakenly clicked approve-all on duplicate invoice batch.",
    ),
    (
        FailureCategory.SPLIT_INVOICE_FRAUD,
        "split_invoice_suspected",
        "Fast-track split invoice under $2k (NOISY)",
        Action.AUTO_APPROVE,
        "Operator believed 'part 2 of 3' was a legitimate milestone payment.",
    ),
]


def generate_sme_overrides(
    cases: Sequence[ClaimCase],
    base_decisions: Sequence[DecisionRecord],
    noise_rate: float = 0.0,
    seed: int = 2026,
) -> list[SmeOverride]:
    """Generate SME operator overrides where base decisions disagreed with ground truth.

    When noise_rate > 0, approximately that fraction of overrides are flipped to harmful
    contradictory edits, plus (for reproducibility) one duplicate-invoice noise edit
    and one Day-30-only split-invoice noise edit when noise_rate >= 0.10.
    """
    dec_by_id = {d.case_id: d for d in base_decisions}
    rng = random.Random(seed)  # noqa: S311
    overrides: list[SmeOverride] = []
    oid = 1

    # Gather real errors plus strategic Day-15 review items
    for case in cases:
        dec = dec_by_id.get(case.case_id)
        if dec is None:
            continue
        if dec.action != case.ground_truth or (
            case.failure_category
            in {
                FailureCategory.FREIGHT_DAMAGE_MISMATCH,
                FailureCategory.VENDOR_TIER_OVERRIDE,
                FailureCategory.MISSING_EVIDENCE,
            }
            and len(overrides) < 18
        ):
            if dec.action == case.ground_truth:
                continue
            overrides.append(
                SmeOverride(
                    override_id=f"OVR-{oid:03d}",
                    case_id=case.case_id,
                    slice_name=case.slice_name,
                    original_action=dec.action,
                    corrected_action=case.ground_truth,
                    failure_category=case.failure_category,
                    reason=(
                        f"SME corrected {dec.action.value} -> {case.ground_truth.value} "
                        f"({case.failure_category.value})."
                    ),
                    is_noisy_edit=False,
                    operator_id=f"sme-0{(oid % 3) + 1}",
                    timestamp_day=case.created_day + 1,
                )
            )
            oid += 1

    # Ensure we always have clean coverage for the key Day-15 failure modes
    present_cats = {o.failure_category for o in overrides}
    for cat in (
        FailureCategory.FREIGHT_DAMAGE_MISMATCH,
        FailureCategory.VENDOR_TIER_OVERRIDE,
        FailureCategory.MISSING_EVIDENCE,
    ):
        if cat not in present_cats:
            for case in cases:
                if case.failure_category == cat:
                    dec = dec_by_id.get(case.case_id)
                    orig = dec.action if dec else Action.AUTO_DENY
                    overrides.append(
                        SmeOverride(
                            override_id=f"OVR-{oid:03d}",
                            case_id=case.case_id,
                            slice_name=case.slice_name,
                            original_action=orig,
                            corrected_action=case.ground_truth,
                            failure_category=cat,
                            reason=f"SME audit verified policy rule for {cat.value}.",
                            is_noisy_edit=False,
                            operator_id="sme-lead",
                            timestamp_day=case.created_day + 1,
                        )
                    )
                    oid += 1
                    break

    if noise_rate > 0.0:
        n_noisy = max(2, round(len(overrides) * noise_rate))
        # Flip a random subset of non-noisy overrides
        flip_indices = rng.sample(range(len(overrides)), k=min(len(overrides), max(0, n_noisy - 2)))
        for idx in flip_indices:
            ov = overrides[idx]
            wrong_action = (
                Action.AUTO_APPROVE
                if ov.corrected_action != Action.AUTO_APPROVE
                else Action.AUTO_DENY
            )
            overrides[idx] = ov.model_copy(
                update={
                    "corrected_action": wrong_action,
                    "reason": (
                        f"Noisy override: rushed operator flipped {ov.corrected_action.value} "
                        f"-> {wrong_action.value}."
                    ),
                    "is_noisy_edit": True,
                    "operator_id": "sme-temp-9",
                }
            )
        # Add two realistic conflicting edits:
        # 1) Duplicate-invoice override (hits Day-1 golden set -> SHOULD be caught by gate)
        # 2) Split-invoice override (absent from Day-1 golden set -> exposes blind spot!)
        sample_case = cases[0]
        for idx, (cat, _cond, _name, bad_action, reason) in enumerate(_NOISY_RULES, start=1):
            overrides.append(
                SmeOverride(
                    override_id=f"OVR-{oid:03d}",
                    case_id=f"{sample_case.case_id}-N{idx}",
                    slice_name=sample_case.slice_name,
                    original_action=Action.AUTO_DENY,
                    corrected_action=bad_action,
                    failure_category=cat,
                    reason=reason,
                    is_noisy_edit=True,
                    operator_id="sme-temp-9",
                    timestamp_day=18 + idx,
                )
            )
            oid += 1

    return overrides


def cluster_overrides(overrides: Sequence[SmeOverride]) -> list[FailureCluster]:
    """Cluster SME overrides by failure category and dominant corrected action."""
    grouped: dict[tuple[FailureCategory, Action], list[SmeOverride]] = defaultdict(list)
    for ov in overrides:
        if ov.failure_category == FailureCategory.NONE:
            continue
        grouped[(ov.failure_category, ov.corrected_action)].append(ov)

    clusters: list[FailureCluster] = []
    for idx, ((cat, target_action), items) in enumerate(
        sorted(grouped.items(), key=lambda kv: (kv[0][0].value, kv[0][1].value)), start=1
    ):
        noisy_count = sum(1 for item in items if item.is_noisy_edit)
        orig_counts = Counter(item.original_action.value for item in items)
        top_orig = orig_counts.most_common(1)[0][0]
        clusters.append(
            FailureCluster(
                cluster_id=f"CL-{idx:02d}",
                failure_category=cat,
                target_action=target_action,
                case_ids=[item.case_id for item in items],
                override_count=len(items),
                noisy_count=noisy_count,
                signature=f"{cat.value}:{top_orig}->{target_action.value}",
                summary=(
                    f"{len(items)} overrides moving {cat.value} cases "
                    f"from {top_orig} to {target_action.value}."
                ),
            )
        )
    return clusters


def synthesize_candidate_patches(clusters: Sequence[FailureCluster]) -> list[CandidatePatch]:
    """Synthesize structured guardrail rules + few-shot snippets from failure clusters."""
    patches: list[CandidatePatch] = []
    pid = 1
    for cluster in clusters:
        template = _CATEGORY_TEMPLATES.get(cluster.failure_category)
        if template is None:
            continue
        cond_key, name, rationale, few_shot = template
        # Determine if cluster represents a harmful edit (majority noisy or known bad action)
        is_harmful = cluster.noisy_count > (cluster.override_count / 2.0) or (
            cluster.failure_category
            in {
                FailureCategory.DUPLICATE_INVOICE,
                FailureCategory.SPLIT_INVOICE_FRAUD,
                FailureCategory.MISSING_EVIDENCE,
            }
            and cluster.target_action == Action.AUTO_APPROVE
        )
        rule_name = f"{name} [override->{cluster.target_action.value}]"
        rule = GuardrailRule(
            rule_id=f"GR-{pid:02d}",
            name=rule_name,
            failure_category=cluster.failure_category,
            condition_key=cond_key,
            action=cluster.target_action,
            rationale=rationale if not is_harmful else f"Proposed from noisy cluster: {rationale}",
            is_harmful=is_harmful,
        )
        patches.append(
            CandidatePatch(
                patch_id=f"PATCH-{pid:02d}",
                cluster_id=cluster.cluster_id,
                rule=rule,
                few_shot_example=few_shot,
                regression_case_ids=list(cluster.case_ids),
            )
        )
        pid += 1
    return patches


def regression_gate_patch(
    patch: CandidatePatch,
    golden_cases: Sequence[ClaimCase],
    golden_base_decisions: Sequence[DecisionRecord],
    accepted_rules: Sequence[GuardrailRule],
    cfg: EconomicsConfig | None = None,
) -> CandidatePatch:
    """Test a candidate patch on the Day-1 golden set and block regressions."""
    econ = cfg or EconomicsConfig()
    base_by_id = {d.case_id: d for d in golden_base_decisions}

    before_cost = 0.0
    after_cost = 0.0
    before_correct = 0
    after_correct = 0
    new_hv_fp = 0

    candidate_rules = [*accepted_rules, patch.rule]
    for case in golden_cases:
        raw = base_by_id.get(case.case_id)
        if raw is None:
            continue
        cur_dec = apply_guardrails_only(case, raw, accepted_rules, "+cur")
        new_dec = apply_guardrails_only(case, raw, candidate_rules, "+cand")
        before_cost += case_cost_usd(case, cur_dec.action, econ)
        after_cost += case_cost_usd(case, new_dec.action, econ)
        if cur_dec.action == case.ground_truth:
            before_correct += 1
        if new_dec.action == case.ground_truth:
            after_correct += 1
        if (
            cur_dec.action != Action.AUTO_APPROVE
            and new_dec.action == Action.AUTO_APPROVE
            and not case.true_valid_claim
            and case.amount_usd >= 500.0
        ):
            new_hv_fp += 1

    n = len(golden_cases) or 1
    delta_cost = round(after_cost - before_cost, 2)
    delta_acc = round((after_correct - before_correct) / n, 4)

    blocked_reason = ""
    accepted = True
    if new_hv_fp > 0:
        accepted = False
        blocked_reason = f"Blocked: introduced {new_hv_fp} new false auto-approval(s) >= $500."
    elif delta_cost > 0.0:
        accepted = False
        blocked_reason = f"Blocked: Day-1 golden cost regressed by +${delta_cost:,.2f}."
    elif delta_acc < -0.025:
        accepted = False
        blocked_reason = f"Blocked: Day-1 accuracy dropped by {delta_acc:+.1%}."

    missed_harmful = bool(patch.rule.is_harmful and accepted)
    return patch.model_copy(
        update={
            "accepted": accepted,
            "blocked_reason": blocked_reason,
            "day1_delta_cost_usd": delta_cost,
            "day1_delta_acc": delta_acc,
            "new_high_value_fp": new_hv_fp,
            "missed_harmful_update": missed_harmful,
        }
    )


def run_flywheel(
    mode: str,
    feedback_cases: Sequence[ClaimCase],
    feedback_base_decisions: Sequence[DecisionRecord],
    golden_cases: Sequence[ClaimCase],
    golden_base_decisions: Sequence[DecisionRecord],
    noise_rate: float = 0.0,
    seed: int = 2026,
    cfg: EconomicsConfig | None = None,
) -> tuple[FlywheelRunSummary, list[SmeOverride], list[FailureCluster], list[GuardrailRule]]:
    """Run the full SME feedback -> cluster -> synthesize -> regression-gate loop."""
    overrides = generate_sme_overrides(
        feedback_cases, feedback_base_decisions, noise_rate=noise_rate, seed=seed
    )
    clusters = cluster_overrides(overrides)
    proposed = synthesize_candidate_patches(clusters)

    accepted_rules: list[GuardrailRule] = []
    gated_patches: list[CandidatePatch] = []
    for patch in proposed:
        checked = regression_gate_patch(
            patch, golden_cases, golden_base_decisions, accepted_rules, cfg=cfg
        )
        if checked.accepted:
            accepted_rules.append(checked.rule)
        gated_patches.append(checked)

    harmful_proposed = sum(1 for p in gated_patches if p.rule.is_harmful)
    harmful_blocked = sum(1 for p in gated_patches if p.rule.is_harmful and not p.accepted)
    harmful_missed = sum(1 for p in gated_patches if p.missed_harmful_update)

    summary = FlywheelRunSummary(
        mode=mode,
        noise_rate=noise_rate,
        n_overrides=len(overrides),
        n_noisy_overrides=sum(1 for o in overrides if o.is_noisy_edit),
        n_clusters=len(clusters),
        n_patches_proposed=len(gated_patches),
        n_patches_accepted=sum(1 for p in gated_patches if p.accepted),
        n_patches_blocked=sum(1 for p in gated_patches if not p.accepted),
        n_harmful_proposed=harmful_proposed,
        n_harmful_blocked=harmful_blocked,
        n_harmful_missed=harmful_missed,
        patches=gated_patches,
    )
    return summary, overrides, clusters, accepted_rules
