"""Experiment orchestration for gate comparison and SME flywheel evaluations."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from shadowgate.dataset import filter_slice
from shadowgate.drift import detect_drift
from shadowgate.economics import (
    compute_scorecard,
    evaluate_accuracy_gate,
    evaluate_dollar_gate,
)
from shadowgate.flywheel import run_flywheel
from shadowgate.models import (
    ClaimCase,
    DecisionRecord,
    DriftReport,
    EconomicsConfig,
    FlywheelRunSummary,
    GateDecision,
    Scorecard,
    SliceName,
    SmeOverride,
)
from shadowgate.policies import (
    AllHumanBaselineDecisioner,
    LegacyRulesDecisioner,
    apply_dollar_gate_to_decision,
    apply_guardrails_only,
)
from shadowgate.storage import append_jsonl


def evaluate_suite(
    cases: Sequence[ClaimCase],
    raw_model_decisions: Sequence[DecisionRecord],
    model_label: str,
    cfg: EconomicsConfig | None = None,
    results_dir: Path | None = None,
) -> dict[str, object]:
    """Run all core comparisons from a frozen dataset and raw model JSONL decisions.

    Compares:
    - All-human baseline ($12/case)
    - Legacy deterministic rules v1
    - Raw candidate decisions (accuracy-only gate vs dollar-weighted gate)
    - Candidate + dollar-weighted selective escalation
    - SME flywheel patched (clean 0% noise vs 15% noisy/contradictory edits)
    """
    econ = cfg or EconomicsConfig()
    all_cases = list(cases)
    day1 = filter_slice(all_cases, SliceName.DAY1_BASELINE)
    day15 = filter_slice(all_cases, SliceName.DAY15_SME)
    day30 = filter_slice(all_cases, SliceName.DAY30_DRIFT)

    legacy_engine = LegacyRulesDecisioner()
    human_engine = AllHumanBaselineDecisioner()
    legacy_all = [legacy_engine.decide(c) for c in all_cases]
    human_all = [human_engine.decide(c) for c in all_cases]

    raw_by_id = {d.case_id: d for d in raw_model_decisions}
    matched_cases = [c for c in all_cases if c.case_id in raw_by_id]
    raw_matched = [raw_by_id[c.case_id] for c in matched_cases]

    # Dollar-gated selective escalation over raw model
    gated_matched = [
        apply_dollar_gate_to_decision(c, raw_by_id[c.case_id], cfg=econ) for c in matched_cases
    ]

    # SME Flywheel on Day-15 feedback slice, regression-gated on Day-1 golden set
    day1_raw = [raw_by_id[c.case_id] for c in day1 if c.case_id in raw_by_id]
    day15_raw = [raw_by_id[c.case_id] for c in day15 if c.case_id in raw_by_id]

    clean_summary, clean_overrides, clean_clusters, clean_rules = run_flywheel(
        mode="clean_sme",
        feedback_cases=[c for c in day15 if c.case_id in raw_by_id],
        feedback_base_decisions=day15_raw,
        golden_cases=[c for c in day1 if c.case_id in raw_by_id],
        golden_base_decisions=day1_raw,
        noise_rate=0.0,
        seed=2026,
        cfg=econ,
    )
    noisy_summary, noisy_overrides, noisy_clusters, noisy_rules = run_flywheel(
        mode="noisy_sme_15pct",
        feedback_cases=[c for c in day15 if c.case_id in raw_by_id],
        feedback_base_decisions=day15_raw,
        golden_cases=[c for c in day1 if c.case_id in raw_by_id],
        golden_base_decisions=day1_raw,
        noise_rate=0.15,
        seed=2026,
        cfg=econ,
    )

    clean_patched = [
        apply_dollar_gate_to_decision(
            c,
            raw_by_id[c.case_id],
            cfg=econ,
            guardrails=clean_rules,
            model_name_suffix="+dollar_gate+sme_clean",
        )
        for c in matched_cases
    ]
    clean_guardrails_only = [
        apply_guardrails_only(
            c,
            raw_by_id[c.case_id],
            guardrails=clean_rules,
            model_name_suffix="+sme_clean_only",
        )
        for c in matched_cases
    ]
    noisy_patched_only = [
        apply_guardrails_only(
            c,
            raw_by_id[c.case_id],
            guardrails=noisy_rules,
            model_name_suffix="+sme_noisy_15pct",
        )
        for c in matched_cases
    ]

    # Drift reports
    drift_day15 = detect_drift(day1, day15)
    drift_day30 = detect_drift(day1, day30)

    # Overall scorecards
    human_sc = compute_scorecard(matched_cases, human_all, legacy_all, econ, "all")
    legacy_sc = compute_scorecard(matched_cases, legacy_all, legacy_all, econ, "all")
    raw_sc = compute_scorecard(matched_cases, raw_matched, legacy_all, econ, "all")
    gated_sc = compute_scorecard(matched_cases, gated_matched, legacy_all, econ, "all")
    clean_only_sc = compute_scorecard(matched_cases, clean_guardrails_only, legacy_all, econ, "all")
    clean_sc = compute_scorecard(matched_cases, clean_patched, legacy_all, econ, "all")
    noisy_sc = compute_scorecard(matched_cases, noisy_patched_only, legacy_all, econ, "all")

    # Per-slice scorecards & gate decisions
    slice_scorecards: dict[str, list[Scorecard]] = {}
    gate_decisions: list[GateDecision] = []
    for sname, s_cases, drift in (
        ("day1_baseline", day1, None),
        ("day15_sme", day15, drift_day15),
        ("day30_drift", day30, drift_day30),
    ):
        s_matched = [c for c in s_cases if c.case_id in raw_by_id]
        if not s_matched:
            continue
        s_leg = [legacy_engine.decide(c) for c in s_matched]
        s_raw = [raw_by_id[c.case_id] for c in s_matched]
        s_gated = [
            apply_dollar_gate_to_decision(c, raw_by_id[c.case_id], cfg=econ) for c in s_matched
        ]
        s_clean = [
            apply_dollar_gate_to_decision(
                c,
                raw_by_id[c.case_id],
                cfg=econ,
                guardrails=clean_rules,
                model_name_suffix="+dollar_gate+sme_clean",
            )
            for c in s_matched
        ]
        s_noisy = [
            apply_guardrails_only(
                c,
                raw_by_id[c.case_id],
                guardrails=noisy_rules,
                model_name_suffix="+sme_noisy_15pct",
            )
            for c in s_matched
        ]
        sc_leg = compute_scorecard(s_matched, s_leg, s_leg, econ, sname)
        sc_raw = compute_scorecard(s_matched, s_raw, s_leg, econ, sname)
        sc_gat = compute_scorecard(s_matched, s_gated, s_leg, econ, sname)
        sc_cln = compute_scorecard(s_matched, s_clean, s_leg, econ, sname)
        sc_nsy = compute_scorecard(s_matched, s_noisy, s_leg, econ, sname)
        slice_scorecards[sname] = [sc_leg, sc_raw, sc_gat, sc_cln, sc_nsy]

        gate_decisions.append(evaluate_accuracy_gate(sc_raw, econ))
        gate_decisions.append(evaluate_dollar_gate(sc_raw, drift, econ))
        gate_decisions.append(evaluate_dollar_gate(sc_gat, drift, econ))
        gate_decisions.append(evaluate_dollar_gate(sc_cln, drift, econ))

    # Overall gate decisions
    overall_gates = [
        evaluate_accuracy_gate(raw_sc, econ),
        evaluate_dollar_gate(raw_sc, drift_day30, econ),
        evaluate_dollar_gate(gated_sc, drift_day30, econ),
        evaluate_dollar_gate(clean_sc, drift_day30, econ),
    ]

    if results_dir is not None:
        gate_path = results_dir / "gate_comparison.jsonl"
        fly_path = results_dir / "flywheel_comparison.jsonl"
        if gate_path.exists():
            gate_path.unlink()
        if fly_path.exists():
            fly_path.unlink()
        for g in [*overall_gates, *gate_decisions]:
            append_jsonl(gate_path, {"label": model_label, **g.model_dump(mode="json")})
        for fw in (clean_summary, noisy_summary):
            append_jsonl(fly_path, {"label": model_label, **fw.model_dump(mode="json")})

    return {
        "model_label": model_label,
        "n_cases_matched": len(matched_cases),
        "n_cases_total": len(all_cases),
        "overall_scorecards": {
            "all_human": human_sc,
            "legacy_rules": legacy_sc,
            "raw_model": raw_sc,
            "dollar_gated": gated_sc,
            "sme_clean_only": clean_only_sc,
            "sme_clean_gated": clean_sc,
            "sme_noisy_15pct": noisy_sc,
        },
        "slice_scorecards": slice_scorecards,
        "overall_gates": overall_gates,
        "slice_gates": gate_decisions,
        "drift_day15": drift_day15,
        "drift_day30": drift_day30,
        "flywheel_clean": clean_summary,
        "flywheel_noisy": noisy_summary,
        "overrides_clean": clean_overrides,
        "overrides_noisy": noisy_overrides,
        "clusters_clean": clean_clusters,
        "clusters_noisy": noisy_clusters,
    }


def extract_drift_reports(suite: dict[str, object]) -> tuple[DriftReport, DriftReport]:
    d15 = suite["drift_day15"]
    d30 = suite["drift_day30"]
    assert isinstance(d15, DriftReport)
    assert isinstance(d30, DriftReport)
    return d15, d30


def extract_flywheel_summaries(
    suite: dict[str, object],
) -> tuple[FlywheelRunSummary, FlywheelRunSummary]:
    fc = suite["flywheel_clean"]
    fn = suite["flywheel_noisy"]
    assert isinstance(fc, FlywheelRunSummary)
    assert isinstance(fn, FlywheelRunSummary)
    return fc, fn


def extract_overrides(suite: dict[str, object]) -> list[SmeOverride]:
    ovr = suite["overrides_noisy"]
    assert isinstance(ovr, list)
    return [o for o in ovr if isinstance(o, SmeOverride)]
