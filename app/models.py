"""Pydantic data models for artwork OCR lines, master records, findings, and reports."""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


PanelName = Literal["FRONT", "BACK", "SINGLE"]


class ProductMaster(BaseModel):
    """Canonical product specification loaded from product_master.csv."""

    product_code: str
    product_name: str
    variant: str
    net_quantity: str
    mrp_inr: float
    ingredients_in_order: list[str]
    approved_claims: list[str]


class OCRLine(BaseModel):
    """Single recognized text line with panel coordinates and ink-height geometry."""

    text: str
    confidence: float
    panel: PanelName
    bbox: tuple[int, int, int, int]  # x1, y1, x2, y2 in full-image coordinates
    box_height_px: float
    ink_height_px: float


class CheckFinding(BaseModel):
    """Single compliance issue (or NONE summary) tied to a specific rule ID."""

    artwork: str
    error_type: str
    rule_id: str = Field(..., min_length=1, description="Rule reference from data/rules.md, e.g. 1.2")
    detail: str
    panel: Optional[PanelName] = None
    bbox: Optional[tuple[int, int, int, int]] = None
    severity: Literal["ERROR", "WARNING", "INFO"] = "ERROR"
    source: Literal["RULE", "GEOMETRY", "AI"] = "RULE"


class CheckReport(BaseModel):
    """Full automated inspection result for an artwork image."""

    artwork_id: str
    image_path: str
    matched_product_code: Optional[str] = None
    matched_product_name: Optional[str] = None
    ocr_lines: list[OCRLine] = Field(default_factory=list)
    findings: list[CheckFinding] = Field(default_factory=list)
    is_clean: bool = False
    engine_notes: list[str] = Field(default_factory=list)
