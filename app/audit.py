"""Tamper-evident SHA-256 hash-chained audit log and chain verification."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_entry_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def append_audit_event(
    conn: sqlite3.Connection,
    *,
    family_id: str,
    version_id: str,
    event_type: str,
    actor_id: str,
    actor_name: str,
    actor_role: str,
    step_name: Optional[str] = None,
    comment: Optional[str] = None,
    step_duration_sec: Optional[float] = None,
    metadata: Optional[dict[str, Any]] = None,
    created_at: Optional[str] = None,
) -> dict[str, Any]:
    """Append a cryptographically chained event to audit_events inside the active transaction."""
    row = conn.execute(
        "SELECT seq_no, entry_hash FROM audit_events ORDER BY seq_no DESC LIMIT 1"
    ).fetchone()
    if row is None:
        seq_no = 1
        prev_hash = "GENESIS"
    else:
        seq_no = int(row["seq_no"]) + 1
        prev_hash = str(row["entry_hash"])

    ts = created_at or utc_now_iso()
    meta_json = json.dumps(metadata or {}, sort_keys=True, separators=(",", ":"))
    dur_val = round(float(step_duration_sec), 3) if step_duration_sec is not None else None

    payload = {
        "seq_no": seq_no,
        "family_id": family_id,
        "version_id": version_id,
        "event_type": event_type,
        "actor_id": actor_id,
        "actor_name": actor_name,
        "actor_role": actor_role,
        "step_name": step_name,
        "comment": comment,
        "step_duration_sec": dur_val,
        "metadata_json": meta_json,
        "created_at": ts,
        "prev_hash": prev_hash,
    }
    entry_hash = _compute_entry_hash(payload)

    conn.execute(
        """
        INSERT INTO audit_events (
            seq_no, family_id, version_id, event_type, actor_id, actor_name, actor_role,
            step_name, comment, step_duration_sec, metadata_json, created_at, prev_hash, entry_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            seq_no,
            family_id,
            version_id,
            event_type,
            actor_id,
            actor_name,
            actor_role,
            step_name,
            comment,
            dur_val,
            meta_json,
            ts,
            prev_hash,
            entry_hash,
        ),
    )
    payload["entry_hash"] = entry_hash
    return payload


def verify_audit_chain(conn: sqlite3.Connection) -> dict[str, Any]:
    """Recompute every hash and previous-hash link from genesis to tip to detect tampering."""
    rows = conn.execute("SELECT * FROM audit_events ORDER BY seq_no ASC").fetchall()
    expected_prev = "GENESIS"
    expected_seq = 1

    for row in rows:
        seq_no = int(row["seq_no"])
        if seq_no != expected_seq:
            return {
                "valid": False,
                "total_events": len(rows),
                "broken_seq_no": seq_no,
                "reason": f"Sequence gap detected: expected seq_no {expected_seq}, found {seq_no}",
            }
        if row["prev_hash"] != expected_prev:
            return {
                "valid": False,
                "total_events": len(rows),
                "broken_seq_no": seq_no,
                "reason": f"Broken prev_hash link at seq_no {seq_no}",
            }
        dur = round(float(row["step_duration_sec"]), 3) if row["step_duration_sec"] is not None else None
        payload = {
            "seq_no": seq_no,
            "family_id": row["family_id"],
            "version_id": row["version_id"],
            "event_type": row["event_type"],
            "actor_id": row["actor_id"],
            "actor_name": row["actor_name"],
            "actor_role": row["actor_role"],
            "step_name": row["step_name"],
            "comment": row["comment"],
            "step_duration_sec": dur,
            "metadata_json": row["metadata_json"],
            "created_at": row["created_at"],
            "prev_hash": row["prev_hash"],
        }
        recomputed = _compute_entry_hash(payload)
        if recomputed != row["entry_hash"]:
            return {
                "valid": False,
                "total_events": len(rows),
                "broken_seq_no": seq_no,
                "reason": f"Payload hash mismatch at seq_no {seq_no} (tampered record)",
            }
        expected_prev = row["entry_hash"]
        expected_seq += 1

    return {
        "valid": True,
        "total_events": len(rows),
        "broken_seq_no": None,
        "head_hash": expected_prev,
        "reason": "Audit hash chain verified intact",
    }
