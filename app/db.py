"""SQLite persistence layer with WAL mode, partial unique constraints, and audit triggers."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Iterator

from app.master import load_product_master

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORAGE_DIR = Path(os.getenv("STORAGE_DIR", str(PROJECT_ROOT / "storage")))
DEFAULT_DB_PATH = Path(os.getenv("DB_PATH", str(DEFAULT_STORAGE_DIR / "app.db")))
DEFAULT_UPLOADS_DIR = Path(os.getenv("UPLOADS_DIR", str(DEFAULT_STORAGE_DIR / "uploads")))

WORKFLOW_STEPS: list[str] = [
    "DESIGN_LEAD",
    "BRAND_MANAGER",
    "REGULATORY",
    "QUALITY",
    "PRINT_VENDOR",
]

ROLE_LABELS: dict[str, str] = {
    "DESIGNER": "Designer",
    "DESIGN_LEAD": "Design lead",
    "BRAND_MANAGER": "Brand manager",
    "REGULATORY": "Regulatory",
    "QUALITY": "Quality",
    "PRINT_VENDOR": "Print vendor",
}

DEMO_USERS: list[dict[str, str]] = [
    {"id": "u_designer", "name": "Aarav (Designer)", "role": "DESIGNER"},
    {"id": "u_design_lead", "name": "Meera (Design Lead)", "role": "DESIGN_LEAD"},
    {"id": "u_brand_mgr", "name": "Rohan (Brand Manager)", "role": "BRAND_MANAGER"},
    {"id": "u_regulatory", "name": "Dr. Kavita (Regulatory)", "role": "REGULATORY"},
    {"id": "u_quality", "name": "Vikram (Quality)", "role": "QUALITY"},
    {"id": "u_print_vendor", "name": "Suresh (Print Vendor)", "role": "PRINT_VENDOR"},
]


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with WAL, foreign keys, and busy timeout."""
    target = db_path or DEFAULT_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db(db_path: Path | None = None, uploads_dir: Path | None = None) -> Path:
    """Create schema, immutability triggers, partial unique index, and seed baseline data."""
    target = db_path or DEFAULT_DB_PATH
    up_dir = uploads_dir or DEFAULT_UPLOADS_DIR
    up_dir.mkdir(parents=True, exist_ok=True)

    conn = get_connection(target)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                product_code TEXT PRIMARY KEY,
                product_name TEXT NOT NULL,
                variant TEXT NOT NULL,
                net_quantity TEXT NOT NULL,
                mrp_inr REAL NOT NULL,
                ingredients_json TEXT NOT NULL,
                approved_claims_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS artwork_families (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                product_code TEXT,
                latest_version_number INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS artwork_versions (
                id TEXT PRIMARY KEY,
                family_id TEXT NOT NULL REFERENCES artwork_families(id),
                version_number INTEGER NOT NULL,
                artwork_label TEXT NOT NULL,
                image_filename TEXT NOT NULL,
                image_sha256 TEXT NOT NULL,
                matched_product_code TEXT,
                matched_product_name TEXT,
                uploaded_by TEXT NOT NULL REFERENCES users(id),
                uploaded_at TEXT NOT NULL,
                status TEXT NOT NULL, -- IN_REVIEW | CHANGES_REQUESTED | READY_TO_PRINT | SUPERSEDED
                current_step TEXT,    -- DESIGN_LEAD | BRAND_MANAGER | REGULATORY | QUALITY | PRINT_VENDOR | NULL
                step_started_at TEXT,
                completed_at TEXT,
                auto_check_clean INTEGER NOT NULL DEFAULT 0,
                engine_notes_json TEXT NOT NULL DEFAULT '[]',
                UNIQUE(family_id, version_number)
            );

            -- Hard database guarantee: only one version per artwork family can be READY_TO_PRINT at a time
            CREATE UNIQUE INDEX IF NOT EXISTS idx_one_ready_to_print
            ON artwork_versions(family_id)
            WHERE status = 'READY_TO_PRINT';

            CREATE TABLE IF NOT EXISTS check_findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version_id TEXT NOT NULL REFERENCES artwork_versions(id),
                artwork TEXT NOT NULL,
                error_type TEXT NOT NULL,
                rule_id TEXT NOT NULL,
                detail TEXT NOT NULL,
                panel TEXT,
                bbox_json TEXT,
                severity TEXT NOT NULL,
                source TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS approval_steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version_id TEXT NOT NULL REFERENCES artwork_versions(id),
                step_order INTEGER NOT NULL,
                step_role TEXT NOT NULL,
                status TEXT NOT NULL, -- PENDING | WAITING | APPROVED | REJECTED | SKIPPED
                started_at TEXT,
                acted_at TEXT,
                duration_seconds REAL,
                actor_id TEXT REFERENCES users(id),
                actor_name TEXT,
                comment TEXT,
                UNIQUE(version_id, step_order)
            );

            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                seq_no INTEGER NOT NULL UNIQUE,
                family_id TEXT NOT NULL,
                version_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                actor_name TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                step_name TEXT,
                comment TEXT,
                step_duration_sec REAL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL
            );

            -- Database-level tamper protection on append-only audit log
            CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
            BEFORE UPDATE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'audit_events is append-only: updates are forbidden');
            END;

            CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
            BEFORE DELETE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'audit_events is append-only: deletes are forbidden');
            END;
            """
        )

        # Seed demo users idempotently
        for u in DEMO_USERS:
            conn.execute(
                "INSERT OR IGNORE INTO users (id, name, role) VALUES (?, ?, ?)",
                (u["id"], u["name"], u["role"]),
            )

        # Seed product master idempotently
        import json

        for p in load_product_master():
            conn.execute(
                """
                INSERT OR REPLACE INTO products
                (product_code, product_name, variant, net_quantity, mrp_inr, ingredients_json, approved_claims_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p.product_code,
                    p.product_name,
                    p.variant,
                    p.net_quantity,
                    p.mrp_inr,
                    json.dumps(p.ingredients_in_order),
                    json.dumps(p.approved_claims),
                ),
            )

        conn.commit()
    finally:
        conn.close()
    return target
