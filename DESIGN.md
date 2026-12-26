# Design notes: ai-shadow-deployment-gate

## Purpose

A pilot deployment that scores an AI triage model solely on 3-way accuracy can pass promotion while losing thousands of dollars on a handful of high-value invalid claims. `shadowgate` separates decision generation from economic promotion checks and feeds SME overrides back into regression tests.

## Architecture

### Frozen synthetic dataset (`src/shadowgate/dataset.py`)

120 deterministic B2B invoice disputes and warranty claims (`data/cases_120.jsonl`), split into three 40-case time slices:

- `day1_baseline`: routine valid approvals, duplicate/expired/missing-evidence denials, and high-value policy exceptions.
- `day15_sme`: operational edge cases including `subject_to_inspection` freight damage with photo evidence, strategic-vendor grace periods, and persuasive narratives claiming missing documents were emailed separately.
- `day30_drift`: higher-value distribution shift ($1,800-$8,000), split-invoice fraud flags, non-USD FX delta mismatches, and urgent executive-pressure anomalies.

All labels come from a deterministic synthetic v2 policy oracle so experiments are reproducible.

### Shadow-mode traffic tee (`src/shadowgate/shadow_runner.py`, `src/shadowgate/storage.py`)

- Runs `legacy_rules_v1` alongside any candidate decisioner (`HeuristicCandidateDecisioner` offline or `OllamaDecisioner` over local HTTP).
- Appends every raw prediction to JSONL, flushing each row so Ollama runs can resume after interruptions.
- Logs structured decisions and SME overrides into SQLite (WAL mode).

### Asymmetric dollar-weighted economics (`src/shadowgate/economics.py`)

- `ESCALATE_TO_HUMAN`: fixed `$12.00` review cost.
- `AUTO_APPROVE` on valid claim: `$0.00` (saves `$12.00` vs all-human baseline).
- `AUTO_APPROVE` on invalid claim: full claim value (`$150` to `$8,000`).
- `AUTO_DENY` on invalid claim: `$0.00`.
- `AUTO_DENY` on valid claim: `$45.00 + 8%` of claim value (rework, SLA friction, churn).

Uncertainty uses Wilson 95% score CIs for accuracy and paired bootstrap 95% CIs (2,000 resamples) for net savings per 1,000 cases vs legacy rules. The promotion decision emits `PROMOTE`, `CANARY`, `HOLD`, or `ROLLBACK` using net savings CI, parse error rate, single-case tail loss caps, and drift level.

### Selective escalation wrapper (`src/shadowgate/policies.py`)

Wraps any raw model decision with a break-even expected-loss check. When `estimated_error_prob * loss_if_wrong > $12.00` or hard risk flags trigger (split-invoice flag, FX delta, missing receiving report, amount >= $2,500), the case escalates to human review. Parse failures always escalate safely and still count toward the parse-error rollback cap.

### Distribution drift detector (`src/shadowgate/drift.py`)

Computes quantile-binned Population Stability Index (PSI) with epsilon smoothing, two-sample KS statistic, vendor-tier total variation distance (TVD), non-USD share delta, and split-invoice fraud rate. It flags `OK`, `WARN`, or `ALERT` with plain-text reasons.

### SME feedback-to-eval flywheel (`src/shadowgate/flywheel.py`)

Ingests operator overrides on Day-15 disagreements, clusters them by `(failure_category, corrected_action)`, and synthesizes candidate guardrail rules and few-shot snippets. Each candidate patch runs against the Day-1 golden set before acceptance. Patches that raise Day-1 cost, drop Day-1 accuracy by > 2.5 percentage points, or introduce any new false auto-approval >= `$500` are rejected. One design limitation is tested directly: a harmful narrow edit whose trigger pattern does not appear in the Day-1 golden set (such as split-invoice fraud) passes the Day-1 check.

### Executive pilot scorecard (`src/shadowgate/report_html.py`, `src/shadowgate/server.py`)

Standalone single-file HTML/SVG report (`results/scorecard.html`) with no external CDNs or JS frameworks. The FastAPI server binds to `127.0.0.1:8813` and exposes scorecard HTML/JSON, drift API, override ingestion, and live shadow replay.

## Design decisions

Dependencies are limited to Python 3.12 stdlib (`sqlite3`) plus `fastapi`, `uvicorn`, `pydantic`, and `httpx`.

The standalone inline SVG/CSS HTML scorecard needs no frontend build chain, so artifacts stay portable with no external dependencies.

`scripts/report.py` reads raw JSONL outputs and handles both partial and complete runs.
