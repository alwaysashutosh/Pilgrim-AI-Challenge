"""End-to-end API, permission, timing, export, and tamper-evidence tests for Phase 2."""

from __future__ import annotations

import csv
import io
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.audit import verify_audit_chain
from app.db import WORKFLOW_STEPS, get_connection, init_db
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTWORKS_DIR = PROJECT_ROOT / "data" / "artworks"


def _make_client(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "test.db"
    uploads_dir = tmp_path / "uploads"
    init_db(db_path=db_path, uploads_dir=uploads_dir)
    app = create_app(db_path=db_path, uploads_dir=uploads_dir)
    return TestClient(app), db_path


def test_full_review_lifecycle_permissions_and_exports(tmp_path: Path) -> None:
    """Walk v1 -> reject -> v2 -> 5-step approval, testing RBAC, timings, and CSV export."""
    client, _ = _make_client(tmp_path)

    # 1. Upload A02 v1 as Designer
    v1_bytes = (ARTWORKS_DIR / "A02_Rosemary_Hair_Growth_Oil.png").read_bytes()
    resp = client.post(
        "/api/artworks/upload",
        data={"uploaded_by": "u_designer", "title": "Rosemary Hair Growth Oil"},
        files={"file": ("A02_Rosemary_Hair_Growth_Oil.png", v1_bytes, "image/png")},
    )
    assert resp.status_code == 200, resp.text
    v1 = resp.json()
    fam_id = v1["family_id"]
    v1_id = v1["id"]

    assert v1["version_number"] == 1
    assert v1["status"] == "IN_REVIEW"
    assert v1["is_final"] is False
    assert v1["current_step"] == "DESIGN_LEAD"
    assert v1["auto_check_clean"] is False
    assert any(f["error_type"] == "MRP_MISMATCH" and f["rule_id"] == "1.3" for f in v1["findings"])

    # 2. Out-of-order / wrong role blocked (Regulatory cannot approve at Design Lead step)
    bad_role = client.post(
        f"/api/versions/{v1_id}/approve",
        json={"actor_id": "u_regulatory", "comment": "Skipping ahead"},
    )
    assert bad_role.status_code == 403

    # 3. Design Lead approves step 1 -> moves to Brand Manager
    step1 = client.post(
        f"/api/versions/{v1_id}/approve",
        json={"actor_id": "u_design_lead", "comment": "Layout looks aligned"},
    )
    assert step1.status_code == 200
    assert step1.json()["current_step"] == "BRAND_MANAGER"

    # 4. Reject without comment must fail (400)
    empty_rej = client.post(
        f"/api/versions/{v1_id}/reject",
        json={"actor_id": "u_brand_mgr", "comment": "   "},
    )
    assert empty_rej.status_code == 400

    # 5. Brand Manager rejects v1 with comment -> sends back to Design
    rej = client.post(
        f"/api/versions/{v1_id}/reject",
        json={"actor_id": "u_brand_mgr", "comment": "MRP shows Rs 499 instead of Rs 449"},
    )
    assert rej.status_code == 200
    rej_data = rej.json()
    assert rej_data["status"] == "CHANGES_REQUESTED"
    assert rej_data["current_step"] is None
    assert "Designer" in rej_data["waiting_on"]
    assert rej_data["approval_steps"][1]["status"] == "REJECTED"
    assert rej_data["approval_steps"][1]["duration_seconds"] is not None

    # 6. Export v1 CSV report
    csv_resp = client.get(f"/api/versions/{v1_id}/export.csv")
    assert csv_resp.status_code == 200
    parsed_csv = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert any(r["error_type"] == "MRP_MISMATCH" for r in parsed_csv)

    # 7. Upload A02_v2 -> restarts at step 1, supersedes v1, NEVER auto-approves even when clean
    v2_bytes = (ARTWORKS_DIR / "A02_v2_Rosemary_Hair_Growth_Oil.png").read_bytes()
    resp_v2 = client.post(
        "/api/artworks/upload",
        data={"uploaded_by": "u_designer", "family_id": fam_id},
        files={"file": ("A02_v2_Rosemary_Hair_Growth_Oil.png", v2_bytes, "image/png")},
    )
    assert resp_v2.status_code == 200
    v2 = resp_v2.json()
    v2_id = v2["id"]
    assert v2["version_number"] == 2
    assert v2["auto_check_clean"] is True
    assert v2["status"] == "IN_REVIEW"  # Hard limit: never auto-marks ready to print
    assert v2["is_final"] is False
    assert v2["current_step"] == "DESIGN_LEAD"

    # v1 is now SUPERSEDED and cannot be acted upon
    assert client.get(f"/api/versions/{v1_id}").json()["status"] == "SUPERSEDED"
    assert client.post(f"/api/versions/{v1_id}/approve", json={"actor_id": "u_design_lead"}).status_code == 409

    # 8. Approve v2 sequentially through all 5 roles
    actors_in_order = [
        ("u_design_lead", "DESIGN_LEAD"),
        ("u_brand_mgr", "BRAND_MANAGER"),
        ("u_regulatory", "REGULATORY"),
        ("u_quality", "QUALITY"),
        ("u_print_vendor", "PRINT_VENDOR"),
    ]
    last_state = None
    for idx, (actor_id, expected_role) in enumerate(actors_in_order):
        r = client.post(
            f"/api/versions/{v2_id}/approve",
            json={"actor_id": actor_id, "comment": f"Approved by {expected_role}"},
        )
        assert r.status_code == 200, r.text
        last_state = r.json()
        if idx < 4:
            assert last_state["status"] == "IN_REVIEW"
            assert last_state["current_step"] == WORKFLOW_STEPS[idx + 1]
        else:
            assert last_state["status"] == "READY_TO_PRINT"
            assert last_state["is_final"] is True
            assert last_state["current_step"] is None

    assert last_state is not None
    assert all(s["status"] == "APPROVED" and s["duration_seconds"] is not None for s in last_state["approval_steps"])

    # 9. Check family history, image fetch, v2 CSV export, and audit integrity
    hist = client.get(f"/api/artworks/{fam_id}").json()
    assert hist["family"]["final_version_id"] == v2_id
    assert hist["family"]["final_version_number"] == 2
    assert hist["audit_integrity"]["valid"] is True

    assert client.get(f"/api/versions/{v2_id}/image").status_code == 200
    csv_v2 = list(csv.DictReader(io.StringIO(client.get(f"/api/versions/{v2_id}/export.csv").text)))
    assert [r["error_type"] for r in csv_v2] == ["NONE"]


def test_uploader_cannot_self_approve_and_single_ready_to_print(tmp_path: Path) -> None:
    """Verify uploader self-approval is blocked (403) and only one version is READY_TO_PRINT."""
    client, db_path = _make_client(tmp_path)
    clean_bytes = (ARTWORKS_DIR / "A01_Red_Vine_Face_Serum.png").read_bytes()

    # Design Lead uploads v1 -> tries to approve their own upload -> 403 Forbidden
    r1 = client.post(
        "/api/artworks/upload",
        data={"uploaded_by": "u_design_lead", "title": "Red Vine Face Serum"},
        files={"file": ("A01_Red_Vine_Face_Serum.png", clean_bytes, "image/png")},
    )
    assert r1.status_code == 200
    v1 = r1.json()
    fam_id = v1["family_id"]

    self_approve = client.post(
        f"/api/versions/{v1['id']}/approve",
        json={"actor_id": "u_design_lead", "comment": "Self approving"},
    )
    assert self_approve.status_code == 403
    assert "own artwork" in self_approve.json()["detail"].lower()

    # Upload v2 as u_designer and take through all 5 steps -> READY_TO_PRINT
    r2 = client.post(
        "/api/artworks/upload",
        data={"uploaded_by": "u_designer", "family_id": fam_id},
        files={"file": ("A01_v2.png", clean_bytes, "image/png")},
    )
    v2_id = r2.json()["id"]
    for actor in ["u_design_lead", "u_brand_mgr", "u_regulatory", "u_quality", "u_print_vendor"]:
        assert client.post(f"/api/versions/{v2_id}/approve", json={"actor_id": actor}).status_code == 200

    # Upload v3 as u_designer and take through all 5 steps -> v2 becomes SUPERSEDED, only v3 is READY_TO_PRINT
    r3 = client.post(
        "/api/artworks/upload",
        data={"uploaded_by": "u_designer", "family_id": fam_id},
        files={"file": ("A01_v3.png", clean_bytes, "image/png")},
    )
    v3_id = r3.json()["id"]
    assert client.get(f"/api/versions/{v2_id}").json()["status"] == "READY_TO_PRINT"

    for actor in ["u_design_lead", "u_brand_mgr", "u_regulatory", "u_quality", "u_print_vendor"]:
        assert client.post(f"/api/versions/{v3_id}/approve", json={"actor_id": actor}).status_code == 200

    assert client.get(f"/api/versions/{v2_id}").json()["status"] == "SUPERSEDED"
    assert client.get(f"/api/versions/{v3_id}").json()["status"] == "READY_TO_PRINT"

    # Direct DB constraint check: partial unique index blocks a second READY_TO_PRINT row
    conn = get_connection(db_path)
    try:
        try:
            conn.execute(
                "UPDATE artwork_versions SET status = 'READY_TO_PRINT' WHERE id = ?",
                (v2_id,),
            )
            raise AssertionError("Partial unique index should have rejected second READY_TO_PRINT")
        except sqlite3.IntegrityError:
            pass
    finally:
        conn.close()


def test_audit_log_immutability_and_tamper_detection(tmp_path: Path) -> None:
    """Verify DB triggers block edits/deletes and hash-chain verification catches silent tampering."""
    client, db_path = _make_client(tmp_path)
    clean_bytes = (ARTWORKS_DIR / "A08_Hyaluronic_Moisturiser.png").read_bytes()

    v1 = client.post(
        "/api/artworks/upload",
        data={"uploaded_by": "u_designer"},
        files={"file": ("A08_Hyaluronic_Moisturiser.png", clean_bytes, "image/png")},
    ).json()
    client.post(f"/api/versions/{v1['id']}/approve", json={"actor_id": "u_design_lead", "comment": "OK"})

    assert client.get("/api/audit/verify").json()["valid"] is True

    conn = get_connection(db_path)
    try:
        # 1. SQLite triggers reject UPDATE and DELETE
        try:
            conn.execute("UPDATE audit_events SET comment = 'Tampered' WHERE seq_no = 1")
            raise AssertionError("UPDATE trigger did not block audit edit")
        except sqlite3.DatabaseError as exc:
            assert "append-only" in str(exc)

        try:
            conn.execute("DELETE FROM audit_events WHERE seq_no = 1")
            raise AssertionError("DELETE trigger did not block audit delete")
        except sqlite3.DatabaseError as exc:
            assert "append-only" in str(exc)

        # 2. Simulate an attacker bypassing triggers directly on the DB file -> hash verification detects it!
        conn.execute("DROP TRIGGER trg_audit_no_update")
        conn.execute("UPDATE audit_events SET comment = 'Quietly altered approval' WHERE seq_no = 3")
        conn.commit()

        result = verify_audit_chain(conn)
        assert result["valid"] is False
        assert result["broken_seq_no"] == 3
    finally:
        conn.close()


def test_spa_serving_and_demo_endpoint(tmp_path: Path) -> None:
    """Verify compiled React SPA is served by FastAPI and demo seed endpoint is idempotent."""
    client, _ = _make_client(tmp_path)

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "PackGuard" in root_resp.text

    demo1 = client.post("/api/demo/load-sample")
    assert demo1.status_code == 200
    data1 = demo1.json()
    assert len(data1["versions"]) == 2
    assert data1["versions"][0]["version_number"] == 2
    assert data1["versions"][0]["status"] == "IN_REVIEW"
    assert data1["versions"][1]["version_number"] == 1
    assert data1["versions"][1]["status"] == "SUPERSEDED"
    assert data1["versions"][1]["approval_steps"][1]["status"] == "REJECTED"

    # Idempotent repeat call returns same family without duplicating
    demo2 = client.post("/api/demo/load-sample")
    assert demo2.status_code == 200
    assert demo2.json()["family"]["id"] == data1["family"]["id"]

