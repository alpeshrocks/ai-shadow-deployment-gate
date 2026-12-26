"""Tests for SME override clustering, patch synthesis, and regression gating."""

from __future__ import annotations

from shadowgate.dataset import filter_slice, generate_dataset
from shadowgate.flywheel import run_flywheel
from shadowgate.models import SliceName
from shadowgate.policies import HeuristicCandidateDecisioner, LegacyRulesDecisioner


def test_flywheel_clean_vs_noisy_exposes_golden_set_blind_spot() -> None:
    cases = generate_dataset()
    day1 = filter_slice(cases, SliceName.DAY1_BASELINE)
    day15 = filter_slice(cases, SliceName.DAY15_SME)

    leg = LegacyRulesDecisioner()
    d1_dec = [leg.decide(c) for c in day1]
    d15_dec = [leg.decide(c) for c in day15]

    clean_sum, clean_ov, clean_cl, clean_rules = run_flywheel(
        mode="clean",
        feedback_cases=day15,
        feedback_base_decisions=d15_dec,
        golden_cases=day1,
        golden_base_decisions=d1_dec,
        noise_rate=0.0,
    )
    assert clean_sum.n_noisy_overrides == 0
    assert clean_sum.n_harmful_missed == 0
    assert len(clean_ov) >= 3
    assert len(clean_cl) >= 2
    assert len(clean_rules) >= 1

    noisy_sum, _, _, _ = run_flywheel(
        mode="noisy",
        feedback_cases=day15,
        feedback_base_decisions=d15_dec,
        golden_cases=day1,
        golden_base_decisions=d1_dec,
        noise_rate=0.15,
    )
    assert noisy_sum.n_noisy_overrides > 0
    assert noisy_sum.n_harmful_proposed >= 2
    # Duplicate-invoice noisy edit hits Day-1 -> BLOCKED
    assert noisy_sum.n_harmful_blocked >= 1
    # Split-invoice noisy edit is absent from Day-1 -> MISSED (honest blind spot)
    assert noisy_sum.n_harmful_missed >= 1


def test_flywheel_works_on_heuristic_candidate() -> None:
    cases = generate_dataset()
    day1 = filter_slice(cases, SliceName.DAY1_BASELINE)
    day15 = filter_slice(cases, SliceName.DAY15_SME)
    cand = HeuristicCandidateDecisioner()
    summary, _, _, _ = run_flywheel(
        mode="clean",
        feedback_cases=day15,
        feedback_base_decisions=[cand.decide(c) for c in day15],
        golden_cases=day1,
        golden_base_decisions=[cand.decide(c) for c in day1],
        noise_rate=0.0,
    )
    assert summary.n_patches_proposed >= 1
