"""FastAPI server exposing the ShadowGate executive scorecard and override API."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from shadowgate.dataset import DEFAULT_DATASET_PATH, filter_slice, load_dataset
from shadowgate.drift import detect_drift
from shadowgate.experiments import evaluate_suite
from shadowgate.models import (
    Action,
    ClaimCase,
    DecisionRecord,
    FailureCategory,
    SliceName,
    SmeOverride,
)
from shadowgate.policies import (
    HeuristicCandidateDecisioner,
    LegacyRulesDecisioner,
    apply_dollar_gate_to_decision,
)
from shadowgate.report_html import render_scorecard_html
from shadowgate.storage import ShadowStore, load_decisions_jsonl


class OverrideRequest(BaseModel):
    override_id: str
    case_id: str
    slice_name: SliceName = SliceName.DAY15_SME
    original_action: Action
    corrected_action: Action
    failure_category: FailureCategory = FailureCategory.POLICY_EXCEPTION
    reason: str
    operator_id: str = "sme-api"
    timestamp_day: int = 16


def _load_best_raw_decisions(
    cases: list[ClaimCase],
    results_dir: Path,
) -> tuple[str, list[DecisionRecord]]:
    for filename, label in (
        ("ollama_llama32.jsonl", "llama3.2:latest"),
        ("ollama_qwen25coder.jsonl", "qwen2.5-coder:latest"),
        ("offline_heuristic.jsonl", "offline_heuristic_candidate"),
    ):
        path = results_dir / filename
        if path.exists():
            rows = load_decisions_jsonl(path)
            if rows:
                return label, rows
    cand = HeuristicCandidateDecisioner()
    return cand.name, [cand.decide(c) for c in cases]


def create_app(
    db_path: Path | None = None,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    results_dir: Path = Path("results"),
) -> FastAPI:
    resolved_db = db_path or Path(os.getenv("SHADOWGATE_DB_PATH", "results/shadowgate.db"))
    store = ShadowStore(resolved_db)
    app = FastAPI(title="ShadowGate Executive Pilot Scorecard", version="0.1.0")

    def _current_suite() -> dict[str, object]:
        cases = load_dataset(dataset_path)
        label, rows = _load_best_raw_decisions(cases, results_dir)
        return evaluate_suite(cases, rows, label, results_dir=None)

    @app.get("/", response_class=HTMLResponse)
    def scorecard_page() -> HTMLResponse:
        return HTMLResponse(content=render_scorecard_html(_current_suite()))

    @app.get("/api/health")
    def health() -> dict[str, object]:
        cases = load_dataset(dataset_path)
        label, rows = _load_best_raw_decisions(cases, results_dir)
        return {
            "status": "ok",
            "model_label": label,
            "raw_decisions_loaded": len(rows),
            "dataset_cases": len(cases),
            "sqlite_decisions": store.count_decisions(),
            "sqlite_overrides": len(store.list_overrides()),
        }

    @app.get("/api/scorecard")
    def scorecard_json() -> dict[str, object]:
        suite = _current_suite()
        overall = suite["overall_scorecards"]
        assert isinstance(overall, dict)
        gates = suite["overall_gates"]
        assert isinstance(gates, list)
        return {
            "model_label": suite["model_label"],
            "n_cases_matched": suite["n_cases_matched"],
            "n_cases_total": suite["n_cases_total"],
            "overall_scorecards": {k: v.model_dump(mode="json") for k, v in overall.items()},
            "overall_gates": [g.model_dump(mode="json") for g in gates],
            "drift_day15": suite["drift_day15"].model_dump(mode="json"),  # type: ignore[attr-defined]
            "drift_day30": suite["drift_day30"].model_dump(mode="json"),  # type: ignore[attr-defined]
            "flywheel_clean": suite["flywheel_clean"].model_dump(mode="json"),  # type: ignore[attr-defined]
            "flywheel_noisy": suite["flywheel_noisy"].model_dump(mode="json"),  # type: ignore[attr-defined]
        }

    @app.get("/api/drift")
    def drift_endpoint() -> dict[str, object]:
        cases = load_dataset(dataset_path)
        day1 = filter_slice(cases, SliceName.DAY1_BASELINE)
        day15 = filter_slice(cases, SliceName.DAY15_SME)
        day30 = filter_slice(cases, SliceName.DAY30_DRIFT)
        return {
            "day15_vs_day1": detect_drift(day1, day15).model_dump(mode="json"),
            "day30_vs_day1": detect_drift(day1, day30).model_dump(mode="json"),
        }

    @app.get("/api/overrides")
    def list_overrides() -> list[dict[str, object]]:
        stored = store.list_overrides()
        if stored:
            return [o.model_dump(mode="json") for o in stored]
        suite = _current_suite()
        seeded = suite["overrides_noisy"]
        assert isinstance(seeded, list)
        return [o.model_dump(mode="json") for o in seeded if isinstance(o, SmeOverride)]

    @app.post("/api/overrides")
    def create_override(req: OverrideRequest) -> dict[str, object]:
        override = SmeOverride(
            override_id=req.override_id,
            case_id=req.case_id,
            slice_name=req.slice_name,
            original_action=req.original_action,
            corrected_action=req.corrected_action,
            failure_category=req.failure_category,
            reason=req.reason,
            is_noisy_edit=False,
            operator_id=req.operator_id,
            timestamp_day=req.timestamp_day,
        )
        store.log_override(override)
        return {"stored": True, "override": override.model_dump(mode="json")}

    @app.post("/api/shadow/replay")
    def replay_case(case: ClaimCase) -> dict[str, object]:
        legacy = LegacyRulesDecisioner().decide(case)
        raw_cand = HeuristicCandidateDecisioner().decide(case)
        gated_cand = apply_dollar_gate_to_decision(case, raw_cand)
        row_id = store.log_shadow_decision(gated_cand, legacy_action=legacy.action)
        store.log_shadow_decision(legacy, legacy_action=legacy.action)
        return {
            "audit_row_id": row_id,
            "case_id": case.case_id,
            "legacy": legacy.model_dump(mode="json"),
            "candidate_raw": raw_cand.model_dump(mode="json"),
            "candidate_dollar_gated": gated_cand.model_dump(mode="json"),
            "agrees_with_legacy": gated_cand.action == legacy.action,
        }

    return app
