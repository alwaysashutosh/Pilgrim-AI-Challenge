"""Artwork versioning, 5-step RBAC approval workflow, timings, and CSV report generation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.audit import append_audit_event, utc_now_iso, verify_audit_chain
from app.checker import check_artwork
from app.db import ROLE_LABELS, WORKFLOW_STEPS
from app.master import load_product_master


class WorkflowError(Exception):
    """Domain error carrying an HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    return datetime.fromisoformat(ts)


def _seconds_between(start_iso: Optional[str], end_iso: str) -> float:
    start_dt = _parse_iso(start_iso)
    end_dt = _parse_iso(end_iso)
    if start_dt is None or end_dt is None:
        return 0.0
    return max(0.0, round((end_dt - start_dt).total_seconds(), 3))


def _safe_filename(name: str) -> str:
    base = Path(name).name
    return re.sub(r"[^A-Za-z0-9._-]", "_", base) or "artwork.png"


def _get_user(conn: sqlite3.Connection, actor_id: str) -> sqlite3.Row:
    user = conn.execute("SELECT * FROM users WHERE id = ?", (actor_id,)).fetchone()
    if user is None:
        raise WorkflowError(f"Unknown user '{actor_id}'", status_code=404)
    return user


def _get_version(conn: sqlite3.Connection, version_id: str) -> sqlite3.Row:
    ver = conn.execute("SELECT * FROM artwork_versions WHERE id = ?", (version_id,)).fetchone()
    if ver is None:
        raise WorkflowError(f"Artwork version '{version_id}' not found", status_code=404)
    return ver


