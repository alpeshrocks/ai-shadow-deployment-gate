"""SQLite and resumable JSONL persistence for shadow runs and SME overrides."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from shadowgate.models import (
    Action,
    DecisionRecord,
    FailureCategory,
    SliceName,
    SmeOverride,
)


def append_jsonl(path: Path, record: dict[str, object]) -> None:
    """Append a single JSONL line and flush to disk for resumable experiments."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
        fh.flush()


def read_jsonl(path: Path) -> list[dict[str, object]]:
    """Read JSONL rows cleanly, skipping blank or truncated trailing lines."""
    if not path.exists():
        return []
    rows: list[dict[str, object]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                rows.append(parsed)
    return rows


def load_decisions_jsonl(path: Path) -> list[DecisionRecord]:
    return [DecisionRecord.model_validate(row) for row in read_jsonl(path)]


def write_decisions_jsonl(path: Path, decisions: Sequence[DecisionRecord]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for dec in decisions:
            fh.write(dec.model_dump_json() + "\n")
    return path


class ShadowStore:
    """SQLite audit store for shadow-mode decisions, agreement logs, and SME overrides."""

    def __init__(self, db_path: Path = Path("results/shadowgate.db")) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS shadow_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id TEXT NOT NULL,
                    slice_name TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    legacy_action TEXT,
                    confidence REAL NOT NULL,
                    reasoning TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    prompt_tokens INTEGER NOT NULL,
                    completion_tokens INTEGER NOT NULL,
                    parse_ok INTEGER NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                CREATE INDEX IF NOT EXISTS idx_shadow_case_model
                    ON shadow_decisions(case_id, model_name);

                CREATE TABLE IF NOT EXISTS sme_overrides (
                    override_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    slice_name TEXT NOT NULL,
                    original_action TEXT NOT NULL,
                    corrected_action TEXT NOT NULL,
                    failure_category TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    is_noisy_edit INTEGER NOT NULL DEFAULT 0,
                    operator_id TEXT NOT NULL,
                    timestamp_day INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                """
            )

    def log_shadow_decision(
        self,
        decision: DecisionRecord,
        legacy_action: Action | None = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO shadow_decisions (
                    case_id, slice_name, model_name, action, legacy_action,
                    confidence, reasoning, latency_ms, prompt_tokens,
                    completion_tokens, parse_ok, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.case_id,
                    decision.slice_name.value,
                    decision.model_name,
                    decision.action.value,
                    legacy_action.value if legacy_action else None,
                    decision.confidence,
                    decision.reasoning,
                    decision.latency_ms,
                    decision.prompt_tokens,
                    decision.completion_tokens,
                    1 if decision.parse_ok else 0,
                    decision.error,
                ),
            )
            return int(cur.lastrowid or 0)

    def log_override(self, override: SmeOverride) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO sme_overrides (
                    override_id, case_id, slice_name, original_action,
                    corrected_action, failure_category, reason,
                    is_noisy_edit, operator_id, timestamp_day
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    override.override_id,
                    override.case_id,
                    override.slice_name.value,
                    override.original_action.value,
                    override.corrected_action.value,
                    override.failure_category.value,
                    override.reason,
                    1 if override.is_noisy_edit else 0,
                    override.operator_id,
                    override.timestamp_day,
                ),
            )

    def list_overrides(self) -> list[SmeOverride]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sme_overrides ORDER BY timestamp_day DESC, override_id DESC"
            ).fetchall()
        return [
            SmeOverride(
                override_id=str(r["override_id"]),
                case_id=str(r["case_id"]),
                slice_name=SliceName(str(r["slice_name"])),
                original_action=Action(str(r["original_action"])),
                corrected_action=Action(str(r["corrected_action"])),
                failure_category=FailureCategory(str(r["failure_category"])),
                reason=str(r["reason"]),
                is_noisy_edit=bool(r["is_noisy_edit"]),
                operator_id=str(r["operator_id"]),
                timestamp_day=int(r["timestamp_day"]),
            )
            for r in rows
        ]

    def count_decisions(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM shadow_decisions").fetchone()
            return int(row["n"]) if row else 0
