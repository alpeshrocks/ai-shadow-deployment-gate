"""Tests for dataset, resumable shadow runner, JSON parsing, HTML report, and FastAPI."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shadowgate.dataset import filter_slice, generate_dataset, load_dataset, save_dataset
from shadowgate.experiments import evaluate_suite
from shadowgate.models import Action, SliceName
from shadowgate.policies import (
    HeuristicCandidateDecisioner,
    OllamaDecisioner,
    _extract_json_action,
    ollama_available,
)
from shadowgate.report_html import render_scorecard_html
from shadowgate.server import create_app
from shadowgate.shadow_runner import run_shadow_replay
from shadowgate.storage import ShadowStore


def test_dataset_frozen_shape() -> None:
    cases = generate_dataset()
    assert len(cases) == 120
    assert len(filter_slice(cases, SliceName.DAY1_BASELINE)) == 40
    assert len(filter_slice(cases, SliceName.DAY15_SME)) == 40
    assert len(filter_slice(cases, SliceName.DAY30_DRIFT)) == 40
    assert len({c.case_id for c in cases}) == 120


def test_json_action_parser() -> None:
    action, conf, reason, ok, err = _extract_json_action(
        '```json\n{"action":"auto_deny","confidence":0.82,"reason":"Expired"}\n```'
    )
    assert ok
    assert err is None
    assert action == Action.AUTO_DENY
    assert conf == 0.82
    assert reason == "Expired"

    bad_action, _, _, ok2, err2 = _extract_json_action("not json at all")
    assert not ok2
    assert err2 == "unparseable_json"
    assert bad_action == Action.ESCALATE_TO_HUMAN


def test_resumable_shadow_replay_and_sqlite(tmp_path: Path) -> None:
    cases = generate_dataset()[:10]
    out_jsonl = tmp_path / "run.jsonl"
    store = ShadowStore(tmp_path / "shadow.db")
    cand = HeuristicCandidateDecisioner()

    _, first = run_shadow_replay(cases[:5], cand, out_jsonl=out_jsonl, store=store, resume=True)
    assert len(first) == 5
    assert store.count_decisions() == 10

    # Resuming with all 10 cases only runs the remaining 5
    _, second = run_shadow_replay(cases, cand, out_jsonl=out_jsonl, store=store, resume=True)
    assert len(second) == 10
    assert store.count_decisions() == 20


def test_html_scorecard_and_fastapi_endpoints(tmp_path: Path) -> None:
    ds_path = tmp_path / "cases.jsonl"
    cases = generate_dataset()
    save_dataset(cases, ds_path)

    res_dir = tmp_path / "results"
    res_dir.mkdir()
    cand = HeuristicCandidateDecisioner()
    run_shadow_replay(cases, cand, out_jsonl=res_dir / "offline_heuristic.jsonl", resume=False)

    app = create_app(db_path=tmp_path / "api.db", dataset_path=ds_path, results_dir=res_dir)
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    html_resp = client.get("/")
    assert html_resp.status_code == 200
    assert "<svg" in html_resp.text
    assert "ShadowGate Executive Pilot Scorecard" in html_resp.text

    sc_resp = client.get("/api/scorecard")
    assert sc_resp.status_code == 200
    assert sc_resp.json()["n_cases_matched"] == 120

    drift_resp = client.get("/api/drift")
    assert drift_resp.status_code == 200
    assert drift_resp.json()["day30_vs_day1"]["level"] == "ALERT"

    ovr_post = client.post(
        "/api/overrides",
        json={
            "override_id": "OVR-API-1",
            "case_id": cases[0].case_id,
            "original_action": "AUTO_DENY",
            "corrected_action": "ESCALATE_TO_HUMAN",
            "reason": "API test override",
        },
    )
    assert ovr_post.status_code == 200
    listed = client.get("/api/overrides").json()
    assert any(o["override_id"] == "OVR-API-1" for o in listed)

    replay = client.post("/api/shadow/replay", json=cases[0].model_dump(mode="json"))
    assert replay.status_code == 200
    assert replay.json()["case_id"] == cases[0].case_id

    # Verify standalone render function directly
    loaded = load_dataset(ds_path)
    suite = evaluate_suite(loaded, [cand.decide(c) for c in loaded], cand.name)
    html_text = render_scorecard_html(suite)
    assert "Regression Gate Patch Log" in html_text


@pytest.mark.ollama
def test_ollama_single_case_smoke() -> None:
    if not ollama_available():
        pytest.skip("Ollama server not running locally")
    case = generate_dataset()[0]
    dec = OllamaDecisioner(model="llama3.2:latest", timeout_s=45.0).decide(case)
    assert dec.case_id == case.case_id
    assert dec.action in set(Action)
