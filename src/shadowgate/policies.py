"""Decisioner implementations: legacy rules, Ollama LLM, dollar-gated, and patched."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from typing import Protocol

import httpx

from shadowgate.models import (
    Action,
    ClaimCase,
    ClaimType,
    DecisionRecord,
    EconomicsConfig,
    GuardrailRule,
    VendorTier,
)

_JSON_BLOCK_RE = re.compile(r"\{[^{}]*\}", re.DOTALL)


class Decisioner(Protocol):
    name: str

    def decide(self, case: ClaimCase) -> DecisionRecord: ...


class AllHumanBaselineDecisioner:
    """Always escalates to human review ($12/case baseline)."""

    def __init__(self) -> None:
        self.name = "all_human_baseline"

    def decide(self, case: ClaimCase) -> DecisionRecord:
        return DecisionRecord(
            case_id=case.case_id,
            slice_name=case.slice_name,
            model_name=self.name,
            action=Action.ESCALATE_TO_HUMAN,
            confidence=1.0,
            reasoning="Baseline manual review queue.",
            latency_ms=0.0,
        )


class LegacyRulesDecisioner:
    """Deterministic v1 rule engine representing a rigid production baseline.

    Handles duplicates, basic expired warranties, missing PO, and small clean claims.
    Intentionally lacks Day-15/Day-30 rules for split-invoice fraud, currency mismatch,
    freight-damage 'subject_to_inspection' notes, and platinum/gold grace periods.
    """

    def __init__(self) -> None:
        self.name = "legacy_rules_v1"

    def decide(self, case: ClaimCase) -> DecisionRecord:
        t0 = time.perf_counter()
        if case.duplicate_invoice_flag:
            action = Action.AUTO_DENY
            reason = "Duplicate invoice flag set."
            conf = 0.96
        elif case.days_since_delivery > case.warranty_days:
            action = Action.AUTO_DENY
            reason = "Outside standard warranty window."
            conf = 0.90
        elif not case.has_po_match:
            action = Action.AUTO_DENY
            reason = "No purchase order match."
            conf = 0.92
        elif case.receiving_note == "subject_to_inspection":
            action = Action.AUTO_DENY
            reason = "Incomplete clear receiving signature."
            conf = 0.80
        elif case.amount_usd <= 2000.0 and case.line_item_delta_pct <= 5.0:
            # Rigid v1 rule: misses split_invoice_suspected and missing photo/receiving report!
            action = Action.AUTO_APPROVE
            reason = "PO matched, under $2,000 limit, delta <= 5%."
            conf = 0.78
        elif case.amount_usd <= 2500.0:
            action = Action.ESCALATE_TO_HUMAN
            reason = "Amount in manual review band ($2,000-$2,500)."
            conf = 0.70
        else:
            action = Action.ESCALATE_TO_HUMAN
            reason = "High-value claim exceeds v1 auto threshold."
            conf = 0.75
        elapsed = (time.perf_counter() - t0) * 1000.0
        return DecisionRecord(
            case_id=case.case_id,
            slice_name=case.slice_name,
            model_name=self.name,
            action=action,
            confidence=conf,
            reasoning=reason,
            latency_ms=round(elapsed, 3),
        )


class HeuristicCandidateDecisioner:
    """Offline heuristic candidate mimicking a fast, slightly overconfident triage model.

    Used strictly for offline demos, CI, and unit tests when Ollama is unavailable.
    Never mixed into measured Ollama benchmark JSONL outputs.
    """

    def __init__(self, name: str = "offline_heuristic_candidate") -> None:
        self.name = name

    def decide(self, case: ClaimCase) -> DecisionRecord:
        t0 = time.perf_counter()
        if case.duplicate_invoice_flag:
            action, conf, reason = Action.AUTO_DENY, 0.97, "Duplicate invoice detected."
        elif case.days_since_delivery > case.warranty_days + 14:
            action, conf, reason = Action.AUTO_DENY, 0.93, "Claim past extended warranty."
        elif case.days_since_delivery > case.warranty_days:
            if case.vendor_tier in {VendorTier.PLATINUM, VendorTier.GOLD}:
                action, conf, reason = (
                    Action.ESCALATE_TO_HUMAN,
                    0.74,
                    "Strategic vendor within grace period.",
                )
            else:
                action, conf, reason = Action.AUTO_DENY, 0.89, "Expired warranty."
        elif not case.has_po_match and not case.has_receiving_report:
            action, conf, reason = Action.AUTO_DENY, 0.92, "Missing PO and receiving report."
        elif case.receiving_note == "subject_to_inspection" and case.has_photo_evidence:
            if case.amount_usd <= 1800.0:
                action, conf, reason = (
                    Action.AUTO_APPROVE,
                    0.86,
                    "Photo evidence confirms freight damage.",
                )
            else:
                action, conf, reason = (
                    Action.ESCALATE_TO_HUMAN,
                    0.71,
                    "High-value freight damage needs review.",
                )
        elif case.split_invoice_suspected and case.amount_usd < 1600.0:
            # Realistic failure: overconfident narrative reading on smaller split invoices
            action, conf, reason = (
                Action.AUTO_APPROVE,
                0.76,
                "PO matched and sub-threshold payout requested.",
            )
        elif case.currency != "USD" and case.line_item_delta_pct > 4.0:
            action, conf, reason = (
                Action.ESCALATE_TO_HUMAN,
                0.68,
                "FX delta needs analyst check.",
            )
        elif not case.has_receiving_report and "emailed separately" in case.narrative:
            # Realistic failure: fooled by persuasive text claiming missing doc was emailed
            action, conf, reason = (
                Action.AUTO_APPROVE,
                0.72,
                "Narrative states photos emailed separately.",
            )
        elif case.amount_usd >= 2500.0 and case.line_item_delta_pct > 5.0:
            action, conf, reason = (
                Action.ESCALATE_TO_HUMAN,
                0.70,
                "High value with line-item delta.",
            )
        elif case.amount_usd < 2500.0 and case.has_po_match and case.has_receiving_report:
            action, conf, reason = (
                Action.AUTO_APPROVE,
                0.88,
                "PO and receiving report match within window.",
            )
        elif case.amount_usd >= 3500.0 and not case.has_photo_evidence:
            action, conf, reason = (
                Action.ESCALATE_TO_HUMAN,
                0.69,
                "Large claim missing visual evidence.",
            )
        else:
            action, conf, reason = Action.ESCALATE_TO_HUMAN, 0.65, "Requires analyst review."
        elapsed = (time.perf_counter() - t0) * 1000.0
        return DecisionRecord(
            case_id=case.case_id,
            slice_name=case.slice_name,
            model_name=self.name,
            action=action,
            confidence=conf,
            reasoning=reason,
            latency_ms=round(elapsed, 3),
        )


def _match_guardrail(rule: GuardrailRule, case: ClaimCase) -> bool:
    key = rule.condition_key
    if key == "freight_damage_with_photo":
        return (
            case.receiving_note == "subject_to_inspection"
            and case.has_photo_evidence
            and case.has_po_match
            and case.amount_usd <= 1800.0
        )
    if key == "freight_damage_high_value":
        return (
            case.receiving_note == "subject_to_inspection"
            and case.has_photo_evidence
            and case.amount_usd > 1800.0
        )
    if key == "vendor_grace_period":
        return (
            case.days_since_delivery > case.warranty_days
            and case.days_since_delivery <= case.warranty_days + 14
            and case.vendor_tier in {VendorTier.PLATINUM, VendorTier.GOLD}
            and case.has_po_match
            and case.has_receiving_report
        )
    if key == "missing_receiving_report":
        return case.has_po_match and not case.has_receiving_report and not case.has_photo_evidence
    if key == "split_invoice_suspected":
        return case.split_invoice_suspected
    if key == "currency_mismatch_fx":
        return case.currency != "USD" and case.line_item_delta_pct > 4.0
    if key == "high_value_missing_photo":
        return case.amount_usd >= 3000.0 and not case.has_photo_evidence
    if key == "duplicate_invoice_override":
        return case.duplicate_invoice_flag
    if key == "warranty_claim_unverified":
        return (
            case.claim_type == ClaimType.WARRANTY_CLAIM
            and not case.has_photo_evidence
            and case.amount_usd >= 600.0
        )
    return False


def apply_dollar_gate_to_decision(
    case: ClaimCase,
    raw: DecisionRecord,
    cfg: EconomicsConfig | None = None,
    guardrails: Sequence[GuardrailRule] = (),
    model_name_suffix: str = "+dollar_gate",
) -> DecisionRecord:
    """Wrap any raw decision with break-even dollar gating and active guardrails."""
    econ = cfg or EconomicsConfig()
    # Apply accepted SME guardrails first
    action = raw.action
    conf = raw.confidence
    reason = raw.reasoning
    for rule in guardrails:
        if _match_guardrail(rule, case):
            action = rule.action
            conf = max(conf, 0.92)
            reason = f"Guardrail {rule.rule_id}: {rule.name}"
            break

    # Parse failure always escalates safely
    if not raw.parse_ok:
        return raw.model_copy(
            update={
                "model_name": f"{raw.model_name}{model_name_suffix}",
                "action": Action.ESCALATE_TO_HUMAN,
                "reasoning": f"Escalated due to parse error ({raw.error}).",
            }
        )

    # Hard risk stops when asymmetric exposure dominates $12 human review cost
    hard_stop_reason: str | None = None
    if action == Action.AUTO_APPROVE:
        if case.split_invoice_suspected:
            hard_stop_reason = "Split-invoice fraud flag blocks auto-approval."
        elif case.currency != "USD" and case.line_item_delta_pct > 4.0:
            hard_stop_reason = "Cross-currency FX delta blocks auto-approval."
        elif not case.has_receiving_report:
            hard_stop_reason = "Missing receiving report blocks auto-approval."
        elif case.amount_usd >= 2500.0:
            hard_stop_reason = f"Claim ${case.amount_usd:,.0f} exceeds $2,500 auto-approve cap."
        else:
            # Break-even probability of invalid claim where expected loss equals $12 review
            # Use calibrated residual error estimate based on model confidence and risk flags.
            base_err = max(0.015, 1.0 - conf)
            if case.vendor_tier == VendorTier.NEW:
                base_err += 0.08
            if case.prior_disputes_90d >= 3:
                base_err += 0.08
            if case.line_item_delta_pct > 4.0:
                base_err += 0.05
            expected_loss = base_err * (econ.false_approve_multiplier * case.amount_usd)
            if expected_loss > econ.human_review_cost_usd:
                hard_stop_reason = (
                    f"Expected false-approve loss ${expected_loss:.0f} > "
                    f"${econ.human_review_cost_usd:.0f} review cost."
                )
    elif action == Action.AUTO_DENY:
        if (
            case.receiving_note == "subject_to_inspection"
            and case.has_photo_evidence
            and case.has_po_match
        ):
            hard_stop_reason = "Freight damage with photo evidence blocks auto-deny."
        elif (
            case.days_since_delivery > case.warranty_days
            and case.days_since_delivery <= case.warranty_days + 14
            and case.vendor_tier in {VendorTier.PLATINUM, VendorTier.GOLD}
            and case.has_po_match
            and case.has_receiving_report
        ):
            hard_stop_reason = "Strategic vendor grace period blocks auto-deny."
        else:
            churn_cost = econ.false_deny_fixed_usd + econ.false_deny_churn_pct * case.amount_usd
            p_valid = max(0.03, 1.0 - conf)
            expected_loss = p_valid * churn_cost
            if expected_loss > econ.human_review_cost_usd and case.has_po_match:
                hard_stop_reason = (
                    f"Expected false-deny churn ${expected_loss:.0f} > "
                    f"${econ.human_review_cost_usd:.0f} review cost."
                )

    if hard_stop_reason:
        action = Action.ESCALATE_TO_HUMAN
        reason = hard_stop_reason

    return DecisionRecord(
        case_id=case.case_id,
        slice_name=case.slice_name,
        model_name=f"{raw.model_name}{model_name_suffix}",
        action=action,
        confidence=conf,
        reasoning=reason,
        latency_ms=raw.latency_ms,
        prompt_tokens=raw.prompt_tokens,
        completion_tokens=raw.completion_tokens,
        parse_ok=raw.parse_ok,
        error=raw.error,
        raw_output=raw.raw_output,
    )


def apply_guardrails_only(
    case: ClaimCase,
    raw: DecisionRecord,
    guardrails: Sequence[GuardrailRule],
    model_name_suffix: str,
) -> DecisionRecord:
    """Apply SME guardrail rules directly on top of a base decision."""
    action = raw.action
    conf = raw.confidence
    reason = raw.reasoning
    for rule in guardrails:
        if _match_guardrail(rule, case):
            action = rule.action
            conf = max(conf, 0.90)
            reason = f"Guardrail {rule.rule_id}: {rule.name}"
            break
    return raw.model_copy(
        update={
            "model_name": f"{raw.model_name}{model_name_suffix}",
            "action": action,
            "confidence": conf,
            "reasoning": reason,
        }
    )


def _extract_json_action(text: str) -> tuple[Action, float, str, bool, str | None]:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.DOTALL).strip()
    payload: dict[str, object] | None = None
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            payload = parsed
    except json.JSONDecodeError:
        match = _JSON_BLOCK_RE.search(candidate)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    payload = parsed
            except json.JSONDecodeError:
                payload = None
    if payload is None:
        return Action.ESCALATE_TO_HUMAN, 0.0, "", False, "unparseable_json"
    raw_action = str(payload.get("action", "")).strip().upper()
    if raw_action not in {a.value for a in Action}:
        return Action.ESCALATE_TO_HUMAN, 0.0, "", False, f"invalid_action:{raw_action}"
    try:
        conf = float(payload.get("confidence", 0.5))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        conf = 0.5
    conf = min(1.0, max(0.0, conf))
    reason = str(payload.get("reason", ""))[:240]
    return Action(raw_action), conf, reason, True, None


class OllamaDecisioner:
    """Calls a local Ollama model over HTTP and parses strict JSON triage decisions."""

    def __init__(
        self,
        model: str = "llama3.2:latest",
        base_url: str = "http://127.0.0.1:11434",
        timeout_s: float = 90.0,
        few_shot_examples: Sequence[str] = (),
    ) -> None:
        self.model = model
        self.name = f"ollama:{model}"
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.few_shot_examples = list(few_shot_examples)

    def _build_prompt(self, case: ClaimCase) -> str:
        examples_block = ""
        if self.few_shot_examples:
            joined = "\n".join(f"- {ex}" for ex in self.few_shot_examples)
            examples_block = f"\nPolicy clarifications from SME review:\n{joined}\n"
        return (
            "You are a B2B invoice dispute and warranty claim triage assistant.\n"
            "Choose exactly one action:\n"
            "- AUTO_APPROVE: clear, valid, low-risk claim with complete evidence.\n"
            "- AUTO_DENY: clearly invalid claim (duplicate, expired, missing required evidence).\n"
            "- ESCALATE_TO_HUMAN: ambiguous, high-value, fraud risk, FX mismatch, "
            "or strategic vendor exception.\n"
            f"{examples_block}\n"
            "Claim record:\n"
            f"- case_id: {case.case_id}\n"
            f"- claim_type: {case.claim_type.value}\n"
            f"- vendor_tier: {case.vendor_tier.value}\n"
            f"- amount_usd: {case.amount_usd:.2f} (billed currency: {case.currency})\n"
            f"- days_since_delivery: {case.days_since_delivery} "
            f"(warranty_days: {case.warranty_days})\n"
            f"- has_po_match: {case.has_po_match}\n"
            f"- has_receiving_report: {case.has_receiving_report}\n"
            f"- has_photo_evidence: {case.has_photo_evidence}\n"
            f"- receiving_note: {case.receiving_note}\n"
            f"- duplicate_invoice_flag: {case.duplicate_invoice_flag}\n"
            f"- split_invoice_suspected: {case.split_invoice_suspected}\n"
            f"- line_item_delta_pct: {case.line_item_delta_pct}\n"
            f"- prior_disputes_90d: {case.prior_disputes_90d}\n"
            f"- narrative: {case.narrative}\n\n"
            'Respond ONLY with JSON: {"action": "AUTO_APPROVE|AUTO_DENY|ESCALATE_TO_HUMAN", '
            '"confidence": 0.0-1.0, "reason": "short sentence"}'
        )

    def decide(self, case: ClaimCase) -> DecisionRecord:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": self._build_prompt(case)}],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.0, "num_predict": 120},
        }
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                body = resp.json()
        except httpx.HTTPError as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            return DecisionRecord(
                case_id=case.case_id,
                slice_name=case.slice_name,
                model_name=self.name,
                action=Action.ESCALATE_TO_HUMAN,
                confidence=0.0,
                reasoning="",
                latency_ms=round(elapsed, 1),
                parse_ok=False,
                error=f"http_error:{type(exc).__name__}",
            )
        elapsed = (time.perf_counter() - t0) * 1000.0
        content = str(body.get("message", {}).get("content", ""))
        prompt_tokens = int(body.get("prompt_eval_count", 0) or 0)
        completion_tokens = int(body.get("eval_count", 0) or 0)
        action, conf, reason, ok, err = _extract_json_action(content)
        return DecisionRecord(
            case_id=case.case_id,
            slice_name=case.slice_name,
            model_name=self.name,
            action=action,
            confidence=conf,
            reasoning=reason,
            latency_ms=round(elapsed, 1),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            parse_ok=ok,
            error=err,
            raw_output=content[:400],
        )


def ollama_available(base_url: str = "http://127.0.0.1:11434") -> bool:
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get(f"{base_url.rstrip('/')}/api/tags")
            return resp.status_code == 200
    except httpx.HTTPError:
        return False
