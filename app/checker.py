"""Core pack artwork compliance engine combining deterministic rules, geometry checks, and AI claim checks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from rapidfuzz import fuzz

from app.claims_ai import evaluate_claims
from app.master import load_product_master
from app.models import CheckFinding, CheckReport, OCRLine, ProductMaster
from app.ocr_engine import extract_ocr_lines


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _norm_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def resolve_product(
    lines: list[OCRLine], products: list[ProductMaster], product_code: Optional[str] = None
) -> Optional[ProductMaster]:
    """Match an artwork to its canonical product_master.csv entry."""
    if product_code:
        for p in products:
            if p.product_code.lower() == product_code.strip().lower():
                return p

    front_lines = [ln for ln in lines if ln.panel in ("FRONT", "SINGLE")]
    # Large display title lines first
    title_candidates = [
        ln.text.strip()
        for ln in front_lines
        if ln.ink_height_px >= 24.0 and _compact(ln.text) not in {"pilgrim"}
    ]
    title_blob = _compact(" ".join(title_candidates))
    full_blob = _compact(" ".join(ln.text for ln in front_lines))

    best_prod: Optional[ProductMaster] = None
    best_score = -1.0
    for p in products:
        p_comp = _compact(p.product_name)
        s1 = fuzz.ratio(title_blob, p_comp) if title_blob else 0.0
        s2 = fuzz.partial_ratio(p_comp, full_blob) if full_blob else 0.0
        score = max(s1, s2 * 0.95)
        if score > best_score:
            best_score = score
            best_prod = p

    return best_prod if best_score >= 65.0 else None


def _find_section_ranges(
    back_lines: list[OCRLine],
) -> tuple[dict[str, tuple[int, OCRLine]], list[CheckFinding]]:
    """Locate DIRECTIONS, INGREDIENTS, and CAUTION headings and detect heading typos (Rule 2.2)."""
    targets = ["DIRECTIONS", "INGREDIENTS", "CAUTION"]
    found: dict[str, tuple[int, OCRLine]] = {}
    heading_findings: list[CheckFinding] = []

    for idx, ln in enumerate(back_lines):
        txt = ln.text.strip()
        clean_upper = re.sub(r"[^A-Z]", "", txt.upper())
        if not clean_upper or len(txt) > 25:
            continue
        for target in targets:
            if target in found:
                continue
            if clean_upper == target:
                found[target] = (idx, ln)
                break
            # Catch subtle heading typos like DIRECTONS vs DIRECTIONS (Rule 2.2)
            ratio = fuzz.ratio(clean_upper, target)
            if ratio >= 75 and len(clean_upper) >= 5 and txt.isupper():
                found[target] = (idx, ln)
                heading_findings.append(
                    CheckFinding(
                        artwork="",
                        error_type="SPELLING_ERROR",
                        rule_id="2.2",
                        panel=ln.panel,
                        bbox=ln.bbox,
                        source="RULE",
                        detail=f"[Rule 2.2] {ln.panel} panel section heading '{txt}' is misspelled (expected '{target}')",
                    )
                )
                break
    return found, heading_findings


def _extract_section_body(
    back_lines: list[OCRLine],
    start_idx: int,
    stop_indices: set[int],
) -> list[OCRLine]:
    """Collect lines belonging to a back-panel section below its heading."""
    body: list[OCRLine] = []
    for idx in range(start_idx + 1, len(back_lines)):
        if idx in stop_indices:
            break
        ln = back_lines[idx]
        low = ln.text.lower()
        if any(
            k in low
            for k in [
                "net qty",
                "mrp",
                "batch no",
                "mfg. date",
                "mfg date",
                "use before",
                "expiry",
                "manufactured by",
                "marketed by",
                "customer care",
            ]
        ):
            break
        body.append(ln)
    return body


def _parse_qty(text: str) -> Optional[tuple[float, str]]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ml|l|g|kg)\b", text.lower())
    if not m:
        return None
    return float(m.group(1)), m.group(2)


def _check_product_name(
    artwork_id: str, lines: list[OCRLine], product: ProductMaster
) -> list[CheckFinding]:
    """Rules 1.1 & 2.2: Product name presence, master match, and spelling."""
    front_lines = [ln for ln in lines if ln.panel in ("FRONT", "SINGLE")]
    title_lines = [
        ln
        for ln in front_lines
        if ln.ink_height_px >= 24.0
        and _compact(ln.text) not in {"pilgrim"}
        and not re.fullmatch(r"\d+(?:\.\d+)?\s*(?:ml|l|g|kg)", ln.text.replace(" ", ""), re.IGNORECASE)
    ]
    if not title_lines:
        return [
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_PRODUCT_NAME",
                rule_id="1.1",
                panel="FRONT",
                source="RULE",
                detail=f"[Rule 1.1] Product name '{product.product_name}' not found on FRONT panel",
            )
        ]

    detected_title = _norm_spaces(" ".join(ln.text.strip() for ln in title_lines))
    bbox = (
        min(ln.bbox[0] for ln in title_lines),
        min(ln.bbox[1] for ln in title_lines),
        max(ln.bbox[2] for ln in title_lines),
        max(ln.bbox[3] for ln in title_lines),
    )

    if _compact(detected_title) == _compact(product.product_name):
        return []

    # Distinguish subtle spelling typo (Rule 2.2) from wrong product name (Rule 1.1)
    similarity = fuzz.ratio(_compact(detected_title), _compact(product.product_name))
    if similarity >= 80:
        return [
            CheckFinding(
                artwork=artwork_id,
                error_type="SPELLING_ERROR",
                rule_id="2.2",
                panel=title_lines[0].panel,
                bbox=bbox,
                source="RULE",
                detail=f"[Rule 2.2] FRONT panel product name '{detected_title}' has a spelling error (expected '{product.product_name}')",
            )
        ]
    return [
        CheckFinding(
            artwork=artwork_id,
            error_type="PRODUCT_NAME_MISMATCH",
            rule_id="1.1",
            panel=title_lines[0].panel,
            bbox=bbox,
            source="RULE",
            detail=f"[Rule 1.1] FRONT panel product name '{detected_title}' does not match master '{product.product_name}'",
        )
    ]


def _check_net_quantity(
    artwork_id: str, lines: list[OCRLine], product: ProductMaster
) -> tuple[list[CheckFinding], list[OCRLine]]:
    """Rule 1.2: Net quantity value & unit match against product master."""
    findings: list[CheckFinding] = []
    master_parsed = _parse_qty(product.net_quantity)
    assert master_parsed is not None
    m_val, m_unit = master_parsed

    qty_lines: list[tuple[OCRLine, float, str]] = []
    for ln in lines:
        txt = ln.text.strip()
        if ln.panel == "BACK" or ln.panel == "SINGLE":
            if re.search(r"net\s*qty", txt, re.IGNORECASE) or re.fullmatch(
                r"\d+(?:\.\d+)?\s*(?:ml|l|g|kg)", txt.replace(" ", ""), re.IGNORECASE
            ):
                parsed = _parse_qty(txt)
                if parsed:
                    qty_lines.append((ln, parsed[0], parsed[1]))
        elif ln.panel == "FRONT":
            if re.fullmatch(r"\d+(?:\.\d+)?\s*(?:ml|l|g|kg)", txt.replace(" ", ""), re.IGNORECASE):
                parsed = _parse_qty(txt)
                if parsed:
                    qty_lines.append((ln, parsed[0], parsed[1]))

    if not qty_lines:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_NET_QUANTITY",
                rule_id="1.2",
                panel="BACK",
                source="RULE",
                detail=f"[Rule 1.2] Mandatory Net Quantity ('{product.net_quantity}') is missing from the artwork",
            )
        )
        return findings, []

    unit_mismatches: list[tuple[OCRLine, float, str]] = []
    val_mismatches: list[tuple[OCRLine, float, str]] = []
    for ln, val, unit in qty_lines:
        if unit != m_unit:
            unit_mismatches.append((ln, val, unit))
        elif abs(val - m_val) > 1e-6:
            val_mismatches.append((ln, val, unit))

    if unit_mismatches:
        panels = ", ".join(dict.fromkeys(ln.panel for ln, _, _ in unit_mismatches))
        found_str = f"{unit_mismatches[0][1]:g} {unit_mismatches[0][2]}"
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="INVALID_NET_QUANTITY_UNIT",
                rule_id="1.2",
                panel=unit_mismatches[0][0].panel,
                bbox=unit_mismatches[0][0].bbox,
                source="RULE",
                detail=f"[Rule 1.2] Net quantity unit mismatch on {panels} panel(s): found '{found_str}', expected '{product.net_quantity}'",
            )
        )

    if val_mismatches:
        panels = ", ".join(dict.fromkeys(ln.panel for ln, _, _ in val_mismatches))
        found_str = f"{val_mismatches[0][1]:g} {val_mismatches[0][2]}"
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="NET_QUANTITY_MISMATCH",
                rule_id="1.2",
                panel=val_mismatches[0][0].panel,
                bbox=val_mismatches[0][0].bbox,
                source="RULE",
                detail=f"[Rule 1.2] Net quantity value mismatch on {panels} panel(s): found '{found_str}', expected '{product.net_quantity}'",
            )
        )

    return findings, [ln for ln, _, _ in qty_lines]


def _check_mrp_and_tax(
    artwork_id: str, lines: list[OCRLine], product: ProductMaster
) -> tuple[list[CheckFinding], Optional[OCRLine]]:
    """Rules 1.3 & 1.4: MRP match and 'Inclusive of all taxes' proximity."""
    findings: list[CheckFinding] = []
    mrp_line: Optional[OCRLine] = None
    mrp_val: Optional[float] = None

    for ln in lines:
        # Handle OCR quirks like "MRPRs549.00", "MRP Ra 649.00", "MRP ₹499", or "MRP?649" (₹ -> ? in ppocr)
        m = re.search(r"mrp\s*(?:rs\.?|ra\.?|inr|₹|\?)?\s*(\d+(?:\.\d{1,2})?)", ln.text, re.IGNORECASE)
        if m:
            mrp_line = ln
            mrp_val = float(m.group(1))
            break

    if mrp_line is None or mrp_val is None:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_MRP",
                rule_id="1.3",
                panel="BACK",
                source="RULE",
                detail=f"[Rule 1.3] Mandatory MRP ('MRP Rs {product.mrp_inr:g}') is missing from the artwork",
            )
        )
        return findings, None

    if abs(mrp_val - product.mrp_inr) > 0.01:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MRP_MISMATCH",
                rule_id="1.3",
                panel=mrp_line.panel,
                bbox=mrp_line.bbox,
                source="RULE",
                detail=f"[Rule 1.3] {mrp_line.panel} panel MRP '{mrp_val:g}' does not match product master '{product.mrp_inr:g}'",
            )
        )

    # Rule 1.4: "Inclusive of all taxes" next to MRP
    tax_found_near = False
    for ln in lines:
        if ln.panel != mrp_line.panel:
            continue
        low = ln.text.lower()
        # OCR-tolerant check for "inclusive of all taxes"
        has_tax_phrase = bool(
            re.search(r"inclus[il1]ve\s*of\s*a?l{0,2}\s*t[ae]x", low)
            or fuzz.partial_ratio("inclusive of all taxes", low) >= 78
        )
        if has_tax_phrase:
            # Verify spatial proximity to MRP bounding box
            v_dist = abs(ln.bbox[1] - mrp_line.bbox[1])
            if ln is mrp_line or v_dist <= 45:
                tax_found_near = True
                break

    if not tax_found_near:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_TAX_INCLUSIVE_TEXT",
                rule_id="1.4",
                panel=mrp_line.panel,
                bbox=mrp_line.bbox,
                source="RULE",
                detail=f"[Rule 1.4] 'Inclusive of all taxes' text is missing next to MRP on {mrp_line.panel} panel",
            )
        )

    return findings, mrp_line


def _check_mandatory_back_fields(artwork_id: str, lines: list[OCRLine]) -> list[CheckFinding]:
    """Rules 1.5 - 1.10: Batch No., Mfg Date, Expiry, Manufacturer+PIN, Licence, Customer Care."""
    findings: list[CheckFinding] = []
    back_lines = [ln for ln in lines if ln.panel in ("BACK", "SINGLE")]
    joined = "\n".join(ln.text for ln in back_lines)
    joined_compact = re.sub(r"\s+", " ", joined)

    # 1.5 Batch No.
    if not re.search(r"batch\s*no\.?\s*[:\-]?\s*[A-Z0-9][A-Z0-9\-/]{2,}", joined_compact, re.IGNORECASE):
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_BATCH_NUMBER",
                rule_id="1.5",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.5] Mandatory Batch number ('Batch No.') is missing on BACK panel",
            )
        )

    # 1.6 Mfg Date (month and year)
    if not re.search(
        r"(?:mfg\.?\s*date|manufactured\s*on)\s*[:\-]?\s*(?:0?[1-9]|1[0-2]|[a-z]{3,9})[\/\-,\s]+20\d{2}",
        joined_compact,
        re.IGNORECASE,
    ):
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_MFG_DATE",
                rule_id="1.6",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.6] Mandatory Manufacturing date (month and year) is missing on BACK panel",
            )
        )

    # 1.7 Expiry ("Use before" or "Expiry" with month and year)
    if not re.search(
        r"(?:use\s*before|expiry|exp\.?\s*date)\s*[:\-]?\s*(?:0?[1-9]|1[0-2]|[a-z]{3,9})[\/\-,\s]+20\d{2}",
        joined_compact,
        re.IGNORECASE,
    ):
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_EXPIRY_DATE",
                rule_id="1.7",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.7] Mandatory Expiry ('Use before' or 'Expiry' with month and year) is missing on BACK panel",
            )
        )

    # 1.8 Manufacturer name and full address including PIN code
    mfg_idx = next(
        (i for i, ln in enumerate(back_lines) if re.search(r"manufactured\s*by|mfd\.?\s*by", ln.text, re.IGNORECASE)),
        None,
    )
    if mfg_idx is None:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_MANUFACTURER_DETAILS",
                rule_id="1.8",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.8] Mandatory Manufacturer name and full address (with PIN code) are missing on BACK panel",
            )
        )
    else:
        mfg_block_lines = [back_lines[mfg_idx].text]
        for ln in back_lines[mfg_idx + 1 : mfg_idx + 4]:
            if re.search(r"mfg\.?\s*lic|marketed\s*by|customer\s*care", ln.text, re.IGNORECASE):
                break
            mfg_block_lines.append(ln.text)
        mfg_block = " ".join(mfg_block_lines)
        if not re.search(r"\b[1-9]\d{5}\b", mfg_block):
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="INVALID_MANUFACTURER_PIN",
                    rule_id="1.8",
                    panel="BACK",
                    bbox=back_lines[mfg_idx].bbox,
                    source="RULE",
                    detail=f"[Rule 1.8] Manufacturer address is missing a valid 6-digit PIN code: '{mfg_block}'",
                )
            )

    # 1.9 Manufacturing licence number
    if not re.search(
        r"(?:mfg\.?\s*lic\.?\s*no\.?|licence\s*no\.?|license\s*no\.?)\s*[:\-]?\s*[A-Z0-9][A-Z0-9\/\-]{4,}",
        joined_compact,
        re.IGNORECASE,
    ):
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_MFG_LICENCE",
                rule_id="1.9",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.9] Mandatory Manufacturing licence number is missing on BACK panel",
            )
        )

    # 1.10 Customer care details (email or phone)
    cc_line = next(
        (ln for ln in back_lines if re.search(r"customer\s*care", ln.text, re.IGNORECASE)),
        None,
    )
    has_email = bool(re.search(r"[a-z0-9._%+\-<>]+\s*@\s*[a-z0-9.\-]+\.[a-z]{2,}", joined_compact, re.IGNORECASE))
    has_phone = bool(re.search(r"(?:1800[-\s]?\d{3}[-\s]?\d{4}|\+?\d{10,12})", joined_compact))
    if cc_line is None or (not has_email and not has_phone):
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_CUSTOMER_CARE",
                rule_id="1.10",
                panel="BACK",
                bbox=cc_line.bbox if cc_line else None,
                source="RULE",
                detail="[Rule 1.10] Mandatory Customer care details (email or phone) are missing on BACK panel",
            )
        )

    return findings


def _check_ingredients_and_sections(
    artwork_id: str, lines: list[OCRLine], product: ProductMaster
) -> tuple[list[CheckFinding], list[OCRLine]]:
    """Rules 1.11, 1.12, and 2.2 (ingredients completeness, order, spelling, directions & caution)."""
    findings: list[CheckFinding] = []
    back_lines = [ln for ln in lines if ln.panel in ("BACK", "SINGLE")]
    sections, heading_findings = _find_section_ranges(back_lines)
    for hf in heading_findings:
        hf.artwork = artwork_id
        findings.append(hf)

    stop_indices = {idx for idx, _ in sections.values()}

    # Rule 1.12: Directions & Caution
    dir_body = _extract_section_body(back_lines, sections["DIRECTIONS"][0], stop_indices) if "DIRECTIONS" in sections else []
    cau_body = _extract_section_body(back_lines, sections["CAUTION"][0], stop_indices) if "CAUTION" in sections else []
    if not dir_body:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_DIRECTIONS",
                rule_id="1.12",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.12] Mandatory Directions for use section is missing or empty on BACK panel",
            )
        )
    if not cau_body:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_CAUTION",
                rule_id="1.12",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.12] Mandatory Caution section is missing or empty on BACK panel",
            )
        )

    # Rule 1.11 & 2.2: Ingredients list
    if "INGREDIENTS" not in sections:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_INGREDIENTS_SECTION",
                rule_id="1.11",
                panel="BACK",
                source="RULE",
                detail="[Rule 1.11] Mandatory INGREDIENTS section is missing on BACK panel",
            )
        )
        return findings, []

    ing_idx, ing_hdr = sections["INGREDIENTS"]
    ing_body = _extract_section_body(back_lines, ing_idx, stop_indices)
    if not ing_body:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_INGREDIENTS_SECTION",
                rule_id="1.11",
                panel="BACK",
                bbox=ing_hdr.bbox,
                source="RULE",
                detail="[Rule 1.11] INGREDIENTS section has no listed ingredients",
            )
        )
        return findings, []

    ing_bbox = (
        min(ln.bbox[0] for ln in ing_body),
        min(ln.bbox[1] for ln in ing_body),
        max(ln.bbox[2] for ln in ing_body),
        max(ln.bbox[3] for ln in ing_body),
    )

    raw_ing_text = " ".join(ln.text.strip() for ln in ing_body).rstrip(".")
    pack_ingredients = [_norm_spaces(part) for part in raw_ing_text.split(",") if _norm_spaces(part)]

    master_ings = product.ingredients_in_order
    master_compacts = [_compact(m) for m in master_ings]

    matched_master_indices: list[int] = []
    matched_set: set[int] = set()

    for p_ing in pack_ingredients:
        p_comp = _compact(p_ing)
        if p_comp in master_compacts:
            m_idx = master_compacts.index(p_comp)
            matched_master_indices.append(m_idx)
            matched_set.add(m_idx)
            continue

        # Check for spelling mistake against expected master ingredients (Rule 2.2)
        best_m_idx = -1
        best_sim = -1.0
        for m_idx, m_comp in enumerate(master_compacts):
            sim = fuzz.ratio(p_comp, m_comp)
            if sim > best_sim:
                best_sim = sim
                best_m_idx = m_idx

        if best_sim >= 78.0 and best_m_idx >= 0:
            matched_master_indices.append(best_m_idx)
            matched_set.add(best_m_idx)
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="SPELLING_ERROR",
                    rule_id="2.2",
                    panel=ing_body[0].panel,
                    bbox=ing_bbox,
                    source="RULE",
                    detail=f"[Rule 2.2] Ingredient '{p_ing}' on {ing_body[0].panel} panel is misspelled (expected '{master_ings[best_m_idx]}')",
                )
            )
        else:
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="EXTRA_INGREDIENT",
                    rule_id="1.11",
                    panel=ing_body[0].panel,
                    bbox=ing_bbox,
                    source="RULE",
                    detail=f"[Rule 1.11] Unexpected ingredient '{p_ing}' on {ing_body[0].panel} panel not present in product master",
                )
            )

    # Missing ingredients
    missing = [master_ings[i] for i in range(len(master_ings)) if i not in matched_set]
    if missing:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="MISSING_INGREDIENT",
                rule_id="1.11",
                panel=ing_body[0].panel,
                bbox=ing_bbox,
                source="RULE",
                detail=f"[Rule 1.11] Missing ingredient(s) from master list on {ing_body[0].panel} panel: {', '.join(missing)}",
            )
        )

    # Order check (only if 2+ matched)
    if len(matched_master_indices) >= 2 and matched_master_indices != sorted(matched_master_indices):
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="INGREDIENT_ORDER_MISMATCH",
                rule_id="1.11",
                panel=ing_body[0].panel,
                bbox=ing_bbox,
                source="RULE",
                detail=f"[Rule 1.11] Ingredients on {ing_body[0].panel} panel are not in the exact order specified by product master",
            )
        )

    return findings, ing_body


def _check_legibility(
    artwork_id: str,
    mrp_line: Optional[OCRLine],
    qty_lines: list[OCRLine],
    ing_body: list[OCRLine],
) -> list[CheckFinding]:
    """Rule 2.1: MRP and Net Qty must be printed at least as large as the ingredient list text."""
    if not ing_body:
        return []
    findings: list[CheckFinding] = []
    # Median ink height of ingredient body lines
    ing_heights = sorted(ln.ink_height_px for ln in ing_body if ln.ink_height_px > 0)
    if not ing_heights:
        return []
    ing_ref_h = ing_heights[len(ing_heights) // 2]

    # Allow 15% tolerance (0.85) for descender differences (e.g. 'g'/'y'/'p' vs 'Net Qty: 30 ml'),
    # while reliably catching visibly smaller print (e.g. A11 MRP ink_h=5px vs ing_h=13px).
    min_allowed = ing_ref_h * 0.85

    if mrp_line is not None and mrp_line.ink_height_px < min_allowed:
        findings.append(
            CheckFinding(
                artwork=artwork_id,
                error_type="FONT_SIZE_VIOLATION",
                rule_id="2.1",
                panel=mrp_line.panel,
                bbox=mrp_line.bbox,
                source="GEOMETRY",
                detail=(
                    f"[Rule 2.1] {mrp_line.panel} panel MRP text height ({mrp_line.ink_height_px:.1f}px) "
                    f"is smaller than ingredient list text height ({ing_ref_h:.1f}px)"
                ),
            )
        )

    # Check primary declaration Net Qty (prefer BACK panel if present)
    back_qtys = [ln for ln in qty_lines if ln.panel in ("BACK", "SINGLE")]
    qty_to_check = back_qtys if back_qtys else qty_lines
    for qln in qty_to_check:
        if qln.ink_height_px < min_allowed:
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="FONT_SIZE_VIOLATION",
                    rule_id="2.1",
                    panel=qln.panel,
                    bbox=qln.bbox,
                    source="GEOMETRY",
                    detail=(
                        f"[Rule 2.1] {qln.panel} panel Net Quantity text height ({qln.ink_height_px:.1f}px) "
                        f"is smaller than ingredient list text height ({ing_ref_h:.1f}px)"
                    ),
                )
            )
            break

    return findings


def check_artwork(
    image_path: str | Path,
    artwork_id: Optional[str] = None,
    products: Optional[list[ProductMaster]] = None,
    product_code: Optional[str] = None,
) -> CheckReport:
    """Run the full end-to-end automated artwork compliance pipeline on a single image."""
    path = Path(image_path)
    art_id = artwork_id or path.stem.split("_")[0]
    master_list = products if products is not None else load_product_master()

    ocr_lines, _ = extract_ocr_lines(path)
    product = resolve_product(ocr_lines, master_list, product_code=product_code)

    if product is None:
        finding = CheckFinding(
            artwork=art_id,
            error_type="UNKNOWN_PRODUCT",
            rule_id="1.1",
            panel="FRONT",
            source="RULE",
            detail="[Rule 1.1] Could not match artwork product name against product_master.csv",
        )
        return CheckReport(
            artwork_id=art_id,
            image_path=str(path),
            ocr_lines=ocr_lines,
            findings=[finding],
            is_clean=False,
        )

    findings: list[CheckFinding] = []
    findings.extend(_check_product_name(art_id, ocr_lines, product))

    qty_findings, qty_lines = _check_net_quantity(art_id, ocr_lines, product)
    findings.extend(qty_findings)

    mrp_findings, mrp_line = _check_mrp_and_tax(art_id, ocr_lines, product)
    findings.extend(mrp_findings)

    findings.extend(_check_mandatory_back_fields(art_id, ocr_lines))

    ing_findings, ing_body = _check_ingredients_and_sections(art_id, ocr_lines, product)
    findings.extend(ing_findings)

    findings.extend(_check_legibility(art_id, mrp_line, qty_lines, ing_body))

    claim_findings, ai_mode = evaluate_claims(art_id, ocr_lines, product)
    findings.extend(claim_findings)

    is_clean = len(findings) == 0
    if is_clean:
        findings = [
            CheckFinding(
                artwork=art_id,
                error_type="NONE",
                rule_id="ALL",
                severity="INFO",
                source="RULE",
                detail="[Rules 1.1-3.3] No compliance issues found",
            )
        ]

    return CheckReport(
        artwork_id=art_id,
        image_path=str(path),
        matched_product_code=product.product_code,
        matched_product_name=product.product_name,
        ocr_lines=ocr_lines,
        findings=findings,
        is_clean=is_clean,
        engine_notes=[f"claims_engine={ai_mode}"],
    )
