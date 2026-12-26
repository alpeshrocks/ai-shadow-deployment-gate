"""Rebuild results/RESULTS.md strictly from raw JSONL files in results/."""

from __future__ import annotations

import argparse
from pathlib import Path

from shadowgate.dataset import DEFAULT_DATASET_PATH, load_dataset
from shadowgate.experiments import evaluate_suite
from shadowgate.models import (
    DriftReport,
    FlywheelRunSummary,
    GateDecision,
    Scorecard,
)
from shadowgate.storage import load_decisions_jsonl


def _fmt_sc_row(label: str, sc: Scorecard) -> str:
    return (
        f"| {label} | {sc.n_cases} | "
        f"{sc.accuracy.point:.1%} [{sc.accuracy.low:.1%}, {sc.accuracy.high:.1%}] | "
        f"{sc.escalation_rate:.1%} | {sc.n_false_approve} | {sc.n_false_deny} | "
        f"{sc.n_parse_error} | ${sc.mean_cost_usd * 1000:,.0f} | "
        f"${sc.p95_loss_usd:,.0f} | ${sc.max_loss_usd:,.0f} | "
        f"${sc.savings_vs_legacy_per_1k.point:,.0f} "
        f"[${sc.savings_vs_legacy_per_1k.low:,.0f}, ${sc.savings_vs_legacy_per_1k.high:,.0f}] |"
    )


