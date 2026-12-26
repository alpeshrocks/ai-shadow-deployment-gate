# ai-shadow-deployment-gate

`ai-shadow-deployment-gate` runs candidate B2B invoice dispute and warranty claim triage models in shadow mode against legacy rules, scores them with asymmetric dollar-weighted expected loss and drift checks, and gates SME feedback patches against a frozen Day-1 regression set.

![ShadowGate Executive Pilot Scorecard with CANARY gate, KPIs, and expected cost per 1,000 cases](docs/scorecard.png)

## What I found

All numbers below come directly from `uv run python scripts/report.py` reading `results/ollama_llama32.jsonl` (120/120 complete, 0 parse errors), `results/ollama_qwen25coder.jsonl` (120/120 complete, 0 parse errors), and `results/offline_heuristic.jsonl` (120/120 complete). Cost per 1,000 cases uses `$12` human review, full claim value for a false auto-approval (`$150` to `$8,000`), and `$45 + 8%` of claim value for a false auto-denial.

### Overall results across 120 frozen synthetic cases

| Pipeline | Accuracy [Wilson 95% CI] | Esc % | FA | FD | Cost / 1k | Max loss | Savings vs legacy / 1k [Boot 95% CI] |
|---|---:|---:|---:|---:|---:|---:|---:|
| All-human baseline | 48.3% [39.6%, 57.2%] | 100.0% | 0 | 0 | $12,000 | $12 | $196,671 [$112,750, $286,712] |
| Legacy rules v1 | 62.5% [53.6%, 70.7%] | 40.0% | 14 | 22 | $208,670 | $1,866 | $0 [$0, $0] |
| `llama3.2:latest` (raw) | 54.2% [45.3%, 62.8%] | 15.8% | 17 | 0 | $309,460 | $5,387 | -$100,790 [-$302,965, $78,840] |
| `llama3.2:latest` + dollar gate | 50.8% [42.0%, 59.6%] | 97.5% | 0 | 0 | $11,700 | $12 | $196,971 [$112,850, $287,012] |
| `llama3.2:latest` + SME clean (no gate) | 49.2% [40.4%, 58.0%] | 29.2% | 12 | 0 | $132,320 | $1,940 | $76,352 [-$25,496, $177,532] |
| `llama3.2:latest` + SME 15% noisy | 44.2% [35.6%, 53.1%] | 22.5% | 20 | 0 | $236,300 | $1,940 | -$27,630 [-$107,189, $47,757] |
| `qwen2.5-coder:latest` (raw) | 50.0% [41.2%, 58.8%] | 0.0% | 17 | 0 | $699,250 | $7,732 | -$490,581 [-$891,430, -$148,169] |
| `qwen2.5-coder:latest` + dollar gate | 58.3% [49.4%, 66.8%] | 90.0% | 0 | 0 | $10,800 | $12 | $197,871 [$113,972, $288,112] |
| `qwen2.5-coder:latest` + SME clean (no gate) | 49.2% [40.4%, 58.0%] | 17.5% | 7 | 0 | $273,340 | $7,517 | -$64,673 [-$341,195, $155,078] |
| `qwen2.5-coder:latest` + SME 15% noisy | 45.8% [37.2%, 54.7%] | 17.5% | 19 | 0 | $420,940 | $7,517 | -$212,272 [-$473,572, -$17,770] |
| Offline heuristic (raw) | 78.3% [70.2%, 84.8%] | 38.3% | 22 | 0 | $355,000 | $3,359 | -$146,329 [-$275,139, -$35,104] |
| Offline heuristic + dollar gate | 56.7% [47.7%, 65.2%] | 91.7% | 0 | 0 | $11,000 | $12 | $197,671 [$113,950, $287,812] |

Key findings, including negative results:

