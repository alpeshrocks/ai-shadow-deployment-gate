"""CLI entrypoint for shadowgate."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from shadowgate.dataset import (
    DEFAULT_DATASET_PATH,
    generate_dataset,
    load_dataset,
    save_dataset,
)
from shadowgate.experiments import evaluate_suite
from shadowgate.models import DecisionRecord, DriftReport, FlywheelRunSummary, GateDecision
from shadowgate.policies import HeuristicCandidateDecisioner, OllamaDecisioner
from shadowgate.report_html import write_scorecard_html
from shadowgate.server import create_app
from shadowgate.shadow_runner import run_shadow_replay
from shadowgate.storage import ShadowStore, load_decisions_jsonl


def _print_suite_summary(suite: dict[str, object]) -> None:
    overall = suite["overall_scorecards"]
    assert isinstance(overall, dict)
    gates = suite["overall_gates"]
    assert isinstance(gates, list)
    drift_d15 = suite["drift_day15"]
    drift_d30 = suite["drift_day30"]
    fw_clean = suite["flywheel_clean"]
    fw_noisy = suite["flywheel_noisy"]
    assert isinstance(drift_d15, DriftReport)
    assert isinstance(drift_d30, DriftReport)
    assert isinstance(fw_clean, FlywheelRunSummary)
    assert isinstance(fw_noisy, FlywheelRunSummary)

    print(f"ShadowGate Summary | model={suite['model_label']}")
    print(f"Dataset coverage   | {suite['n_cases_matched']}/{suite['n_cases_total']} cases")
    print("-" * 74)
    print(
        f"{'Pipeline':<30} {'Acc':>7} {'Esc%':>7} {'Cost/1k':>10} {'MaxLoss':>9} {'SavVsLeg':>10}"
    )
    print("-" * 74)
    for key in (
        "all_human",
        "legacy_rules",
        "raw_model",
        "dollar_gated",
        "sme_clean_gated",
        "sme_noisy_15pct",
    ):
        sc = overall[key]
        print(
            f"{key:<30} "
            f"{sc.accuracy.point:>6.1%} "
            f"{sc.escalation_rate:>6.1%} "
            f"${sc.mean_cost_usd * 1000:>9,.0f} "
            f"${sc.max_loss_usd:>8,.0f} "
            f"${sc.savings_vs_legacy_per_1k.point:>9,.0f}"
        )
    print("-" * 74)
    print("Promotion Gates:")
    for g in gates:
        assert isinstance(g, GateDecision)
        print(f"  - [{g.gate_type:<15}] {g.model_name:<38} -> {g.status.value}")
    print(
        f"Drift Day-15       | level={drift_d15.level.value} "
        f"PSI={drift_d15.amount_psi:.3f} KS={drift_d15.amount_ks:.3f}"
    )
    print(
        f"Drift Day-30       | level={drift_d30.level.value} "
        f"PSI={drift_d30.amount_psi:.3f} KS={drift_d30.amount_ks:.3f}"
    )
    print(
        f"Flywheel (clean)   | overrides={fw_clean.n_overrides} "
        f"proposed={fw_clean.n_patches_proposed} accepted={fw_clean.n_patches_accepted} "
        f"blocked={fw_clean.n_patches_blocked} harmful_missed={fw_clean.n_harmful_missed}"
    )
    print(
        f"Flywheel (15% nsy) | overrides={fw_noisy.n_overrides} "
        f"proposed={fw_noisy.n_patches_proposed} accepted={fw_noisy.n_patches_accepted} "
        f"blocked={fw_noisy.n_patches_blocked} harmful_blocked={fw_noisy.n_harmful_blocked} "
        f"harmful_missed={fw_noisy.n_harmful_missed}"
    )


def _select_raw_decisions(
    results_dir: Path,
    input_path: Path | None,
) -> tuple[str, list[DecisionRecord]]:
    if input_path is not None:
        rows = load_decisions_jsonl(input_path)
        label = rows[0].model_name if rows else input_path.stem
        return label, rows
    for filename, label in (
        ("ollama_llama32.jsonl", "ollama:llama3.2:latest"),
        ("ollama_qwen25coder.jsonl", "ollama:qwen2.5-coder:latest"),
        ("offline_heuristic.jsonl", "offline_heuristic_candidate"),
    ):
        p = results_dir / filename
        if p.exists():
            rows = load_decisions_jsonl(p)
            if rows:
                return label, rows
    cases = load_dataset(DEFAULT_DATASET_PATH)
    cand = HeuristicCandidateDecisioner()
    return cand.name, [cand.decide(c) for c in cases]


def cmd_generate_data(args: argparse.Namespace) -> int:
    cases = generate_dataset(seed=args.seed)
    out = save_dataset(cases, Path(args.out))
    print(f"Wrote {len(cases)} frozen synthetic cases to {out}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    cases = load_dataset(Path(args.dataset))
    results_dir = Path(args.results_dir)
    out_raw = results_dir / "offline_heuristic.jsonl"
    if out_raw.exists():
        out_raw.unlink()
    cand = HeuristicCandidateDecisioner()
    _, raw_decs = run_shadow_replay(
        cases,
        candidate=cand,
        out_jsonl=out_raw,
        store=ShadowStore(results_dir / "demo.db") if args.write_db else None,
        resume=False,
    )
    suite = evaluate_suite(cases, raw_decs, cand.name, results_dir=None)
    _print_suite_summary(suite)
    if args.scorecard:
        sc_path = write_scorecard_html(suite, Path(args.scorecard))
        print(f"Scorecard written  | {sc_path}")
    return 0


def cmd_eval_ollama(args: argparse.Namespace) -> int:
    cases = load_dataset(Path(args.dataset))
    out_path = Path(args.out)
    store = ShadowStore(Path(args.db))
    cand = OllamaDecisioner(
        model=args.model,
        base_url=args.ollama_url,
        timeout_s=args.timeout_s,
    )
    _, raw_decs = run_shadow_replay(
        cases,
        candidate=cand,
        out_jsonl=out_path,
        store=store,
        resume=not args.no_resume,
        limit=args.limit,
    )
    n_parse_err = sum(1 for d in raw_decs if not d.parse_ok)
    print(
        f"Completed {len(raw_decs)} cases for {args.model} -> {out_path} "
        f"(parse_errors={n_parse_err})"
    )
    return 0


def cmd_eval_experiments(args: argparse.Namespace) -> int:
    cases = load_dataset(Path(args.dataset))
    results_dir = Path(args.results_dir)
    label, rows = _select_raw_decisions(results_dir, Path(args.input) if args.input else None)
    suite = evaluate_suite(cases, rows, label, results_dir=results_dir)
    _print_suite_summary(suite)
    return 0


def cmd_scorecard(args: argparse.Namespace) -> int:
    cases = load_dataset(Path(args.dataset))
    results_dir = Path(args.results_dir)
    label, rows = _select_raw_decisions(results_dir, Path(args.input) if args.input else None)
    suite = evaluate_suite(cases, rows, label, results_dir=None)
    out = write_scorecard_html(suite, Path(args.out))
    print(f"Wrote standalone scorecard HTML/SVG to {out} (model={label})")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    app = create_app(
        db_path=Path(args.db),
        dataset_path=Path(args.dataset),
        results_dir=Path(args.results_dir),
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shadowgate",
        description="Shadow-mode deployment gate and SME feedback flywheel.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate-data", help="Generate frozen 120-case synthetic dataset")
    p_gen.add_argument("--seed", type=int, default=20261225)
    p_gen.add_argument("--out", default=str(DEFAULT_DATASET_PATH))
    p_gen.set_defaults(func=cmd_generate_data)

    p_demo = sub.add_parser("demo", help="Run offline shadow-mode gate demonstration")
    p_demo.add_argument("--dataset", default=str(DEFAULT_DATASET_PATH))
    p_demo.add_argument("--results-dir", default="results")
    p_demo.add_argument("--scorecard", default="results/scorecard_demo.html")
    p_demo.add_argument("--write-db", action="store_true")
    p_demo.set_defaults(func=cmd_demo)

    p_ol = sub.add_parser("eval-ollama", help="Run resumable Ollama shadow evaluation")
    p_ol.add_argument("--model", default="llama3.2:latest")
    p_ol.add_argument("--dataset", default=str(DEFAULT_DATASET_PATH))
    p_ol.add_argument("--out", default="results/ollama_llama32.jsonl")
    p_ol.add_argument("--db", default="results/shadowgate.db")
    p_ol.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p_ol.add_argument("--timeout-s", type=float, default=90.0)
    p_ol.add_argument("--limit", type=int, default=None)
    p_ol.add_argument("--no-resume", action="store_true")
    p_ol.set_defaults(func=cmd_eval_ollama)

    p_exp = sub.add_parser("eval-experiments", help="Evaluate gates and SME flywheel")
    p_exp.add_argument("--dataset", default=str(DEFAULT_DATASET_PATH))
    p_exp.add_argument("--results-dir", default="results")
    p_exp.add_argument("--input", default=None)
    p_exp.set_defaults(func=cmd_eval_experiments)

    p_sc = sub.add_parser("scorecard", help="Generate standalone HTML/SVG scorecard")
    p_sc.add_argument("--dataset", default=str(DEFAULT_DATASET_PATH))
    p_sc.add_argument("--results-dir", default="results")
    p_sc.add_argument("--input", default=None)
    p_sc.add_argument("--out", default="results/scorecard.html")
    p_sc.set_defaults(func=cmd_scorecard)

    p_srv = sub.add_parser("serve", help="Run FastAPI scorecard server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8813)
    p_srv.add_argument("--db", default="results/shadowgate.db")
    p_srv.add_argument("--dataset", default=str(DEFAULT_DATASET_PATH))
    p_srv.add_argument("--results-dir", default="results")
    p_srv.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
