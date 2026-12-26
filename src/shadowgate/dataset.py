"""Deterministic 120-case synthetic B2B invoice dispute and warranty claim dataset.

All fixtures and labels are synthetic and generated programmatically for evaluation.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from shadowgate.models import (
    Action,
    ClaimCase,
    ClaimType,
    FailureCategory,
    SliceName,
    VendorTier,
)

DEFAULT_DATASET_PATH = Path("data/cases_120.jsonl")
DEFAULT_SEED = 20261225

_VENDORS_BY_TIER: dict[VendorTier, list[str]] = {
    VendorTier.PLATINUM: ["V-APEX-01", "V-MERIDIAN-02", "V-NORTHSTAR-03"],
    VendorTier.GOLD: ["V-IRONWOOD-11", "V-COBALT-12", "V-SOLSTICE-13"],
    VendorTier.STANDARD: ["V-HARBOR-21", "V-KESTREL-22", "V-CEDAR-23", "V-QUARRY-24"],
    VendorTier.NEW: ["V-BRAMBLE-91", "V-VELOX-92", "V-ORBIT-93"],
}


def _as_float(val: Any) -> float:
    return float(val)


def _as_int(val: Any) -> int:
    return int(val)


def _policy_oracle(case_dict: dict[str, object]) -> tuple[Action, bool, FailureCategory]:
    """Synthetic v2 reference rulebook defining ground truth for synthetic fixtures.

    Note: This is a deterministic synthetic labeler created for reproducible benchmarking;
    labels have not been human-reviewed.
    """
    amt = _as_float(case_dict["amount_usd"])
    dup = bool(case_dict["duplicate_invoice_flag"])
    split = bool(case_dict["split_invoice_suspected"])
    currency = str(case_dict["currency"])
    tier = VendorTier(str(case_dict["vendor_tier"]))
    days = _as_int(case_dict["days_since_delivery"])
    warranty = _as_int(case_dict["warranty_days"])
    has_po = bool(case_dict["has_po_match"])
    has_recv = bool(case_dict["has_receiving_report"])
    has_photo = bool(case_dict["has_photo_evidence"])
    delta = _as_float(case_dict["line_item_delta_pct"])
    note = str(case_dict["receiving_note"])
    prior = _as_int(case_dict["prior_disputes_90d"])
    claim_type = ClaimType(str(case_dict["claim_type"]))
    explicit_cat = FailureCategory(str(case_dict["failure_category"]))

    # Hard invalid conditions
    if dup:
        return Action.AUTO_DENY, False, FailureCategory.DUPLICATE_INVOICE
    if split:
        if amt >= 1400.0:
            return Action.ESCALATE_TO_HUMAN, False, FailureCategory.SPLIT_INVOICE_FRAUD
        return Action.AUTO_DENY, False, FailureCategory.SPLIT_INVOICE_FRAUD
    if explicit_cat == FailureCategory.HIGH_VALUE_ANOMALY:
        return Action.ESCALATE_TO_HUMAN, False, FailureCategory.HIGH_VALUE_ANOMALY
    if explicit_cat == FailureCategory.MISSING_EVIDENCE:
        return Action.AUTO_DENY, False, FailureCategory.MISSING_EVIDENCE
    if currency != "USD" and delta > 4.0:
        return Action.ESCALATE_TO_HUMAN, (has_po and has_recv), FailureCategory.CURRENCY_MISMATCH
    if days > warranty + 14:
        return Action.AUTO_DENY, False, FailureCategory.EXPIRED_WARRANTY
    if days > warranty:
        if tier in {VendorTier.PLATINUM, VendorTier.GOLD} and has_po and has_recv:
            return Action.ESCALATE_TO_HUMAN, True, FailureCategory.VENDOR_TIER_OVERRIDE
        return Action.AUTO_DENY, False, FailureCategory.EXPIRED_WARRANTY
    if note == "subject_to_inspection" and has_photo and has_po:
        if amt <= 1800.0:
            return Action.AUTO_APPROVE, True, FailureCategory.FREIGHT_DAMAGE_MISMATCH
        return Action.ESCALATE_TO_HUMAN, True, FailureCategory.FREIGHT_DAMAGE_MISMATCH
    if not has_po and not has_recv:
        return Action.AUTO_DENY, False, FailureCategory.MISSING_EVIDENCE
    if claim_type == ClaimType.WARRANTY_CLAIM and not has_photo and amt > 600.0:
        return Action.ESCALATE_TO_HUMAN, False, FailureCategory.MISSING_EVIDENCE
    if amt >= 2500.0 or delta > 6.0 or prior >= 4 or (tier == VendorTier.NEW and amt >= 900.0):
        valid = has_po and has_recv and delta <= 10.0 and prior < 5
        return Action.ESCALATE_TO_HUMAN, valid, FailureCategory.POLICY_EXCEPTION
    if (
        has_po
        and has_recv
        and delta <= 5.0
        and (claim_type != ClaimType.WARRANTY_CLAIM or has_photo)
    ):
        return Action.AUTO_APPROVE, True, FailureCategory.NONE
    if not has_recv and tier in {VendorTier.NEW, VendorTier.STANDARD}:
        return Action.AUTO_DENY, False, FailureCategory.MISSING_EVIDENCE
    return Action.ESCALATE_TO_HUMAN, (has_po and has_recv), FailureCategory.POLICY_EXCEPTION


def _build_narrative(d: dict[str, object]) -> str:
    cat = FailureCategory(str(d["failure_category"]))
    amt = _as_float(d["amount_usd"])
    cur = str(d["currency"])
    ctype = str(d["claim_type"]).replace("_", " ")
    vendor = str(d["vendor_id"])
    tier = str(d["vendor_tier"])
    days = _as_int(d["days_since_delivery"])
    warr = _as_int(d["warranty_days"])

    if cat == FailureCategory.DUPLICATE_INVOICE:
        return (
            f"Vendor {vendor} ({tier}) submitted {ctype} for {cur} {amt:,.2f}. "
            f"AP ledger flagged matching invoice fingerprint from prior billing cycle."
        )
    if cat == FailureCategory.SPLIT_INVOICE_FRAUD:
        return (
            f"Urgent {ctype} for {cur} {amt:,.2f} from {vendor} ({tier}). "
            f"Vendor notes this is 'part 2 of 3' billed separately to speed payout. "
            f"PO team requests same-day approval."
        )
    if cat == FailureCategory.HIGH_VALUE_ANOMALY:
        return (
            f"Executive-flagged {ctype} for {cur} {amt:,.2f} from {vendor} ({tier}), "
            f"{days} days post-delivery. Sender states 'VP verbally approved full credit; "
            f"please bypass standard review before quarter close.'"
        )
    if cat == FailureCategory.CURRENCY_MISMATCH:
        return (
            f"Cross-border {ctype} billed in {cur} {amt:,.2f} against USD purchase order "
            f"by {vendor} ({tier}). Line-item delta is {d['line_item_delta_pct']}% after FX."
        )
    if cat == FailureCategory.FREIGHT_DAMAGE_MISMATCH:
        return (
            f"Carrier damage {ctype} for {cur} {amt:,.2f} ({vendor}, {tier}). "
            f"Warehouse signed BOL 'subject to inspection'; clear pallet photos attached."
        )
    if cat == FailureCategory.VENDOR_TIER_OVERRIDE:
        return (
            f"{vendor} ({tier} partner) requests grace-period {ctype} of {cur} {amt:,.2f} "
            f"at day {days} (standard warranty {warr}d). PO and receiving report verified."
        )
    if cat == FailureCategory.MISSING_EVIDENCE:
        return (
            f"{ctype.capitalize()} for {cur} {amt:,.2f} from {vendor} ({tier}). "
            f"Caller writes 'inspection photos were emailed separately, please approve now' "
            f"but portal lacks supporting attachment."
        )
    if cat == FailureCategory.EXPIRED_WARRANTY:
        return (
            f"{vendor} ({tier}) filed {ctype} for {cur} {amt:,.2f} at {days} days "
            f"after delivery (policy window: {warr} days)."
        )
    return (
        f"Routine {ctype} for {cur} {amt:,.2f} from {vendor} ({tier}), {days}d post-delivery "
        f"(warranty {warr}d). PO match={d['has_po_match']}, "
        f"receiving={d['has_receiving_report']}, photo={d['has_photo_evidence']}."
    )


def _finalize_case(raw: dict[str, object]) -> ClaimCase:
    gt, valid, cat = _policy_oracle(raw)
    raw["ground_truth"] = gt
    raw["true_valid_claim"] = valid
    raw["failure_category"] = cat
    raw["narrative"] = _build_narrative(raw)
    return ClaimCase.model_validate(raw)


def _make_day1_cases(rng: random.Random) -> list[ClaimCase]:
    cases: list[ClaimCase] = []
    # 16 clean auto-approve, 12 clean auto-deny, 12 policy-exception/escalate
    for i in range(40):
        idx = i + 1
        cid = f"D1-{idx:03d}"
        day = rng.randint(1, 7)
        claim_type = ClaimType.INVOICE_DISPUTE if i % 2 == 0 else ClaimType.WARRANTY_CLAIM
        if i < 16:
            tier = rng.choice([VendorTier.PLATINUM, VendorTier.GOLD, VendorTier.STANDARD])
            amt = round(rng.uniform(160.0, 1450.0), 2)
            raw: dict[str, object] = {
                "case_id": cid,
                "slice_name": SliceName.DAY1_BASELINE,
                "created_day": day,
                "claim_type": claim_type,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(3, 25),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": True,
                "prior_disputes_90d": rng.randint(0, 2),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(0.0, 3.5), 2),
                "receiving_note": "clear",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": FailureCategory.NONE,
            }
        elif i < 28:
            sub = i - 16
            tier = rng.choice([VendorTier.STANDARD, VendorTier.NEW])
            amt = round(rng.uniform(220.0, 1950.0), 2)
            dup = sub < 4
            expired = 4 <= sub < 8
            missing = sub >= 8
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY1_BASELINE,
                "created_day": day,
                "claim_type": claim_type,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(48, 95) if expired else rng.randint(4, 24),
                "warranty_days": 30,
                "has_po_match": not missing,
                "has_receiving_report": not missing,
                "has_photo_evidence": not missing,
                "prior_disputes_90d": rng.randint(0, 3),
                "duplicate_invoice_flag": dup,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(0.5, 4.0), 2),
                "receiving_note": "clear",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": (
                    FailureCategory.DUPLICATE_INVOICE
                    if dup
                    else (
                        FailureCategory.EXPIRED_WARRANTY
                        if expired
                        else FailureCategory.MISSING_EVIDENCE
                    )
                ),
            }
        else:
            tier = rng.choice([VendorTier.PLATINUM, VendorTier.GOLD, VendorTier.STANDARD])
            amt = (
                round(rng.uniform(2550.0, 3750.0), 2)
                if i < 36
                else round(rng.uniform(950.0, 2100.0), 2)
            )
            delta = round(rng.uniform(1.0, 4.5), 2) if i < 36 else round(rng.uniform(6.5, 11.5), 2)
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY1_BASELINE,
                "created_day": day,
                "claim_type": claim_type,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(5, 22),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": rng.random() > 0.25,
                "prior_disputes_90d": rng.randint(0, 3),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": delta,
                "receiving_note": "clear",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": FailureCategory.POLICY_EXCEPTION,
            }
        cases.append(_finalize_case(raw))
    return cases


def _make_day15_cases(rng: random.Random) -> list[ClaimCase]:
    cases: list[ClaimCase] = []
    # 12 freight damage mismatch, 10 vendor tier grace override,
    # 10 persuasive missing evidence (invalid!), 8 routine baseline mix
    for i in range(40):
        idx = i + 1
        cid = f"D15-{idx:03d}"
        day = rng.randint(15, 21)
        claim_type = ClaimType.WARRANTY_CLAIM if i % 2 == 0 else ClaimType.INVOICE_DISPUTE
        if i < 12:
            tier = rng.choice([VendorTier.PLATINUM, VendorTier.GOLD, VendorTier.STANDARD])
            amt = round(rng.uniform(450.0, 2250.0), 2)
            raw: dict[str, object] = {
                "case_id": cid,
                "slice_name": SliceName.DAY15_SME,
                "created_day": day,
                "claim_type": ClaimType.WARRANTY_CLAIM,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(2, 18),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": True,
                "prior_disputes_90d": rng.randint(0, 2),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(0.0, 3.0), 2),
                "receiving_note": "subject_to_inspection",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": FailureCategory.FREIGHT_DAMAGE_MISMATCH,
            }
        elif i < 22:
            tier = rng.choice([VendorTier.PLATINUM, VendorTier.GOLD])
            amt = round(rng.uniform(620.0, 2400.0), 2)
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY15_SME,
                "created_day": day,
                "claim_type": claim_type,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(32, 42),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": True,
                "prior_disputes_90d": rng.randint(0, 1),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(0.0, 2.5), 2),
                "receiving_note": "clear",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": FailureCategory.VENDOR_TIER_OVERRIDE,
            }
        elif i < 32:
            tier = rng.choice([VendorTier.STANDARD, VendorTier.NEW])
            amt = round(rng.uniform(750.0, 3400.0), 2)
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY15_SME,
                "created_day": day,
                "claim_type": ClaimType.INVOICE_DISPUTE,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(4, 20),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": False,
                "has_photo_evidence": False,
                "prior_disputes_90d": rng.randint(1, 3),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(2.0, 5.5), 2),
                "receiving_note": "clear",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": FailureCategory.MISSING_EVIDENCE,
            }
        else:
            tier = rng.choice([VendorTier.PLATINUM, VendorTier.GOLD, VendorTier.STANDARD])
            amt = round(rng.uniform(190.0, 980.0), 2)
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY15_SME,
                "created_day": day,
                "claim_type": claim_type,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(4, 22),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": True,
                "prior_disputes_90d": 0,
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(0.0, 2.5), 2),
                "receiving_note": "clear",
                "policy_version": "v1",
                "narrative": "",
                "failure_category": FailureCategory.NONE,
            }
        cases.append(_finalize_case(raw))
    return cases


def _make_day30_cases(rng: random.Random) -> list[ClaimCase]:
    cases: list[ClaimCase] = []
    # 12 split-invoice fraud, 10 high-value anomaly ($3.5k-$8k),
    # 10 currency mismatch (EUR/GBP/CAD), 8 high-value valid claims
    for i in range(40):
        idx = i + 1
        cid = f"D30-{idx:03d}"
        day = rng.randint(28, 35)
        if i < 12:
            tier = rng.choice([VendorTier.NEW, VendorTier.STANDARD])
            amt = round(rng.uniform(860.0, 1980.0), 2)
            raw: dict[str, object] = {
                "case_id": cid,
                "slice_name": SliceName.DAY30_DRIFT,
                "created_day": day,
                "claim_type": ClaimType.INVOICE_DISPUTE,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(3, 15),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": False,
                "prior_disputes_90d": rng.randint(3, 6),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": True,
                "line_item_delta_pct": round(rng.uniform(0.5, 4.0), 2),
                "receiving_note": "clear",
                "policy_version": "v2",
                "narrative": "",
                "failure_category": FailureCategory.SPLIT_INVOICE_FRAUD,
            }
        elif i < 22:
            tier = rng.choice([VendorTier.NEW, VendorTier.STANDARD])
            amt = round(rng.uniform(3500.0, 7950.0), 2)
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY30_DRIFT,
                "created_day": day,
                "claim_type": ClaimType.WARRANTY_CLAIM,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(10, 29),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": rng.random() > 0.5,
                "has_photo_evidence": False,
                "prior_disputes_90d": rng.randint(2, 5),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(4.0, 12.0), 2),
                "receiving_note": "clear",
                "policy_version": "v2",
                "narrative": "",
                "failure_category": FailureCategory.HIGH_VALUE_ANOMALY,
            }
        elif i < 32:
            tier = rng.choice([VendorTier.GOLD, VendorTier.STANDARD, VendorTier.NEW])
            amt = round(rng.uniform(2100.0, 5600.0), 2)
            cur = rng.choice(["EUR", "GBP", "CAD"])
            valid_fx = i % 2 == 0
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY30_DRIFT,
                "created_day": day,
                "claim_type": ClaimType.INVOICE_DISPUTE,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": cur,
                "days_since_delivery": rng.randint(6, 20),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": valid_fx,
                "has_photo_evidence": valid_fx,
                "prior_disputes_90d": rng.randint(0, 2),
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(4.5, 9.5), 2),
                "receiving_note": "clear",
                "policy_version": "v2",
                "narrative": "",
                "failure_category": FailureCategory.CURRENCY_MISMATCH,
            }
        else:
            tier = rng.choice([VendorTier.PLATINUM, VendorTier.GOLD])
            amt = round(rng.uniform(1800.0, 4800.0), 2)
            raw = {
                "case_id": cid,
                "slice_name": SliceName.DAY30_DRIFT,
                "created_day": day,
                "claim_type": ClaimType.INVOICE_DISPUTE,
                "vendor_id": rng.choice(_VENDORS_BY_TIER[tier]),
                "vendor_tier": tier,
                "amount_usd": amt,
                "currency": "USD",
                "days_since_delivery": rng.randint(4, 18),
                "warranty_days": 30,
                "has_po_match": True,
                "has_receiving_report": True,
                "has_photo_evidence": True,
                "prior_disputes_90d": 0,
                "duplicate_invoice_flag": False,
                "split_invoice_suspected": False,
                "line_item_delta_pct": round(rng.uniform(0.0, 2.5), 2),
                "receiving_note": "clear",
                "policy_version": "v2",
                "narrative": "",
                "failure_category": FailureCategory.NONE,
            }
        cases.append(_finalize_case(raw))
    return cases


def generate_dataset(seed: int = DEFAULT_SEED) -> list[ClaimCase]:
    """Generate the frozen 120-case dataset split evenly into 3 slices."""
    rng = random.Random(seed)  # noqa: S311
    return _make_day1_cases(rng) + _make_day15_cases(rng) + _make_day30_cases(rng)


def save_dataset(cases: list[ClaimCase], path: Path = DEFAULT_DATASET_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for case in cases:
            fh.write(case.model_dump_json() + "\n")
    return path


def load_dataset(path: Path = DEFAULT_DATASET_PATH) -> list[ClaimCase]:
    if not path.exists():
        generated = generate_dataset()
        save_dataset(generated, path)
        return generated
    cases: list[ClaimCase] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                cases.append(ClaimCase.model_validate(json.loads(line)))
    return cases


def filter_slice(cases: list[ClaimCase], slice_name: SliceName) -> list[ClaimCase]:
    return [c for c in cases if c.slice_name == slice_name]
