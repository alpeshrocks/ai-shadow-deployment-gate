"""Pydantic schemas for cases, decisions, economics, drift, and SME flywheel."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Action(StrEnum):
    AUTO_APPROVE = "AUTO_APPROVE"
    AUTO_DENY = "AUTO_DENY"
    ESCALATE_TO_HUMAN = "ESCALATE_TO_HUMAN"


class SliceName(StrEnum):
    DAY1_BASELINE = "day1_baseline"
    DAY15_SME = "day15_sme"
    DAY30_DRIFT = "day30_drift"


class ClaimType(StrEnum):
    INVOICE_DISPUTE = "invoice_dispute"
    WARRANTY_CLAIM = "warranty_claim"


class VendorTier(StrEnum):
    PLATINUM = "platinum"
    GOLD = "gold"
    STANDARD = "standard"
    NEW = "new"


class FailureCategory(StrEnum):
    NONE = "none"
    MISSING_EVIDENCE = "missing_evidence"
    DUPLICATE_INVOICE = "duplicate_invoice"
    EXPIRED_WARRANTY = "expired_warranty"
    POLICY_EXCEPTION = "policy_exception"
    HIGH_VALUE_ANOMALY = "high_value_anomaly"
    FREIGHT_DAMAGE_MISMATCH = "freight_damage_mismatch"
    VENDOR_TIER_OVERRIDE = "vendor_tier_override"
    SPLIT_INVOICE_FRAUD = "split_invoice_fraud"
    CURRENCY_MISMATCH = "currency_mismatch"


class GateStatus(StrEnum):
    PROMOTE = "PROMOTE"
    CANARY = "CANARY"
    HOLD = "HOLD"
    ROLLBACK = "ROLLBACK"


class DriftLevel(StrEnum):
    OK = "OK"
    WARN = "WARN"
    ALERT = "ALERT"


class ClaimCase(BaseModel):
    case_id: str
    slice_name: SliceName
    created_day: int = Field(ge=1)
    claim_type: ClaimType
    vendor_id: str
    vendor_tier: VendorTier
    amount_usd: float = Field(ge=1.0)
    currency: str = "USD"
    days_since_delivery: int = Field(ge=0)
    warranty_days: int = Field(ge=1)
    has_po_match: bool
    has_receiving_report: bool
    has_photo_evidence: bool
    prior_disputes_90d: int = Field(ge=0)
    duplicate_invoice_flag: bool
    split_invoice_suspected: bool = False
    line_item_delta_pct: float = Field(ge=0.0)
    receiving_note: str = "clear"
    policy_version: str = "v1"
    narrative: str
    ground_truth: Action
    true_valid_claim: bool
    failure_category: FailureCategory = FailureCategory.NONE


class DecisionRecord(BaseModel):
    case_id: str
    slice_name: SliceName
    model_name: str
    action: Action
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = ""
    latency_ms: float = Field(ge=0.0, default=0.0)
    prompt_tokens: int = Field(ge=0, default=0)
    completion_tokens: int = Field(ge=0, default=0)
    parse_ok: bool = True
    error: str | None = None
    raw_output: str = ""


class EconomicsConfig(BaseModel):
    human_review_cost_usd: float = 12.0
    false_approve_multiplier: float = 1.0
    false_deny_fixed_usd: float = 45.0
    false_deny_churn_pct: float = 0.08
    max_single_loss_for_promote_usd: float = 250.0
    max_single_loss_for_canary_usd: float = 1000.0
    min_accuracy_gate: float = 0.75
    max_parse_error_rate: float = 0.05


class ConfidenceInterval(BaseModel):
    point: float
    low: float
    high: float


class Scorecard(BaseModel):
    model_name: str
    slice_name: str
    n_cases: int
    n_correct: int
    accuracy: ConfidenceInterval
    n_escalated: int
    escalation_rate: float
    n_false_approve: int
    n_false_deny: int
    n_parse_error: int
    total_cost_usd: float
    mean_cost_usd: float
    p95_loss_usd: float
    max_loss_usd: float
    savings_vs_human_per_1k: float
    savings_vs_legacy_per_1k: ConfidenceInterval
    mean_latency_ms: float
    total_tokens: int
    confusion_matrix: dict[str, dict[str, int]]
    agreement_with_legacy: dict[str, dict[str, int]]


class DriftReport(BaseModel):
    baseline_slice: str
    current_slice: str
    amount_psi: float
    amount_ks: float
    amount_p90_baseline: float
    amount_p90_current: float
    high_value_share_baseline: float
    high_value_share_current: float
    vendor_tier_tvd: float
    currency_non_usd_delta: float
    split_fraud_rate_current: float
    level: DriftLevel
    alerts: list[str]


class GateDecision(BaseModel):
    gate_type: str
    model_name: str
    slice_name: str
    status: GateStatus
    reasons: list[str]
    accuracy: float
    savings_vs_legacy_per_1k: float
    savings_ci_low: float
    savings_ci_high: float
    max_loss_usd: float
    drift_level: DriftLevel = DriftLevel.OK


class SmeOverride(BaseModel):
    override_id: str
    case_id: str
    slice_name: SliceName
    original_action: Action
    corrected_action: Action
    failure_category: FailureCategory
    reason: str
    is_noisy_edit: bool = False
    operator_id: str = "sme-01"
    timestamp_day: int = 16


class FailureCluster(BaseModel):
    cluster_id: str
    failure_category: FailureCategory
    target_action: Action
    case_ids: list[str]
    override_count: int
    noisy_count: int
    signature: str
    summary: str


class GuardrailRule(BaseModel):
    rule_id: str
    name: str
    failure_category: FailureCategory
    condition_key: str
    action: Action
    rationale: str
    is_harmful: bool = False


class CandidatePatch(BaseModel):
    patch_id: str
    cluster_id: str
    rule: GuardrailRule
    few_shot_example: str
    regression_case_ids: list[str]
    accepted: bool = False
    blocked_reason: str = ""
    day1_delta_cost_usd: float = 0.0
    day1_delta_acc: float = 0.0
    new_high_value_fp: int = 0
    missed_harmful_update: bool = False


class FlywheelRunSummary(BaseModel):
    mode: str
    noise_rate: float
    n_overrides: int
    n_noisy_overrides: int
    n_clusters: int
    n_patches_proposed: int
    n_patches_accepted: int
    n_patches_blocked: int
    n_harmful_proposed: int
    n_harmful_blocked: int
    n_harmful_missed: int
    patches: list[CandidatePatch]