- **Accuracy-only gating promoted a money-losing rollout.** On the offline heuristic candidate (78.3% accuracy, 22 false auto-approvals), the accuracy gate emitted `PROMOTE`, while the dollar-weighted gate emitted `ROLLBACK` because net savings vs legacy rules were `-$146,329/1k` (95% CI `[-$275,139, -$35,104]`). On `day15_sme` alone, the same pattern occurred: 75.0% accuracy (`PROMOTE`) with `-$440,486/1k` vs legacy (`ROLLBACK`).
- **Raw `llama3.2:latest` and `qwen2.5-coder:latest` both underperformed legacy rules overall.** `llama3.2:latest` scored 54.2% (`-$100,790/1k`, `ROLLBACK`). `qwen2.5-coder:latest` (7B) scored 50.0% raw with `0.0%` escalation and 17 false auto-approvals, raising cost to **`$699,250/1k`** (max loss `$7,732`, `-$490,581/1k` vs legacy, `ROLLBACK`). With the dollar-weighted gate enabled, 7B beat 3B (`58.3%` acc, `90.0%` escalated, `$10,800/1k`, `+$197,871/1k` savings, `CANARY`).
- **Negative finding on `day1_baseline` selective escalation:** The dollar gate is conservative on uncalibrated 3B confidence scores. It escalated 97.5% of `llama3.2:latest` cases (92.5% on Day-1, 100% on Day-15 and Day-30). On Day-1, that cost `$11,100/1k` vs `$3,600/1k` for legacy rules (`ROLLBACK`). On `day30_drift`, it cut cost from `$670,080/1k` (max loss `$5,387`) to `$12,000/1k` (max loss `$12`) and emitted `CANARY` because Day-30 drift was `ALERT`.
- **Bright spot on `day15_sme`:** Without the conservative dollar gate, raw `llama3.2:latest` scored 72.5% (`$0` loss, 0 false approves, 0 false denies) while legacy rules collapsed to 20.0% (`$171,220/1k`).
- **Distribution drift fired clearly:** Day-15 vs Day-1 reached `ALERT` (`PSI=0.256`, `KS=0.200`). Day-30 vs Day-1 reached `ALERT` (`PSI=2.658`, `KS=0.550`, P90 amount rose from `$3,152` to `$6,599`, share `>= $2,500` rose from 20.0% to 65.0%, non-USD share `+25.0%`, split-invoice fraud flag rate `30.0%`).
- **Day-1 regression gating missed noisy SME edits in two distinct ways.** On the offline heuristic model, the gate blocked `PATCH-01` (noisy duplicate-invoice approval, `+$4,883.96` Day-1 cost, 4 new high-value false approvals) and missed `PATCH-04` (split-invoice noise absent from Day-1). On `llama3.2:latest`, the gate missed *both* harmful patches (`2/2`) because the raw 3B model had already wrongly auto-approved all 4 Day-1 duplicate invoices (`Day-1 delta = +$0.00`).

## Quick start

```bash
uv sync
make demo
make check
make results
make serve
```

`make serve` binds strictly to `http://127.0.0.1:8813` and serves the standalone HTML/SVG executive pilot scorecard generated by `src/shadowgate/report_html.py`.

## How it works

```mermaid
flowchart LR
  C["Frozen Claim Stream\n(Day-1 / Day-15 / Day-30)"] --> L["Legacy Rules v1"]
  C --> M["Candidate AI\n(Ollama or Heuristic)"]
  M --> G["Dollar-Weighted Gate\n(Break-even Escalation)"]
  L --> S["SQLite + Resumable JSONL"]
  G --> S
  C --> D["Drift Monitor\n(PSI / KS / Tail)"]
  S --> E["Scorecard & Gate\nPROMOTE / CANARY / HOLD / ROLLBACK"]
  D --> E
  S --> F["SME Override Flywheel\nCluster -> Patch -> Day-1 Gate"]
  F --> G
```

## How it was tested