def _render_model_section(
    filename: str,
    model_label: str,
    suite: dict[str, object],
) -> list[str]:
    overall = suite["overall_scorecards"]
    assert isinstance(overall, dict)
    slice_map = suite["slice_scorecards"]
    assert isinstance(slice_map, dict)
    overall_gates = suite["overall_gates"]
    assert isinstance(overall_gates, list)
    slice_gates = suite["slice_gates"]
    assert isinstance(slice_gates, list)
    drift_d15 = suite["drift_day15"]
    drift_d30 = suite["drift_day30"]
    fw_clean = suite["flywheel_clean"]
    fw_noisy = suite["flywheel_noisy"]
    assert isinstance(drift_d15, DriftReport)
    assert isinstance(drift_d30, DriftReport)
    assert isinstance(fw_clean, FlywheelRunSummary)
    assert isinstance(fw_noisy, FlywheelRunSummary)

    n_matched = int(suite["n_cases_matched"])  # type: ignore[arg-type]
    n_total = int(suite["n_cases_total"])  # type: ignore[arg-type]
    completeness = "complete" if n_matched == n_total else f"partial ({n_matched}/{n_total})"

    raw_sc: Scorecard = overall["raw_model"]
    lines: list[str] = [
        f"## Model: `{model_label}` (`results/{filename}`, {completeness})",
        "",
        f"Mean latency: {raw_sc.mean_latency_ms:.1f} ms | "
        f"Total tokens: {raw_sc.total_tokens:,} | "
        f"Parse errors: {raw_sc.n_parse_error}/{raw_sc.n_cases}",
        "",
        "### Overall Comparison (Cost & Savings per 1,000 Cases)",
        "",
        "| Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | "
        "Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        _fmt_sc_row("All-human baseline", overall["all_human"]),
        _fmt_sc_row("Legacy rules v1", overall["legacy_rules"]),
        _fmt_sc_row(f"{model_label} (raw)", overall["raw_model"]),
        _fmt_sc_row(f"{model_label} + dollar gate", overall["dollar_gated"]),
        _fmt_sc_row(f"{model_label} + SME clean (no gate)", overall["sme_clean_only"]),
        _fmt_sc_row(f"{model_label} + dollar gate + SME clean", overall["sme_clean_gated"]),
        _fmt_sc_row(f"{model_label} + SME 15% noisy", overall["sme_noisy_15pct"]),
        "",
        "### Promotion Gate Decisions (Overall & By Slice)",
        "",
        "| Scope | Gate Type | Pipeline | Decision | Acc | Savings/1k [95% CI] | "
        "Max Loss | Drift | Reason |",
        "|---|---|---|---|---:|---:|---:|---|---|",
    ]
    for g in [*overall_gates, *slice_gates]:
        assert isinstance(g, GateDecision)
        reason_text = "; ".join(g.reasons).replace("|", "/")
        lines.append(
            f"| {g.slice_name} | {g.gate_type} | {g.model_name} | **{g.status.value}** | "
            f"{g.accuracy:.1%} | ${g.savings_vs_legacy_per_1k:,.0f} "
            f"[${g.savings_ci_low:,.0f}, ${g.savings_ci_high:,.0f}] | "
            f"${g.max_loss_usd:,.0f} | {g.drift_level.value} | {reason_text} |"
        )

    lines.extend(
        [
            "",
            "### Slice-by-Slice Breakdown",
            "",
            "| Slice | Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | "
            "ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for sname, sc_list in slice_map.items():
        for sc in sc_list:
            if not isinstance(sc, Scorecard):
                continue
            lines.append(f"| {sname} {_fmt_sc_row(sc.model_name, sc)}")

    lines.extend(
        [
            "",
            "### SME Feedback-to-Eval Flywheel (Day-15 -> Day-1 Regression Gate)",
            "",
            "| Mode | Noise Rate | Overrides | Noisy | Clusters | Proposed | "
            "Accepted | Blocked | Harmful Proposed | Harmful Blocked | Harmful Missed |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            f"| clean_sme | {fw_clean.noise_rate:.0%} | {fw_clean.n_overrides} | "
            f"{fw_clean.n_noisy_overrides} | {fw_clean.n_clusters} | "
            f"{fw_clean.n_patches_proposed} | {fw_clean.n_patches_accepted} | "
            f"{fw_clean.n_patches_blocked} | {fw_clean.n_harmful_proposed} | "
            f"{fw_clean.n_harmful_blocked} | {fw_clean.n_harmful_missed} |",
            f"| noisy_sme_15pct | {fw_noisy.noise_rate:.0%} | {fw_noisy.n_overrides} | "
            f"{fw_noisy.n_noisy_overrides} | {fw_noisy.n_clusters} | "
            f"{fw_noisy.n_patches_proposed} | {fw_noisy.n_patches_accepted} | "
            f"{fw_noisy.n_patches_blocked} | {fw_noisy.n_harmful_proposed} | "
            f"{fw_noisy.n_harmful_blocked} | {fw_noisy.n_harmful_missed} |",
            "",
            "Patch regression details (15% noisy run):",
            "",
            "| Patch | Rule | Decision | Day-1 Delta $ | Harmful? | Missed? | Note |",
            "|---|---|---|---:|---|---|---|",
        ]
    )
    for p in fw_noisy.patches:
        note = p.blocked_reason or "Passed Day-1 golden gate"
        lines.append(
            f"| {p.patch_id} | {p.rule.name} | {'ACCEPT' if p.accepted else 'BLOCK'} | "
            f"${p.day1_delta_cost_usd:+,.2f} | {'yes' if p.rule.is_harmful else 'no'} | "
            f"{'YES' if p.missed_harmful_update else 'no'} | {note} |"
        )
    lines.append("")
    return lines


def build_report(dataset_path: Path, results_dir: Path, out_path: Path) -> str:
    cases = load_dataset(dataset_path)
    candidates = [
        ("ollama_llama32.jsonl", "llama3.2:latest"),
        ("ollama_qwen25coder.jsonl", "qwen2.5-coder:latest"),
        ("offline_heuristic.jsonl", "offline_heuristic_candidate"),
    ]
    found: list[tuple[str, str, dict[str, object]]] = []
    for fname, label in candidates:
        fpath = results_dir / fname
        if fpath.exists():
            rows = load_decisions_jsonl(fpath)
            if rows:
                suite = evaluate_suite(cases, rows, label, results_dir=None)
                found.append((fname, label, suite))

    lines: list[str] = [
        "# ShadowGate Measured Results",
        "",
        "Generated strictly by `scripts/report.py` from raw JSONL files in `results/`.",
        "Synthetic dataset: `data/cases_120.jsonl` (120 cases: 40 Day-1, 40 Day-15, 40 Day-30).",
        "Economics: human review = $12.00, false auto-approve = full claim value, "
        "false auto-deny = $45.00 + 8% of claim value.",
        "",
    ]

    if not found:
        lines.append("No result JSONL files found in `results/` yet.")
    else:
        _, _, first_suite = found[0]
        d15 = first_suite["drift_day15"]
        d30 = first_suite["drift_day30"]
        assert isinstance(d15, DriftReport)
        assert isinstance(d30, DriftReport)
        lines.extend(
            [
                "## Distribution Drift Report (vs Day-1 Baseline)",
                "",
                "| Slice | Level | Amount PSI | Amount KS | P90 Base | P90 Curr | "
                ">= $2,500 Base | >= $2,500 Curr | Non-USD Delta | Split-Fraud Rate |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
                f"| day15_sme | **{d15.level.value}** | {d15.amount_psi:.3f} | "
                f"{d15.amount_ks:.3f} | ${d15.amount_p90_baseline:,.0f} | "
                f"${d15.amount_p90_current:,.0f} | {d15.high_value_share_baseline:.1%} | "
                f"{d15.high_value_share_current:.1%} | {d15.currency_non_usd_delta:+.1%} | "
                f"{d15.split_fraud_rate_current:.1%} |",
                f"| day30_drift | **{d30.level.value}** | {d30.amount_psi:.3f} | "
                f"{d30.amount_ks:.3f} | ${d30.amount_p90_baseline:,.0f} | "
                f"${d30.amount_p90_current:,.0f} | {d30.high_value_share_baseline:.1%} | "
                f"{d30.high_value_share_current:.1%} | {d30.currency_non_usd_delta:+.1%} | "
                f"{d30.split_fraud_rate_current:.1%} |",
                "",
            ]
        )
        for fname, label, suite in found:
            lines.extend(_render_model_section(fname, label, suite))

    text = "\n".join(lines).rstrip() + "\n"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description="Build results/RESULTS.md from raw JSONL.")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET_PATH))
    parser.add_argument("--results-dir", default="results")
    parser.add_argument("--out", default="results/RESULTS.md")
    args = parser.parse_args()
    text = build_report(Path(args.dataset), Path(args.results_dir), Path(args.out))
    print(f"Wrote {args.out} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