def upload_artwork_version(
    conn: sqlite3.Connection,
    *,
    image_bytes: bytes,
    filename: str,
    uploaded_by: str,
    uploads_dir: Path,
    family_id: Optional[str] = None,
    title: Optional[str] = None,
    product_code: Optional[str] = None,
    artwork_label: Optional[str] = None,
) -> dict[str, Any]:
    """Store an uploaded artwork version, run automated compliance check, and start step 1 review."""
    if not image_bytes:
        raise WorkflowError("Uploaded image file is empty", status_code=400)

    actor = _get_user(conn, uploaded_by)
    now = utc_now_iso()
    uploads_dir.mkdir(parents=True, exist_ok=True)

    version_id = f"ver_{uuid.uuid4().hex[:12]}"
    safe_name = _safe_filename(filename)
    stored_filename = f"{version_id}_{safe_name}"
    stored_path = uploads_dir / stored_filename
    stored_path.write_bytes(image_bytes)
    img_hash = hashlib.sha256(image_bytes).hexdigest()

    # Determine family & version number
    if family_id:
        fam = conn.execute("SELECT * FROM artwork_families WHERE id = ?", (family_id,)).fetchone()
        if fam is None:
            stored_path.unlink(missing_ok=True)
            raise WorkflowError(f"Artwork family '{family_id}' not found", status_code=404)
        fam_id = str(fam["id"])
        version_number = int(fam["latest_version_number"]) + 1
        eff_product_code = product_code or fam["product_code"]
    else:
        fam_id = f"fam_{uuid.uuid4().hex[:10]}"
        version_number = 1
        eff_product_code = product_code

    label = artwork_label or Path(filename).stem.split("_")[0]
    if version_number > 1 and not artwork_label:
        label = f"{label}_v{version_number}"

    # Run automated Phase 1 checking engine (never auto-approves!)
    try:
        products = load_product_master()
        report = check_artwork(
            stored_path,
            artwork_id=label,
            products=products,
            product_code=eff_product_code,
        )
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        raise WorkflowError(f"Failed to inspect artwork image: {exc}", status_code=400) from exc

    resolved_code = report.matched_product_code or eff_product_code
    resolved_name = report.matched_product_name
    fam_title = title or resolved_name or Path(filename).stem

    with conn:
        if not family_id:
            conn.execute(
                """
                INSERT INTO artwork_families (id, title, product_code, latest_version_number, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (fam_id, fam_title, resolved_code, version_number, now, now),
            )
        else:
            # Supersede any prior IN_REVIEW or CHANGES_REQUESTED versions when a new version is uploaded
            prior_open = conn.execute(
                """
                SELECT id FROM artwork_versions
                WHERE family_id = ? AND status IN ('IN_REVIEW', 'CHANGES_REQUESTED')
                """,
                (fam_id,),
            ).fetchall()
            for old_ver in prior_open:
                conn.execute(
                    "UPDATE artwork_versions SET status = 'SUPERSEDED', current_step = NULL WHERE id = ?",
                    (old_ver["id"],),
                )
                conn.execute(
                    """
                    UPDATE approval_steps
                    SET status = 'SKIPPED'
                    WHERE version_id = ? AND status IN ('WAITING', 'PENDING')
                    """,
                    (old_ver["id"],),
                )
                append_audit_event(
                    conn,
                    family_id=fam_id,
                    version_id=str(old_ver["id"]),
                    event_type="VERSION_SUPERSEDED",
                    actor_id=actor["id"],
                    actor_name=actor["name"],
                    actor_role=actor["role"],
                    comment=f"Superseded by upload of v{version_number}",
                    created_at=now,
                )

            conn.execute(
                """
                UPDATE artwork_families
                SET latest_version_number = ?, product_code = COALESCE(product_code, ?), updated_at = ?
                WHERE id = ?
                """,
                (version_number, resolved_code, now, fam_id),
            )

        first_step = WORKFLOW_STEPS[0]
        conn.execute(
            """
            INSERT INTO artwork_versions (
                id, family_id, version_number, artwork_label, image_filename, image_sha256,
                matched_product_code, matched_product_name, uploaded_by, uploaded_at,
                status, current_step, step_started_at, auto_check_clean, engine_notes_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'IN_REVIEW', ?, ?, ?, ?)
            """,
            (
                version_id,
                fam_id,
                version_number,
                label,
                stored_filename,
                img_hash,
                resolved_code,
                resolved_name,
                actor["id"],
                now,
                first_step,
                now,
                1 if report.is_clean else 0,
                json.dumps(report.engine_notes),
            ),
        )

        # Persist findings (every finding strictly carries rule_id)
        for f in report.findings:
            conn.execute(
                """
                INSERT INTO check_findings (
                    version_id, artwork, error_type, rule_id, detail, panel, bbox_json, severity, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    f.artwork,
                    f.error_type,
                    f.rule_id,
                    f.detail,
                    f.panel,
                    json.dumps(list(f.bbox)) if f.bbox else None,
                    f.severity,
                    f.source,
                ),
            )

        # Create 5 sequential approval steps starting at step 1 (DESIGN_LEAD)
        for idx, step_role in enumerate(WORKFLOW_STEPS, start=1):
            step_status = "WAITING" if idx == 1 else "PENDING"
            started_at = now if idx == 1 else None
            conn.execute(
                """
                INSERT INTO approval_steps (version_id, step_order, step_role, status, started_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (version_id, idx, step_role, step_status, started_at),
            )

        append_audit_event(
            conn,
            family_id=fam_id,
            version_id=version_id,
            event_type="VERSION_UPLOADED",
            actor_id=actor["id"],
            actor_name=actor["name"],
            actor_role=actor["role"],
            step_name=first_step,
            comment=f"Uploaded v{version_number} ({safe_name}); workflow started at {ROLE_LABELS[first_step]}",
            metadata={"filename": safe_name, "image_sha256": img_hash, "version_number": version_number},
            created_at=now,
        )
        append_audit_event(
            conn,
            family_id=fam_id,
            version_id=version_id,
            event_type="AUTO_CHECK_COMPLETED",
            actor_id="system_checker",
            actor_name="Automated Checker",
            actor_role="SYSTEM",
            comment=f"Automated check finished: {'clean' if report.is_clean else f'{len(report.findings)} issue(s) found'}",
            metadata={
                "is_clean": report.is_clean,
                "finding_count": 0 if report.is_clean else len(report.findings),
            },
            created_at=now,
        )

    return get_version_detail(conn, version_id)


def approve_version(
    conn: sqlite3.Connection,
    *,
    version_id: str,
    actor_id: str,
    comment: Optional[str] = None,
) -> dict[str, Any]:
    """Approve the current sequential step for an artwork version."""
    actor = _get_user(conn, actor_id)
    ver = _get_version(conn, version_id)

    # Hard Rule 4 permission check: uploader cannot approve their own version
    if actor["id"] == ver["uploaded_by"]:
        raise WorkflowError(
            "Uploader cannot approve their own artwork version (Rule 4 separation of duties).",
            status_code=403,
        )

    if ver["status"] != "IN_REVIEW":
        raise WorkflowError(
            f"Version v{ver['version_number']} is '{ver['status']}' and cannot be approved.",
            status_code=409,
        )

    active_step = ver["current_step"]
    if not active_step:
        raise WorkflowError("No active review step on this version.", status_code=409)

    if actor["role"] != active_step:
        raise WorkflowError(
            f"Current step requires role '{ROLE_LABELS.get(active_step, active_step)}', "
            f"but user '{actor['name']}' has role '{ROLE_LABELS.get(actor['role'], actor['role'])}'.",
            status_code=403,
        )

    now = utc_now_iso()
    step_row = conn.execute(
        "SELECT * FROM approval_steps WHERE version_id = ? AND step_role = ?",
        (version_id, active_step),
    ).fetchone()
    assert step_row is not None
    dur_sec = _seconds_between(step_row["started_at"] or ver["step_started_at"], now)

    step_idx = WORKFLOW_STEPS.index(active_step)
    is_final_step = step_idx == len(WORKFLOW_STEPS) - 1
    clean_comment = comment.strip() if comment and comment.strip() else None

    with conn:
        conn.execute(
            """
            UPDATE approval_steps
            SET status = 'APPROVED', acted_at = ?, duration_seconds = ?,
                actor_id = ?, actor_name = ?, comment = ?
            WHERE id = ?
            """,
            (now, dur_sec, actor["id"], actor["name"], clean_comment, step_row["id"]),
        )

        append_audit_event(
            conn,
            family_id=ver["family_id"],
            version_id=version_id,
            event_type="STEP_APPROVED",
            actor_id=actor["id"],
            actor_name=actor["name"],
            actor_role=actor["role"],
            step_name=active_step,
            comment=clean_comment or f"Approved {ROLE_LABELS[active_step]} step",
            step_duration_sec=dur_sec,
            created_at=now,
        )

        if not is_final_step:
            next_step = WORKFLOW_STEPS[step_idx + 1]
            conn.execute(
                """
                UPDATE artwork_versions
                SET current_step = ?, step_started_at = ?
                WHERE id = ?
                """,
                (next_step, now, version_id),
            )
            conn.execute(
                """
                UPDATE approval_steps
                SET status = 'WAITING', started_at = ?
                WHERE version_id = ? AND step_role = ?
                """,
                (now, version_id, next_step),
            )
        else:
            # Rule 4: Only one version of an artwork can be 'ready to print' at a time.
            prior_ready = conn.execute(
                """
                SELECT id FROM artwork_versions
                WHERE family_id = ? AND status = 'READY_TO_PRINT' AND id != ?
                """,
                (ver["family_id"], version_id),
            ).fetchall()
            for old in prior_ready:
                conn.execute(
                    "UPDATE artwork_versions SET status = 'SUPERSEDED' WHERE id = ?",
                    (old["id"],),
                )
                append_audit_event(
                    conn,
                    family_id=ver["family_id"],
                    version_id=str(old["id"]),
                    event_type="VERSION_SUPERSEDED",
                    actor_id=actor["id"],
                    actor_name=actor["name"],
                    actor_role=actor["role"],
                    comment=f"Superseded because v{ver['version_number']} became READY_TO_PRINT",
                    created_at=now,
                )

            conn.execute(
                """
                UPDATE artwork_versions
                SET status = 'READY_TO_PRINT', current_step = NULL, completed_at = ?
                WHERE id = ?
                """,
                (now, version_id),
            )
            total_dur = _seconds_between(ver["uploaded_at"], now)
            append_audit_event(
                conn,
                family_id=ver["family_id"],
                version_id=version_id,
                event_type="MARKED_READY_TO_PRINT",
                actor_id=actor["id"],
                actor_name=actor["name"],
                actor_role=actor["role"],
                step_name=active_step,
                comment=f"All 5 sequential approvals completed; v{ver['version_number']} marked READY_TO_PRINT",
                step_duration_sec=total_dur,
                created_at=now,
            )

        conn.execute(
            "UPDATE artwork_families SET updated_at = ? WHERE id = ?",
            (now, ver["family_id"]),
        )

    return get_version_detail(conn, version_id)


def reject_version(
    conn: sqlite3.Connection,
    *,
    version_id: str,
    actor_id: str,
    comment: str,
) -> dict[str, Any]:
    """Reject the active review step with a mandatory comment and send back to Design."""
    clean_comment = (comment or "").strip()
    if not clean_comment:
        raise WorkflowError("A rejection comment is required (Rule 4).", status_code=400)

    actor = _get_user(conn, actor_id)
    ver = _get_version(conn, version_id)

    if actor["id"] == ver["uploaded_by"]:
        raise WorkflowError(
            "Uploader cannot act on their own artwork review step.",
            status_code=403,
        )

    if ver["status"] != "IN_REVIEW":
        raise WorkflowError(
            f"Version v{ver['version_number']} is '{ver['status']}' and cannot be rejected.",
            status_code=409,
        )

    active_step = ver["current_step"]
    if not active_step:
        raise WorkflowError("No active review step on this version.", status_code=409)

    if actor["role"] != active_step:
        raise WorkflowError(
            f"Current step requires role '{ROLE_LABELS.get(active_step, active_step)}', "
            f"but user '{actor['name']}' has role '{ROLE_LABELS.get(actor['role'], actor['role'])}'.",
            status_code=403,
        )

    now = utc_now_iso()
    step_row = conn.execute(
        "SELECT * FROM approval_steps WHERE version_id = ? AND step_role = ?",
        (version_id, active_step),
    ).fetchone()
    assert step_row is not None
    dur_sec = _seconds_between(step_row["started_at"] or ver["step_started_at"], now)

    with conn:
        conn.execute(
            """
            UPDATE approval_steps
            SET status = 'REJECTED', acted_at = ?, duration_seconds = ?,
                actor_id = ?, actor_name = ?, comment = ?
            WHERE id = ?
            """,
            (now, dur_sec, actor["id"], actor["name"], clean_comment, step_row["id"]),
        )
        conn.execute(
            """
            UPDATE approval_steps
            SET status = 'SKIPPED'
            WHERE version_id = ? AND status = 'PENDING'
            """,
            (version_id,),
        )
        conn.execute(
            """
            UPDATE artwork_versions
            SET status = 'CHANGES_REQUESTED', current_step = NULL, completed_at = ?
            WHERE id = ?
            """,
            (now, version_id),
        )
        conn.execute(
            "UPDATE artwork_families SET updated_at = ? WHERE id = ?",
            (now, ver["family_id"]),
        )
        append_audit_event(
            conn,
            family_id=ver["family_id"],
            version_id=version_id,
            event_type="STEP_REJECTED",
            actor_id=actor["id"],
            actor_name=actor["name"],
            actor_role=actor["role"],
            step_name=active_step,
            comment=clean_comment,
            step_duration_sec=dur_sec,
            created_at=now,
        )

    return get_version_detail(conn, version_id)


def get_version_detail(conn: sqlite3.Connection, version_id: str) -> dict[str, Any]:
    """Assemble full version record including findings, sequential steps, and waiting-on timing."""
    ver = _get_version(conn, version_id)
    uploader = conn.execute("SELECT name, role FROM users WHERE id = ?", (ver["uploaded_by"],)).fetchone()
    findings_rows = conn.execute(
        "SELECT * FROM check_findings WHERE version_id = ? ORDER BY id ASC", (version_id,)
    ).fetchall()
    steps_rows = conn.execute(
        "SELECT * FROM approval_steps WHERE version_id = ? ORDER BY step_order ASC", (version_id,)
    ).fetchall()

    now = utc_now_iso()
    waiting_on = None
    waiting_seconds = None
    if ver["status"] == "IN_REVIEW" and ver["current_step"]:
        waiting_on = ROLE_LABELS.get(ver["current_step"], ver["current_step"])
        waiting_seconds = _seconds_between(ver["step_started_at"], now)
    elif ver["status"] == "CHANGES_REQUESTED":
        waiting_on = "Designer (new version required)"
        waiting_seconds = _seconds_between(ver["completed_at"], now)

    total_cycle_seconds = (
        _seconds_between(ver["uploaded_at"], ver["completed_at"])
        if ver["completed_at"]
        else _seconds_between(ver["uploaded_at"], now)
    )

    findings = [
        {
            "id": r["id"],
            "artwork": r["artwork"],
            "error_type": r["error_type"],
            "rule_id": r["rule_id"],
            "detail": r["detail"],
            "panel": r["panel"],
            "bbox": json.loads(r["bbox_json"]) if r["bbox_json"] else None,
            "severity": r["severity"],
            "source": r["source"],
        }
        for r in findings_rows
    ]

    steps = [
        {
            "step_order": s["step_order"],
            "step_role": s["step_role"],
            "step_label": ROLE_LABELS.get(s["step_role"], s["step_role"]),
            "status": s["status"],
            "started_at": s["started_at"],
            "acted_at": s["acted_at"],
            "duration_seconds": (
                s["duration_seconds"]
                if s["duration_seconds"] is not None
                else (_seconds_between(s["started_at"], now) if s["status"] == "WAITING" else None)
            ),
            "actor_id": s["actor_id"],
            "actor_name": s["actor_name"],
            "comment": s["comment"],
        }
        for s in steps_rows
    ]

    return {
        "id": ver["id"],
        "family_id": ver["family_id"],
        "version_number": ver["version_number"],
        "artwork_label": ver["artwork_label"],
        "image_filename": ver["image_filename"],
        "image_url": f"/api/versions/{ver['id']}/image",
        "image_sha256": ver["image_sha256"],
        "matched_product_code": ver["matched_product_code"],
        "matched_product_name": ver["matched_product_name"],
        "uploaded_by": ver["uploaded_by"],
        "uploaded_by_name": uploader["name"] if uploader else ver["uploaded_by"],
        "uploaded_at": ver["uploaded_at"],
        "status": ver["status"],
        "is_final": ver["status"] == "READY_TO_PRINT",
        "current_step": ver["current_step"],
        "current_step_label": ROLE_LABELS.get(ver["current_step"], ver["current_step"]) if ver["current_step"] else None,
        "waiting_on": waiting_on,
        "waiting_seconds": waiting_seconds,
        "total_cycle_seconds": total_cycle_seconds,
        "step_started_at": ver["step_started_at"],
        "completed_at": ver["completed_at"],
        "auto_check_clean": bool(ver["auto_check_clean"]),
        "engine_notes": json.loads(ver["engine_notes_json"]),
        "findings": findings,
        "approval_steps": steps,
    }


def list_families(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """List all artwork families with latest status, final version, and waiting-on summary."""
    fams = conn.execute("SELECT * FROM artwork_families ORDER BY updated_at DESC").fetchall()
    result: list[dict[str, Any]] = []
    for fam in fams:
        versions = conn.execute(
            "SELECT * FROM artwork_versions WHERE family_id = ? ORDER BY version_number DESC",
            (fam["id"],),
        ).fetchall()
        latest = get_version_detail(conn, versions[0]["id"]) if versions else None
        final_ver = next((v for v in versions if v["status"] == "READY_TO_PRINT"), None)
        result.append(
            {
                "id": fam["id"],
                "title": fam["title"],
                "product_code": fam["product_code"],
                "latest_version_number": fam["latest_version_number"],
                "final_version_id": final_ver["id"] if final_ver else None,
                "final_version_number": final_ver["version_number"] if final_ver else None,
                "latest_status": latest["status"] if latest else None,
                "waiting_on": latest["waiting_on"] if latest else None,
                "waiting_seconds": latest["waiting_seconds"] if latest else None,
                "created_at": fam["created_at"],
                "updated_at": fam["updated_at"],
                "version_count": len(versions),
            }
        )
    return result


def get_family_history(conn: sqlite3.Connection, family_id: str) -> dict[str, Any]:
    """Return full version history, step timings, and tamper-evident audit trail for a family."""
    fam = conn.execute("SELECT * FROM artwork_families WHERE id = ?", (family_id,)).fetchone()
    if fam is None:
        raise WorkflowError(f"Artwork family '{family_id}' not found", status_code=404)

    ver_rows = conn.execute(
        "SELECT id FROM artwork_versions WHERE family_id = ? ORDER BY version_number DESC",
        (family_id,),
    ).fetchall()
    versions = [get_version_detail(conn, r["id"]) for r in ver_rows]
    final_ver = next((v for v in versions if v["is_final"]), None)

    audit_rows = conn.execute(
        "SELECT * FROM audit_events WHERE family_id = ? ORDER BY seq_no ASC",
        (family_id,),
    ).fetchall()
    audit_log = [dict(r) for r in audit_rows]
    integrity = verify_audit_chain(conn)

    return {
        "family": {
            "id": fam["id"],
            "title": fam["title"],
            "product_code": fam["product_code"],
            "latest_version_number": fam["latest_version_number"],
            "final_version_id": final_ver["id"] if final_ver else None,
            "final_version_number": final_ver["version_number"] if final_ver else None,
            "created_at": fam["created_at"],
            "updated_at": fam["updated_at"],
        },
        "versions": versions,
        "audit_events": audit_log,
        "audit_integrity": integrity,
    }


def export_version_csv(conn: sqlite3.Connection, version_id: str) -> tuple[str, str]:
    """Export check findings for a version in `artwork,error_type,detail` CSV format."""
    ver = _get_version(conn, version_id)
    findings = conn.execute(
        "SELECT artwork, error_type, detail FROM check_findings WHERE version_id = ? ORDER BY id ASC",
        (version_id,),
    ).fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["artwork", "error_type", "detail"])
    for f in findings:
        writer.writerow([f["artwork"], f["error_type"], f["detail"]])
    filename = f"{ver['artwork_label']}_check_results.csv"
    return buf.getvalue(), filename
