"""Shadow-mode traffic tee and resumable replay engine."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from shadowgate.models import ClaimCase, DecisionRecord
from shadowgate.policies import Decisioner, LegacyRulesDecisioner
from shadowgate.storage import ShadowStore, append_jsonl, load_decisions_jsonl


def run_shadow_replay(
    cases: Sequence[ClaimCase],
    candidate: Decisioner,
    legacy: LegacyRulesDecisioner | None = None,
    out_jsonl: Path | None = None,
    store: ShadowStore | None = None,
    resume: bool = True,
    limit: int | None = None,
) -> tuple[list[DecisionRecord], list[DecisionRecord]]:
    """Run legacy rules and candidate decisioner side-by-side in shadow mode.

    When out_jsonl and resume=True are set, previously completed case_ids are loaded
    instead of re-calling the candidate (critical for resumable local Ollama runs).
    """
    legacy_engine = legacy or LegacyRulesDecisioner()
    selected = list(cases[:limit]) if limit is not None else list(cases)

    existing: dict[str, DecisionRecord] = {}
    if out_jsonl is not None and resume and out_jsonl.exists():
        for rec in load_decisions_jsonl(out_jsonl):
            existing[rec.case_id] = rec

    legacy_decisions: list[DecisionRecord] = []
    candidate_decisions: list[DecisionRecord] = []

    for case in selected:
        leg_dec = legacy_engine.decide(case)
        legacy_decisions.append(leg_dec)

        if case.case_id in existing:
            cand_dec = existing[case.case_id]
        else:
            cand_dec = candidate.decide(case)
            if out_jsonl is not None:
                append_jsonl(out_jsonl, cand_dec.model_dump(mode="json"))
            if store is not None:
                store.log_shadow_decision(cand_dec, legacy_action=leg_dec.action)
                store.log_shadow_decision(leg_dec, legacy_action=leg_dec.action)
        candidate_decisions.append(cand_dec)

    return legacy_decisions, candidate_decisions
