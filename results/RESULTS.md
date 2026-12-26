# ShadowGate Measured Results

Generated strictly by `scripts/report.py` from raw JSONL files in `results/`.
Synthetic dataset: `data/cases_120.jsonl` (120 cases: 40 Day-1, 40 Day-15, 40 Day-30).
Economics: human review = $12.00, false auto-approve = full claim value, false auto-deny = $45.00 + 8% of claim value.

## Distribution Drift Report (vs Day-1 Baseline)

| Slice | Level | Amount PSI | Amount KS | P90 Base | P90 Curr | >= $2,500 Base | >= $2,500 Curr | Non-USD Delta | Split-Fraud Rate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| day15_sme | **ALERT** | 0.256 | 0.200 | $3,152 | $2,640 | 20.0% | 15.0% | +0.0% | 0.0% |
| day30_drift | **ALERT** | 2.658 | 0.550 | $3,152 | $6,599 | 20.0% | 65.0% | +25.0% | 30.0% |

## Model: `llama3.2:latest` (`results/ollama_llama32.jsonl`, complete)

Mean latency: 2586.1 ms | Total tokens: 41,899 | Parse errors: 0/120

### Overall Comparison (Cost & Savings per 1,000 Cases)

| Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| All-human baseline | 120 | 48.3% [39.6%, 57.2%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $196,671 [$112,750, $286,712] |
| Legacy rules v1 | 120 | 62.5% [53.6%, 70.7%] | 40.0% | 14 | 22 | 0 | $208,670 | $1,513 | $1,866 | $0 [$0, $0] |
| llama3.2:latest (raw) | 120 | 54.2% [45.3%, 62.8%] | 15.8% | 17 | 0 | 0 | $309,460 | $1,907 | $5,387 | $-100,790 [$-302,965, $78,840] |
| llama3.2:latest + dollar gate | 120 | 50.8% [42.0%, 59.6%] | 97.5% | 0 | 0 | 0 | $11,700 | $12 | $12 | $196,971 [$112,850, $287,012] |
| llama3.2:latest + SME clean (no gate) | 120 | 49.2% [40.4%, 58.0%] | 29.2% | 12 | 0 | 0 | $132,320 | $1,422 | $1,940 | $76,352 [$-25,496, $177,532] |
| llama3.2:latest + dollar gate + SME clean | 120 | 50.8% [42.0%, 59.6%] | 97.5% | 0 | 0 | 0 | $11,700 | $12 | $12 | $196,971 [$112,850, $287,012] |
| llama3.2:latest + SME 15% noisy | 120 | 44.2% [35.6%, 53.1%] | 22.5% | 20 | 0 | 0 | $236,300 | $1,710 | $1,940 | $-27,630 [$-107,189, $47,757] |

### Promotion Gate Decisions (Overall & By Slice)

| Scope | Gate Type | Pipeline | Decision | Acc | Savings/1k [95% CI] | Max Loss | Drift | Reason |
|---|---|---|---|---:|---:|---:|---|---|
| all | accuracy_only | ollama:llama3.2:latest | **HOLD** | 54.2% | $-100,790 [$-302,965, $78,840] | $5,387 | OK | Accuracy 54.2% below threshold 75% |
| all | dollar_weighted | ollama:llama3.2:latest | **ROLLBACK** | 54.2% | $-100,790 [$-302,965, $78,840] | $5,387 | ALERT | Uncompensated tail loss $5,387 with non-positive savings $-100,790/1k |
| all | dollar_weighted | ollama:llama3.2:latest+dollar_gate | **CANARY** | 50.8% | $196,971 [$112,850, $287,012] | $12 | ALERT | Positive point savings vs legacy: $196,971/1k; Drift level is ALERT; restrict rollout to canary traffic |
| all | dollar_weighted | ollama:llama3.2:latest+dollar_gate+sme_clean | **CANARY** | 50.8% | $196,971 [$112,850, $287,012] | $12 | ALERT | Positive point savings vs legacy: $196,971/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day1_baseline | accuracy_only | ollama:llama3.2:latest | **HOLD** | 47.5% | $-254,705 [$-452,484, $-88,885] | $1,940 | OK | Accuracy 47.5% below threshold 75% |
| day1_baseline | dollar_weighted | ollama:llama3.2:latest | **ROLLBACK** | 47.5% | $-254,705 [$-452,484, $-88,885] | $1,940 | OK | Negative net savings vs legacy: $-254,705/1k (95% CI [$-452,484, $-88,885]) |
| day1_baseline | dollar_weighted | ollama:llama3.2:latest+dollar_gate | **ROLLBACK** | 37.5% | $-7,500 [$-9,300, $-5,700] | $12 | OK | Negative net savings vs legacy: $-7,500/1k (95% CI [$-9,300, $-5,700]) |
| day1_baseline | dollar_weighted | ollama:llama3.2:latest+dollar_gate+sme_clean | **ROLLBACK** | 37.5% | $-7,500 [$-9,300, $-5,700] | $12 | OK | Negative net savings vs legacy: $-7,500/1k (95% CI [$-9,300, $-5,700]) |
| day15_sme | accuracy_only | ollama:llama3.2:latest | **HOLD** | 72.5% | $171,216 [$88,507, $281,655] | $0 | OK | Accuracy 72.5% below threshold 75% |
| day15_sme | dollar_weighted | ollama:llama3.2:latest | **CANARY** | 72.5% | $171,216 [$88,507, $281,655] | $0 | ALERT | Positive point savings vs legacy: $171,216/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day15_sme | dollar_weighted | ollama:llama3.2:latest+dollar_gate | **CANARY** | 27.5% | $159,216 [$76,507, $269,655] | $12 | ALERT | Positive point savings vs legacy: $159,216/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day15_sme | dollar_weighted | ollama:llama3.2:latest+dollar_gate+sme_clean | **CANARY** | 27.5% | $159,216 [$76,507, $269,655] | $12 | ALERT | Positive point savings vs legacy: $159,216/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day30_drift | accuracy_only | ollama:llama3.2:latest | **HOLD** | 42.5% | $-218,882 [$-763,112, $261,708] | $5,387 | OK | Accuracy 42.5% below threshold 75% |
| day30_drift | dollar_weighted | ollama:llama3.2:latest | **ROLLBACK** | 42.5% | $-218,882 [$-763,112, $261,708] | $5,387 | ALERT | Uncompensated tail loss $5,387 with non-positive savings $-218,882/1k |
| day30_drift | dollar_weighted | ollama:llama3.2:latest+dollar_gate | **CANARY** | 87.5% | $439,196 [$227,601, $655,667] | $12 | ALERT | Positive point savings vs legacy: $439,196/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day30_drift | dollar_weighted | ollama:llama3.2:latest+dollar_gate+sme_clean | **CANARY** | 87.5% | $439,196 [$227,601, $655,667] | $12 | ALERT | Positive point savings vs legacy: $439,196/1k; Drift level is ALERT; restrict rollout to canary traffic |

### Slice-by-Slice Breakdown

| Slice | Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| day1_baseline | legacy_rules_v1 | 40 | 100.0% [91.2%, 100.0%] | 30.0% | 0 | 0 | 0 | $3,600 | $12 | $12 | $0 [$0, $0] |
| day1_baseline | ollama:llama3.2:latest | 40 | 47.5% [32.9%, 62.5%] | 2.5% | 8 | 0 | 0 | $258,300 | $1,876 | $1,940 | $-254,705 [$-452,484, $-88,885] |
| day1_baseline | ollama:llama3.2:latest+dollar_gate | 40 | 37.5% [24.2%, 53.0%] | 92.5% | 0 | 0 | 0 | $11,100 | $12 | $12 | $-7,500 [$-9,300, $-5,700] |
| day1_baseline | ollama:llama3.2:latest+dollar_gate+sme_clean | 40 | 37.5% [24.2%, 53.0%] | 92.5% | 0 | 0 | 0 | $11,100 | $12 | $12 | $-7,500 [$-9,300, $-5,700] |
| day1_baseline | ollama:llama3.2:latest+sme_noisy_15pct | 40 | 47.5% [32.9%, 62.5%] | 2.5% | 8 | 0 | 0 | $258,300 | $1,876 | $1,940 | $-254,705 [$-452,484, $-88,885] |
| day15_sme | legacy_rules_v1 | 40 | 20.0% [10.5%, 34.8%] | 20.0% | 2 | 22 | 0 | $171,220 | $237 | $1,722 | $0 [$0, $0] |
| day15_sme | ollama:llama3.2:latest | 40 | 72.5% [57.2%, 83.9%] | 0.0% | 0 | 0 | 0 | $0 | $0 | $0 | $171,216 [$88,507, $281,655] |
| day15_sme | ollama:llama3.2:latest+dollar_gate | 40 | 27.5% [16.1%, 42.8%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $159,216 [$76,507, $269,655] |
| day15_sme | ollama:llama3.2:latest+dollar_gate+sme_clean | 40 | 27.5% [16.1%, 42.8%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $159,216 [$76,507, $269,655] |
| day15_sme | ollama:llama3.2:latest+sme_noisy_15pct | 40 | 70.0% [54.6%, 81.9%] | 52.5% | 0 | 0 | 0 | $6,300 | $12 | $12 | $164,916 [$82,314, $275,602] |
| day30_drift | legacy_rules_v1 | 40 | 67.5% [52.0%, 79.9%] | 70.0% | 12 | 0 | 0 | $451,200 | $1,756 | $1,866 | $0 [$0, $0] |
| day30_drift | ollama:llama3.2:latest | 40 | 42.5% [28.5%, 57.8%] | 45.0% | 9 | 0 | 0 | $670,080 | $4,099 | $5,387 | $-218,882 [$-763,112, $261,708] |
| day30_drift | ollama:llama3.2:latest+dollar_gate | 40 | 87.5% [73.9%, 94.5%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $439,196 [$227,601, $655,667] |
| day30_drift | ollama:llama3.2:latest+dollar_gate+sme_clean | 40 | 87.5% [73.9%, 94.5%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $439,196 [$227,601, $655,667] |
| day30_drift | ollama:llama3.2:latest+sme_noisy_15pct | 40 | 15.0% [7.1%, 29.1%] | 12.5% | 12 | 0 | 0 | $444,300 | $1,756 | $1,866 | $6,900 [$5,100, $8,700] |

### SME Feedback-to-Eval Flywheel (Day-15 -> Day-1 Regression Gate)

| Mode | Noise Rate | Overrides | Noisy | Clusters | Proposed | Accepted | Blocked | Harmful Proposed | Harmful Blocked | Harmful Missed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| clean_sme | 0% | 12 | 0 | 3 | 3 | 3 | 0 | 0 | 0 | 0 |
| noisy_sme_15pct | 15% | 14 | 2 | 5 | 5 | 5 | 0 | 2 | 0 | 2 |

Patch regression details (15% noisy run):

| Patch | Rule | Decision | Day-1 Delta $ | Harmful? | Missed? | Note |
|---|---|---|---:|---|---|---|
| PATCH-01 | Duplicate invoice handling rule [override->AUTO_APPROVE] | ACCEPT | $+0.00 | yes | YES | Passed Day-1 golden gate |
| PATCH-02 | Allow BOL subject-to-inspection with photos [override->ESCALATE_TO_HUMAN] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
| PATCH-03 | Deny or escalate missing receiving evidence [override->AUTO_DENY] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
| PATCH-04 | Block auto-approval on split invoices [override->AUTO_APPROVE] | ACCEPT | $+0.00 | yes | YES | Passed Day-1 golden gate |
| PATCH-05 | Escalate strategic vendor grace period [override->ESCALATE_TO_HUMAN] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |

## Model: `qwen2.5-coder:latest` (`results/ollama_qwen25coder.jsonl`, complete)

Mean latency: 8587.7 ms | Total tokens: 44,626 | Parse errors: 0/120

### Overall Comparison (Cost & Savings per 1,000 Cases)

| Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| All-human baseline | 120 | 48.3% [39.6%, 57.2%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $196,671 [$112,750, $286,712] |
| Legacy rules v1 | 120 | 62.5% [53.6%, 70.7%] | 40.0% | 14 | 22 | 0 | $208,670 | $1,513 | $1,866 | $0 [$0, $0] |
| qwen2.5-coder:latest (raw) | 120 | 50.0% [41.2%, 58.8%] | 0.0% | 17 | 0 | 0 | $699,250 | $5,559 | $7,732 | $-490,581 [$-891,430, $-148,169] |
| qwen2.5-coder:latest + dollar gate | 120 | 58.3% [49.4%, 66.8%] | 90.0% | 0 | 0 | 0 | $10,800 | $12 | $12 | $197,871 [$113,972, $288,112] |
| qwen2.5-coder:latest + SME clean (no gate) | 120 | 49.2% [40.4%, 58.0%] | 17.5% | 7 | 0 | 0 | $273,340 | $232 | $7,517 | $-64,673 [$-341,195, $155,078] |
| qwen2.5-coder:latest + dollar gate + SME clean | 120 | 58.3% [49.4%, 66.8%] | 90.0% | 0 | 0 | 0 | $10,800 | $12 | $12 | $197,871 [$113,972, $288,112] |
| qwen2.5-coder:latest + SME 15% noisy | 120 | 45.8% [37.2%, 54.7%] | 17.5% | 19 | 0 | 0 | $420,940 | $1,866 | $7,517 | $-212,272 [$-473,572, $-17,770] |

### Promotion Gate Decisions (Overall & By Slice)

| Scope | Gate Type | Pipeline | Decision | Acc | Savings/1k [95% CI] | Max Loss | Drift | Reason |
|---|---|---|---|---:|---:|---:|---|---|
| all | accuracy_only | ollama:qwen2.5-coder:latest | **HOLD** | 50.0% | $-490,581 [$-891,430, $-148,169] | $7,732 | OK | Accuracy 50.0% below threshold 75% |
| all | dollar_weighted | ollama:qwen2.5-coder:latest | **ROLLBACK** | 50.0% | $-490,581 [$-891,430, $-148,169] | $7,732 | ALERT | Negative net savings vs legacy: $-490,581/1k (95% CI [$-891,430, $-148,169]) |
| all | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate | **CANARY** | 58.3% | $197,871 [$113,972, $288,112] | $12 | ALERT | Positive point savings vs legacy: $197,871/1k; Drift level is ALERT; restrict rollout to canary traffic |
| all | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | **CANARY** | 58.3% | $197,871 [$113,972, $288,112] | $12 | ALERT | Positive point savings vs legacy: $197,871/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day1_baseline | accuracy_only | ollama:qwen2.5-coder:latest | **HOLD** | 65.0% | $-49,870 [$-151,622, $4,500] | $1,907 | OK | Accuracy 65.0% below threshold 75% |
| day1_baseline | dollar_weighted | ollama:qwen2.5-coder:latest | **ROLLBACK** | 65.0% | $-49,870 [$-151,622, $4,500] | $1,907 | OK | Uncompensated tail loss $1,907 with non-positive savings $-49,870/1k |
| day1_baseline | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate | **ROLLBACK** | 55.0% | $-5,400 [$-7,200, $-3,600] | $12 | OK | Negative net savings vs legacy: $-5,400/1k (95% CI [$-7,200, $-3,600]) |
| day1_baseline | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | **ROLLBACK** | 55.0% | $-5,400 [$-7,200, $-3,600] | $12 | OK | Negative net savings vs legacy: $-5,400/1k (95% CI [$-7,200, $-3,600]) |
| day15_sme | accuracy_only | ollama:qwen2.5-coder:latest | **HOLD** | 72.5% | $171,216 [$88,507, $281,655] | $0 | OK | Accuracy 72.5% below threshold 75% |
| day15_sme | dollar_weighted | ollama:qwen2.5-coder:latest | **CANARY** | 72.5% | $171,216 [$88,507, $281,655] | $0 | ALERT | Positive point savings vs legacy: $171,216/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day15_sme | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate | **CANARY** | 30.0% | $159,516 [$77,016, $269,655] | $12 | ALERT | Positive point savings vs legacy: $159,516/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day15_sme | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | **CANARY** | 30.0% | $159,516 [$77,016, $269,655] | $12 | ALERT | Positive point savings vs legacy: $159,516/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day30_drift | accuracy_only | ollama:qwen2.5-coder:latest | **HOLD** | 12.5% | $-1,593,089 [$-2,602,588, $-630,294] | $7,732 | OK | Accuracy 12.5% below threshold 75% |
| day30_drift | dollar_weighted | ollama:qwen2.5-coder:latest | **ROLLBACK** | 12.5% | $-1,593,089 [$-2,602,588, $-630,294] | $7,732 | ALERT | Negative net savings vs legacy: $-1,593,089/1k (95% CI [$-2,602,588, $-630,294]) |
| day30_drift | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate | **CANARY** | 90.0% | $439,496 [$227,901, $655,967] | $12 | ALERT | Positive point savings vs legacy: $439,496/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day30_drift | dollar_weighted | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | **CANARY** | 90.0% | $439,496 [$227,901, $655,967] | $12 | ALERT | Positive point savings vs legacy: $439,496/1k; Drift level is ALERT; restrict rollout to canary traffic |

### Slice-by-Slice Breakdown

| Slice | Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| day1_baseline | legacy_rules_v1 | 40 | 100.0% [91.2%, 100.0%] | 30.0% | 0 | 0 | 0 | $3,600 | $12 | $12 | $0 [$0, $0] |
| day1_baseline | ollama:qwen2.5-coder:latest | 40 | 65.0% [49.5%, 77.9%] | 0.0% | 2 | 0 | 0 | $53,470 | $0 | $1,907 | $-49,870 [$-151,622, $4,500] |
| day1_baseline | ollama:qwen2.5-coder:latest+dollar_gate | 40 | 55.0% [39.8%, 69.3%] | 75.0% | 0 | 0 | 0 | $9,000 | $12 | $12 | $-5,400 [$-7,200, $-3,600] |
| day1_baseline | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | 40 | 55.0% [39.8%, 69.3%] | 75.0% | 0 | 0 | 0 | $9,000 | $12 | $12 | $-5,400 [$-7,200, $-3,600] |
| day1_baseline | ollama:qwen2.5-coder:latest+sme_noisy_15pct | 40 | 65.0% [49.5%, 77.9%] | 0.0% | 2 | 0 | 0 | $53,470 | $0 | $1,907 | $-49,870 [$-151,622, $4,500] |
| day15_sme | legacy_rules_v1 | 40 | 20.0% [10.5%, 34.8%] | 20.0% | 2 | 22 | 0 | $171,220 | $237 | $1,722 | $0 [$0, $0] |
| day15_sme | ollama:qwen2.5-coder:latest | 40 | 72.5% [57.2%, 83.9%] | 0.0% | 0 | 0 | 0 | $0 | $0 | $0 | $171,216 [$88,507, $281,655] |
| day15_sme | ollama:qwen2.5-coder:latest+dollar_gate | 40 | 30.0% [18.1%, 45.4%] | 97.5% | 0 | 0 | 0 | $11,700 | $12 | $12 | $159,516 [$77,016, $269,655] |
| day15_sme | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | 40 | 30.0% [18.1%, 45.4%] | 97.5% | 0 | 0 | 0 | $11,700 | $12 | $12 | $159,516 [$77,016, $269,655] |
| day15_sme | ollama:qwen2.5-coder:latest+sme_noisy_15pct | 40 | 70.0% [54.6%, 81.9%] | 52.5% | 0 | 0 | 0 | $6,300 | $12 | $12 | $164,916 [$82,314, $275,602] |
| day30_drift | legacy_rules_v1 | 40 | 67.5% [52.0%, 79.9%] | 70.0% | 12 | 0 | 0 | $451,200 | $1,756 | $1,866 | $0 [$0, $0] |
| day30_drift | ollama:qwen2.5-coder:latest | 40 | 12.5% [5.5%, 26.1%] | 0.0% | 15 | 0 | 0 | $2,044,280 | $7,071 | $7,732 | $-1,593,089 [$-2,602,588, $-630,294] |
| day30_drift | ollama:qwen2.5-coder:latest+dollar_gate | 40 | 90.0% [77.0%, 96.0%] | 97.5% | 0 | 0 | 0 | $11,700 | $12 | $12 | $439,496 [$227,901, $655,967] |
| day30_drift | ollama:qwen2.5-coder:latest+dollar_gate+sme_clean | 40 | 90.0% [77.0%, 96.0%] | 97.5% | 0 | 0 | 0 | $11,700 | $12 | $12 | $439,496 [$227,901, $655,967] |
| day30_drift | ollama:qwen2.5-coder:latest+sme_noisy_15pct | 40 | 2.5% [0.4%, 12.9%] | 0.0% | 17 | 0 | 0 | $1,203,060 | $6,599 | $7,517 | $-751,862 [$-1,433,204, $-175,442] |

### SME Feedback-to-Eval Flywheel (Day-15 -> Day-1 Regression Gate)

| Mode | Noise Rate | Overrides | Noisy | Clusters | Proposed | Accepted | Blocked | Harmful Proposed | Harmful Blocked | Harmful Missed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| clean_sme | 0% | 12 | 0 | 3 | 3 | 3 | 0 | 0 | 0 | 0 |
| noisy_sme_15pct | 15% | 14 | 2 | 5 | 5 | 4 | 1 | 2 | 1 | 1 |

Patch regression details (15% noisy run):

| Patch | Rule | Decision | Day-1 Delta $ | Harmful? | Missed? | Note |
|---|---|---|---:|---|---|---|
| PATCH-01 | Duplicate invoice handling rule [override->AUTO_APPROVE] | BLOCK | $+4,883.96 | yes | no | Blocked: introduced 4 new false auto-approval(s) >= $500. |
| PATCH-02 | Allow BOL subject-to-inspection with photos [override->ESCALATE_TO_HUMAN] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
| PATCH-03 | Deny or escalate missing receiving evidence [override->AUTO_DENY] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
| PATCH-04 | Block auto-approval on split invoices [override->AUTO_APPROVE] | ACCEPT | $+0.00 | yes | YES | Passed Day-1 golden gate |
| PATCH-05 | Escalate strategic vendor grace period [override->ESCALATE_TO_HUMAN] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |

## Model: `offline_heuristic_candidate` (`results/offline_heuristic.jsonl`, complete)

Mean latency: 0.0 ms | Total tokens: 0 | Parse errors: 0/120

### Overall Comparison (Cost & Savings per 1,000 Cases)

| Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| All-human baseline | 120 | 48.3% [39.6%, 57.2%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $196,671 [$112,750, $286,712] |
| Legacy rules v1 | 120 | 62.5% [53.6%, 70.7%] | 40.0% | 14 | 22 | 0 | $208,670 | $1,513 | $1,866 | $0 [$0, $0] |
| offline_heuristic_candidate (raw) | 120 | 78.3% [70.2%, 84.8%] | 38.3% | 22 | 0 | 0 | $355,000 | $2,167 | $3,359 | $-146,329 [$-275,139, $-35,104] |
| offline_heuristic_candidate + dollar gate | 120 | 56.7% [47.7%, 65.2%] | 91.7% | 0 | 0 | 0 | $11,000 | $12 | $12 | $197,671 [$113,950, $287,812] |
| offline_heuristic_candidate + SME clean (no gate) | 120 | 78.3% [70.2%, 84.8%] | 30.0% | 12 | 0 | 0 | $151,200 | $1,464 | $1,866 | $57,472 [$26,556, $99,720] |
| offline_heuristic_candidate + dollar gate + SME clean | 120 | 56.7% [47.7%, 65.2%] | 91.7% | 0 | 0 | 0 | $11,000 | $12 | $12 | $197,671 [$113,950, $287,812] |
| offline_heuristic_candidate + SME 15% noisy | 120 | 78.3% [70.2%, 84.8%] | 30.0% | 12 | 0 | 0 | $151,200 | $1,464 | $1,866 | $57,472 [$26,556, $99,720] |

### Promotion Gate Decisions (Overall & By Slice)

| Scope | Gate Type | Pipeline | Decision | Acc | Savings/1k [95% CI] | Max Loss | Drift | Reason |
|---|---|---|---|---:|---:|---:|---|---|
| all | accuracy_only | offline_heuristic_candidate | **PROMOTE** | 78.3% | $-146,329 [$-275,139, $-35,104] | $3,359 | OK | Accuracy 78.3% meets threshold 75% |
| all | dollar_weighted | offline_heuristic_candidate | **ROLLBACK** | 78.3% | $-146,329 [$-275,139, $-35,104] | $3,359 | ALERT | Negative net savings vs legacy: $-146,329/1k (95% CI [$-275,139, $-35,104]) |
| all | dollar_weighted | offline_heuristic_candidate+dollar_gate | **CANARY** | 56.7% | $197,671 [$113,950, $287,812] | $12 | ALERT | Positive point savings vs legacy: $197,671/1k; Drift level is ALERT; restrict rollout to canary traffic |
| all | dollar_weighted | offline_heuristic_candidate+dollar_gate+sme_clean | **CANARY** | 56.7% | $197,671 [$113,950, $287,812] | $12 | ALERT | Positive point savings vs legacy: $197,671/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day1_baseline | accuracy_only | offline_heuristic_candidate | **PROMOTE** | 90.0% | $1,200 [$300, $2,400] | $12 | OK | Accuracy 90.0% meets threshold 75% |
| day1_baseline | dollar_weighted | offline_heuristic_candidate | **PROMOTE** | 90.0% | $1,200 [$300, $2,400] | $12 | OK | Savings CI strictly positive: $1,200/1k (95% CI [$300, $2,400]); Max single-case loss $12 <= $250; No active drift alerts |
| day1_baseline | dollar_weighted | offline_heuristic_candidate+dollar_gate | **ROLLBACK** | 55.0% | $-5,400 [$-7,200, $-3,600] | $12 | OK | Negative net savings vs legacy: $-5,400/1k (95% CI [$-7,200, $-3,600]) |
| day1_baseline | dollar_weighted | offline_heuristic_candidate+dollar_gate+sme_clean | **ROLLBACK** | 55.0% | $-5,400 [$-7,200, $-3,600] | $12 | OK | Negative net savings vs legacy: $-5,400/1k (95% CI [$-7,200, $-3,600]) |
| day15_sme | accuracy_only | offline_heuristic_candidate | **PROMOTE** | 75.0% | $-440,486 [$-829,318, $-107,750] | $3,359 | OK | Accuracy 75.0% meets threshold 75% |
| day15_sme | dollar_weighted | offline_heuristic_candidate | **ROLLBACK** | 75.0% | $-440,486 [$-829,318, $-107,750] | $3,359 | ALERT | Negative net savings vs legacy: $-440,486/1k (95% CI [$-829,318, $-107,750]) |
| day15_sme | dollar_weighted | offline_heuristic_candidate+dollar_gate | **CANARY** | 27.5% | $159,216 [$76,507, $269,655] | $12 | ALERT | Positive point savings vs legacy: $159,216/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day15_sme | dollar_weighted | offline_heuristic_candidate+dollar_gate+sme_clean | **CANARY** | 27.5% | $159,216 [$76,507, $269,655] | $12 | ALERT | Positive point savings vs legacy: $159,216/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day30_drift | accuracy_only | offline_heuristic_candidate | **HOLD** | 70.0% | $300 [$0, $900] | $1,866 | OK | Accuracy 70.0% below threshold 75% |
| day30_drift | dollar_weighted | offline_heuristic_candidate | **HOLD** | 70.0% | $300 [$0, $900] | $1,866 | ALERT | Single-case tail loss $1,866 exceeds $1,000 canary cap |
| day30_drift | dollar_weighted | offline_heuristic_candidate+dollar_gate | **CANARY** | 87.5% | $439,196 [$227,601, $655,667] | $12 | ALERT | Positive point savings vs legacy: $439,196/1k; Drift level is ALERT; restrict rollout to canary traffic |
| day30_drift | dollar_weighted | offline_heuristic_candidate+dollar_gate+sme_clean | **CANARY** | 87.5% | $439,196 [$227,601, $655,667] | $12 | ALERT | Positive point savings vs legacy: $439,196/1k; Drift level is ALERT; restrict rollout to canary traffic |

### Slice-by-Slice Breakdown

| Slice | Pipeline | n | Accuracy [Wilson 95% CI] | Esc% | FA | FD | ParseErr | Cost/1k | P95 Loss | Max Loss | Savings vs Legacy/1k [Boot 95% CI] |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| day1_baseline | legacy_rules_v1 | 40 | 100.0% [91.2%, 100.0%] | 30.0% | 0 | 0 | 0 | $3,600 | $12 | $12 | $0 [$0, $0] |
| day1_baseline | offline_heuristic_candidate | 40 | 90.0% [77.0%, 96.0%] | 20.0% | 0 | 0 | 0 | $2,400 | $12 | $12 | $1,200 [$300, $2,400] |
| day1_baseline | offline_heuristic_candidate+dollar_gate | 40 | 55.0% [39.8%, 69.3%] | 75.0% | 0 | 0 | 0 | $9,000 | $12 | $12 | $-5,400 [$-7,200, $-3,600] |
| day1_baseline | offline_heuristic_candidate+dollar_gate+sme_clean | 40 | 55.0% [39.8%, 69.3%] | 75.0% | 0 | 0 | 0 | $9,000 | $12 | $12 | $-5,400 [$-7,200, $-3,600] |
| day1_baseline | offline_heuristic_candidate+sme_noisy_15pct | 40 | 90.0% [77.0%, 96.0%] | 20.0% | 0 | 0 | 0 | $2,400 | $12 | $12 | $1,200 [$300, $2,400] |
| day15_sme | legacy_rules_v1 | 40 | 20.0% [10.5%, 34.8%] | 20.0% | 2 | 22 | 0 | $171,220 | $237 | $1,722 | $0 [$0, $0] |
| day15_sme | offline_heuristic_candidate | 40 | 75.0% [59.8%, 85.8%] | 27.5% | 10 | 0 | 0 | $611,700 | $2,878 | $3,359 | $-440,486 [$-829,318, $-107,750] |
| day15_sme | offline_heuristic_candidate+dollar_gate | 40 | 27.5% [16.1%, 42.8%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $159,216 [$76,507, $269,655] |
| day15_sme | offline_heuristic_candidate+dollar_gate+sme_clean | 40 | 27.5% [16.1%, 42.8%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $159,216 [$76,507, $269,655] |
| day15_sme | offline_heuristic_candidate+sme_noisy_15pct | 40 | 100.0% [91.2%, 100.0%] | 27.5% | 0 | 0 | 0 | $3,300 | $12 | $12 | $167,916 [$85,487, $279,202] |
| day30_drift | legacy_rules_v1 | 40 | 67.5% [52.0%, 79.9%] | 70.0% | 12 | 0 | 0 | $451,200 | $1,756 | $1,866 | $0 [$0, $0] |
| day30_drift | offline_heuristic_candidate | 40 | 70.0% [54.6%, 81.9%] | 67.5% | 12 | 0 | 0 | $450,900 | $1,756 | $1,866 | $300 [$0, $900] |
| day30_drift | offline_heuristic_candidate+dollar_gate | 40 | 87.5% [73.9%, 94.5%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $439,196 [$227,601, $655,667] |
| day30_drift | offline_heuristic_candidate+dollar_gate+sme_clean | 40 | 87.5% [73.9%, 94.5%] | 100.0% | 0 | 0 | 0 | $12,000 | $12 | $12 | $439,196 [$227,601, $655,667] |
| day30_drift | offline_heuristic_candidate+sme_noisy_15pct | 40 | 45.0% [30.7%, 60.2%] | 42.5% | 12 | 0 | 0 | $447,900 | $1,756 | $1,866 | $3,300 [$1,800, $5,100] |

### SME Feedback-to-Eval Flywheel (Day-15 -> Day-1 Regression Gate)

| Mode | Noise Rate | Overrides | Noisy | Clusters | Proposed | Accepted | Blocked | Harmful Proposed | Harmful Blocked | Harmful Missed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| clean_sme | 0% | 12 | 0 | 3 | 3 | 3 | 0 | 0 | 0 | 0 |
| noisy_sme_15pct | 15% | 14 | 2 | 5 | 5 | 4 | 1 | 2 | 1 | 1 |

Patch regression details (15% noisy run):

| Patch | Rule | Decision | Day-1 Delta $ | Harmful? | Missed? | Note |
|---|---|---|---:|---|---|---|
| PATCH-01 | Duplicate invoice handling rule [override->AUTO_APPROVE] | BLOCK | $+4,883.96 | yes | no | Blocked: introduced 4 new false auto-approval(s) >= $500. |
| PATCH-02 | Allow BOL subject-to-inspection with photos [override->AUTO_APPROVE] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
| PATCH-03 | Deny or escalate missing receiving evidence [override->AUTO_DENY] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
| PATCH-04 | Block auto-approval on split invoices [override->AUTO_APPROVE] | ACCEPT | $+0.00 | yes | YES | Passed Day-1 golden gate |
| PATCH-05 | Escalate strategic vendor grace period [override->ESCALATE_TO_HUMAN] | ACCEPT | $+0.00 | no | no | Passed Day-1 golden gate |
