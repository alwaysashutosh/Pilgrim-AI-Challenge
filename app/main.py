"""FastAPI application exposing artwork inspection, 5-step approval workflow, and audit endpoints."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.audit import verify_audit_chain
from app.db import DEFAULT_DB_PATH, DEFAULT_UPLOADS_DIR, get_connection, init_db
from app.master import RULE_DESCRIPTIONS
from app.workflow import (
    WorkflowError,
    approve_version,
    export_version_csv,
    get_family_history,
    get_version_detail,
    list_families,
    reject_version,
    upload_artwork_version,
)


class DecisionRequest(BaseModel):
    actor_id: str
    comment: Optional[str] = None


class RejectRequest(BaseModel):
    actor_id: str
    comment: str


def create_app(
    db_path: Optional[Path] = None,
    uploads_dir: Optional[Path] = None,
) -> FastAPI:
    """Application factory supporting isolated DB/upload paths for testing and deployment."""
    resolved_db = db_path or DEFAULT_DB_PATH
    resolved_uploads = uploads_dir or DEFAULT_UPLOADS_DIR

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(db_path=resolved_db, uploads_dir=resolved_uploads)
        app.state.db_path = resolved_db
        app.state.uploads_dir = resolved_uploads
        yield

    application = FastAPI(
        title="Pack Artwork Checker & Version Tracker",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.db_path = resolved_db
    application.state.uploads_dir = resolved_uploads

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def get_db(request: Request):
        conn = get_connection(request.app.state.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @application.exception_handler(WorkflowError)
    async def workflow_error_handler(_: Request, exc: WorkflowError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @application.get("/api/health")
    def health(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
        integrity = verify_audit_chain(conn)
        return {"status": "ok", "audit_integrity": integrity}

    @application.get("/api/users")
    def get_users(conn: sqlite3.Connection = Depends(get_db)) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT id, name, role FROM users ORDER BY rowid ASC").fetchall()
        return [dict(r) for r in rows]

    @application.get("/api/products")
    def get_products(conn: sqlite3.Connection = Depends(get_db)) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT * FROM products ORDER BY product_code ASC").fetchall()
        return [
            {
                "product_code": r["product_code"],
                "product_name": r["product_name"],
                "variant": r["variant"],
                "net_quantity": r["net_quantity"],
                "mrp_inr": r["mrp_inr"],
                "ingredients_in_order": json.loads(r["ingredients_json"]),
                "approved_claims": json.loads(r["approved_claims_json"]),
            }
            for r in rows
        ]

    @application.get("/api/rules")
    def get_rules() -> dict[str, str]:
        return RULE_DESCRIPTIONS

    @application.get("/api/artworks")
    def get_artworks(conn: sqlite3.Connection = Depends(get_db)) -> list[dict[str, Any]]:
        return list_families(conn)

    @application.get("/api/artworks/{family_id}")
    def get_artwork_detail(family_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
        return get_family_history(conn, family_id)

    @application.post("/api/artworks/upload")
    async def upload_artwork(
        request: Request,
        file: UploadFile = File(...),
        uploaded_by: str = Form("u_designer"),
        family_id: Optional[str] = Form(None),
        title: Optional[str] = Form(None),
        product_code: Optional[str] = Form(None),
        artwork_label: Optional[str] = Form(None),
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict[str, Any]:
        ext = Path(file.filename or "").suffix.lower()
        if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise HTTPException(status_code=400, detail="Unsupported image format. Please upload PNG, JPG, or WEBP.")
        content = await file.read()
        if len(content) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Image exceeds 15 MB upload limit.")

        return upload_artwork_version(
            conn,
            image_bytes=content,
            filename=file.filename or "artwork.png",
            uploaded_by=uploaded_by,
            uploads_dir=request.app.state.uploads_dir,
            family_id=family_id or None,
            title=title or None,
            product_code=product_code or None,
            artwork_label=artwork_label or None,
        )

    @application.get("/api/versions/{version_id}")
    def get_version(version_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
        return get_version_detail(conn, version_id)

    @application.post("/api/versions/{version_id}/approve")
    def approve_step(
        version_id: str,
        body: DecisionRequest,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict[str, Any]:
        return approve_version(conn, version_id=version_id, actor_id=body.actor_id, comment=body.comment)

    @application.post("/api/versions/{version_id}/reject")
    def reject_step(
        version_id: str,
        body: RejectRequest,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict[str, Any]:
        return reject_version(conn, version_id=version_id, actor_id=body.actor_id, comment=body.comment)

    @application.get("/api/versions/{version_id}/export.csv")
    def export_csv(version_id: str, conn: sqlite3.Connection = Depends(get_db)) -> PlainTextResponse:
        csv_text, fname = export_version_csv(conn, version_id)
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @application.get("/api/versions/{version_id}/export.json")
    def export_json(version_id: str, conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
        return get_version_detail(conn, version_id)

    @application.get("/api/versions/{version_id}/image")
    def get_version_image(
        version_id: str,
        request: Request,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> FileResponse:
        ver = get_version_detail(conn, version_id)
        img_path = Path(request.app.state.uploads_dir) / ver["image_filename"]
        if not img_path.exists():
            raise HTTPException(status_code=404, detail="Artwork image file not found")
        return FileResponse(str(img_path))

    @application.get("/api/audit/verify")
    def audit_verify(conn: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
        return verify_audit_chain(conn)

    @application.post("/api/demo/load-sample")
    def load_sample_demo(
        request: Request,
        conn: sqlite3.Connection = Depends(get_db),
    ) -> dict[str, Any]:
        """Seed an A02 v1 (rejected) -> A02_v2 (in review) sample workflow for quick exploration."""
        existing = conn.execute(
            "SELECT id FROM artwork_families WHERE title = 'Rosemary Hair Growth Oil (Demo A02)'"
        ).fetchone()
        if existing:
            return get_family_history(conn, str(existing["id"]))

        artworks_dir = Path(__file__).resolve().parent.parent / "data" / "artworks"
        v1_path = artworks_dir / "A02_Rosemary_Hair_Growth_Oil.png"
        v2_path = artworks_dir / "A02_v2_Rosemary_Hair_Growth_Oil.png"
        if not v1_path.exists() or not v2_path.exists():
            raise HTTPException(status_code=404, detail="Sample artwork files not found in data/artworks")

        v1 = upload_artwork_version(
            conn,
            image_bytes=v1_path.read_bytes(),
            filename=v1_path.name,
            uploaded_by="u_designer",
            uploads_dir=request.app.state.uploads_dir,
            title="Rosemary Hair Growth Oil (Demo A02)",
            artwork_label="A02",
        )
        approve_version(
            conn,
            version_id=v1["id"],
            actor_id="u_design_lead",
            comment="Visual hierarchy approved; forwarding for pricing/brand check.",
        )
        reject_version(
            conn,
            version_id=v1["id"],
            actor_id="u_brand_mgr",
            comment="Rejected: MRP on back panel is Rs 499 instead of master Rs 449 (Rule 1.3).",
        )
        upload_artwork_version(
            conn,
            image_bytes=v2_path.read_bytes(),
            filename=v2_path.name,
            uploaded_by="u_designer",
            uploads_dir=request.app.state.uploads_dir,
            family_id=v1["family_id"],
            artwork_label="A02_v2",
        )
        return get_family_history(conn, v1["family_id"])

    # Serve compiled React SPA in single-container production mode if present
    frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if frontend_dist.exists():
        assets_dir = frontend_dist / "assets"
        if assets_dir.exists():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @application.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found")
            candidate = frontend_dist / full_path
            if full_path and candidate.exists() and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(frontend_dist / "index.html"))

    return application


app = create_app()