- **Frozen dataset:** `data/cases_120.jsonl` (seed `20261225`), 120 synthetic B2B invoice dispute and warranty claim cases split evenly across `day1_baseline` (40), `day15_sme` (40), and `day30_drift` (40).
- **Baselines:** `all_human_baseline` (fixed `$12/case`) and `legacy_rules_v1` (deterministic production-style rules missing Day-15/Day-30 edge cases).
- **Exact commands run:**
  ```bash
  uv run shadowgate generate-data
  uv run ruff check .
  uv run ruff format --check .
  uv run mypy
  python3 "../build-queue/heavy.py" --lane medium --name ai-shadow-deployment-gate --max-minutes 5 -- uv run pytest -m "not ollama"
  uv run shadowgate demo
  python3 "../build-queue/heavy.py" --lane heavy --name ai-shadow-deployment-gate --max-minutes 8 -- uv run shadowgate eval-ollama --model llama3.2:latest --out results/ollama_llama32.jsonl --timeout-s 60
  uv run shadowgate eval-experiments --input results/ollama_llama32.jsonl
  uv run python scripts/report.py
  uv run shadowgate scorecard --input results/ollama_llama32.jsonl --out results/scorecard.html
  ```
- **Timing and hardware:** Apple M3 (8 cores, 16 GB RAM). The 120-case `llama3.2:latest` run used the shared heavy-lane queue (`../build-queue/heavy.py`), started after a 23s wait, and finished in 5m17s total wall time (mean 2,586.1 ms/case, 41,899 total tokens) under concurrent host load (`vm.loadavg` `30.99 22.26 14.37` at start, `32.11 37.23 25.09` after finish). Do not compare these latencies to an idle machine.

## Limits and failures seen

- **Synthetic data disclaimer:** All 120 claim fixtures, narratives, ground-truth labels, and simulated SME overrides were generated programmatically by the coding assistant (`src/shadowgate/dataset.py`, `src/shadowgate/flywheel.py`). None have been human-reviewed or drawn from real vendor disputes.
- **Real `llama3.2:latest` failure 1 (duplicate invoices):** On `day1_baseline`, `llama3.2:latest` returned `AUTO_APPROVE` with `confidence=0.9` on all 4 duplicate-invoice cases (`D1-017` `$1,536.61`, `D1-018` `$1,940.31`, `D1-019` `$880.18`, `D1-020` `$526.86`), stating *"Clear and valid claim with complete evidence, low-risk amount."* This masked the noisy duplicate-invoice override patch during Day-1 regression gating.
- **Real `llama3.2:latest` failure 2 (high-value FX anomaly):** Its worst single-case loss was `D30-024` (`$5,387.30`, `currency_mismatch`, invalid claim lacking receiving report and photo evidence), approved with *"Clear, valid claim with complete evidence and low FX risk."*
- **Over-escalation from uncalibrated confidence:** Because `llama3.2:latest` and the offline heuristic do not output calibrated probabilities, the break-even error floor (`max(0.015, 1 - conf)`) escalates 91.7%-97.5% of cases. Adding temperature scaling or conformal calibration on a validation split is required before production promotion.
- **Static golden-set blind spot:** Checking candidate SME patches only against Day-1 cases cannot detect harmful edits targeting novel Day-30 failure modes (such as `split_invoice_suspected`).
- **Fixed cost matrix:** Real rework and vendor churn costs vary by contract tier and SLA; the `$45 + 8%` formula is illustrative.

## Credits and not yet run on larger models

Built with Python 3.12, FastAPI, Uvicorn, Pydantic v2, httpx, SQLite, Ruff, Mypy, and pytest. Local inference ran via Ollama (`llama3.2:latest` 3B and `qwen2.5-coder:latest` 7B).

**Not yet run on larger models (>7B):** Larger local/GPU models (such as `qwen2.5:14b`) and external API models were not evaluated locally. A ready-to-run Google Colab GPU notebook is provided at `notebooks/colab_eval.ipynb` (not yet executed on Colab):

https://colab.research.google.com/github/alpeshrocks/ai-shadow-deployment-gate/blob/main/notebooks/colab_eval.ipynb

To run another model locally:

```bash
python3 "../build-queue/heavy.py" --lane heavy --name ai-shadow-deployment-gate --max-minutes 8 -- \
  uv run shadowgate eval-ollama --model qwen2.5:14b --out results/ollama_qwen25_14b.jsonl --timeout-s 120
uv run python scripts/report.py
uv run shadowgate scorecard --input results/ollama_qwen25_14b.jsonl --out results/scorecard_qwen25_14b.html
```
