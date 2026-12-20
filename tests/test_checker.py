"""Phase 1 unit and regression tests for artwork checker and CSV output."""

from __future__ import annotations

import csv
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.checker import check_artwork
from app.cli import export_batch_csv
from app.master import load_product_master

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTWORKS_DIR = PROJECT_ROOT / "data" / "artworks"
OUTPUT_CSV = PROJECT_ROOT / "output" / "check_results.csv"


def _render_synthetic_pack(
    out_path: Path,
    *,
    product_name: str = "Red Vine Face Serum",
    variant: str = "with Resveratrol & Niacinamide",
    claims: list[str] | None = None,
    front_qty: str = "30 ml",
    back_qty: str = "30 ml",
    mrp_text: str = "MRP ₹649 (Inclusive of all taxes)",
    expiry_text: str = "Expiry: 10/2028",
    ingredients: str = (
        "Aqua, Glycerin, Niacinamide, Vitis Vinifera (Red Vine) Extract, "
        "Resveratrol, Sodium Hyaluronate, Phenoxyethanol, Ethylhexylglycerin."
    ),
    qty_font_size: int = 16,
) -> Path:
    """Render an unseen dual-panel PNG artwork to test generalization."""
    img = Image.new("RGB", (1200, 900), (247, 244, 240))
    draw = ImageDraw.Draw(img)

    try:
        title_font = ImageFont.truetype("arial.ttf", 38)
        body_font = ImageFont.truetype("arial.ttf", 16)
        head_font = ImageFont.truetype("arialbd.ttf", 16)
        qty_font = ImageFont.truetype("arial.ttf", qty_font_size)
    except OSError:
        title_font = ImageFont.load_default()
        body_font = ImageFont.load_default()
        head_font = ImageFont.load_default()
        qty_font = ImageFont.load_default()

    # Divider line between front & back panels
    draw.line([(600, 20), (600, 880)], fill=(150, 150, 150), width=2)

    # FRONT panel
    draw.text((50, 180), product_name, fill=(25, 25, 25), font=title_font)
    draw.text((50, 240), variant, fill=(60, 60, 60), font=body_font)
    y = 310
    for c in (claims if claims is not None else ["Boosts radiance", "Works for every skin type"]):
        draw.text((50, y), f"• {c}", fill=(30, 30, 30), font=body_font)
        y += 34
    draw.text((50, 780), front_qty, fill=(30, 30, 30), font=body_font)

    # BACK panel
    draw.text((640, 60), "DIRECTIONS", fill=(20, 20, 20), font=head_font)
    draw.text((640, 88), "Apply 2-3 drops daily on clean skin.", fill=(30, 30, 30), font=body_font)

    import textwrap

    draw.text((640, 140), "INGREDIENTS", fill=(20, 20, 20), font=head_font)
    ing_y = 170
    for wrapped_line in textwrap.wrap(ingredients, width=48):
        draw.text((640, ing_y), wrapped_line, fill=(30, 30, 30), font=body_font)
        ing_y += 22

    draw.text((640, 245), "CAUTION", fill=(20, 20, 20), font=head_font)
    draw.text((640, 275), "For external use only. Avoid contact with eyes.", fill=(30, 30, 30), font=body_font)

    draw.text((640, 340), f"Net Qty: {back_qty}", fill=(20, 20, 20), font=qty_font)
    draw.text((640, 375), mrp_text, fill=(20, 20, 20), font=body_font)
    draw.text((640, 410), "Batch No.: UNSEEN01", fill=(20, 20, 20), font=body_font)
    draw.text((640, 445), "Mfg. Date: 11/2026", fill=(20, 20, 20), font=body_font)
    draw.text((640, 480), expiry_text, fill=(20, 20, 20), font=body_font)

    draw.text(
        (640, 540),
        "Manufactured by: Sunline Cosmetics Pvt. Ltd., Taloja 410208",
        fill=(30, 30, 30),
        font=body_font,
    )
    draw.text((640, 575), "Mfg. Lic. No.: MH/COS/2024/1187", fill=(30, 30, 30), font=body_font)
    draw.text((640, 610), "Customer care: care@example.com | 1800-000-0000", fill=(30, 30, 30), font=body_font)

    img.save(out_path)
    return out_path


def test_dataset_a01_to_a12_and_v2() -> None:
    """Verify accuracy on all 13 provided artworks and output CSV schema."""
    rows = export_batch_csv(artworks_dir=ARTWORKS_DIR, output_csv=OUTPUT_CSV, include_versions=False)
    assert OUTPUT_CSV.exists()

    with OUTPUT_CSV.open("r", encoding="utf-8", newline="") as fh:
        reader = list(csv.DictReader(fh))
    assert len(reader) == len(rows)

    by_art: dict[str, list[dict[str, str]]] = {}
    for row in reader:
        assert set(row.keys()) == {"artwork", "error_type", "detail"}
        assert re.fullmatch(r"[A-Z0-9_]+", row["error_type"]), f"Invalid error_type: {row['error_type']}"
        assert "[Rule" in row["detail"] or "[Rules" in row["detail"]
        by_art.setdefault(row["artwork"], []).append(row)

    # All 12 numbered artworks present
    assert sorted(by_art.keys()) == [f"A{i:02d}" for i in range(1, 13)]

    # Clean artworks must have exactly NONE
    for clean_id in ("A01", "A08", "A12"):
        assert [r["error_type"] for r in by_art[clean_id]] == ["NONE"], f"False alarm on {clean_id}: {by_art[clean_id]}"

    # Known defective artworks
    assert "MRP_MISMATCH" in {r["error_type"] for r in by_art["A02"]}
    assert "MISSING_NET_QUANTITY" in {r["error_type"] for r in by_art["A03"]}
    assert {"FORBIDDEN_MEDICAL_CLAIM", "FORBIDDEN_ABSOLUTE_CLAIM"} <= {r["error_type"] for r in by_art["A04"]}
    assert "MISSING_INGREDIENT" in {r["error_type"] for r in by_art["A05"]}
    assert {"MISSING_BATCH_NUMBER", "MISSING_EXPIRY_DATE"} <= {r["error_type"] for r in by_art["A06"]}
    assert [r["error_type"] for r in by_art["A07"]].count("SPELLING_ERROR") == 3
    assert "INVALID_NET_QUANTITY_UNIT" in {r["error_type"] for r in by_art["A09"]}
    assert {"MISSING_MANUFACTURER_DETAILS", "MISSING_MFG_LICENCE", "MISSING_CUSTOMER_CARE"} <= {
        r["error_type"] for r in by_art["A10"]
    }
    assert {"MISSING_TAX_INCLUSIVE_TEXT", "FONT_SIZE_VIOLATION"} <= {r["error_type"] for r in by_art["A11"]}

    # Revised v2 artwork is clean
    v2_report = check_artwork(ARTWORKS_DIR / "A02_v2_Rosemary_Hair_Growth_Oil.png", artwork_id="A02_v2")
    assert v2_report.is_clean
    assert [f.error_type for f in v2_report.findings] == ["NONE"]


def test_unseen_artwork_generalization(tmp_path: Path) -> None:
    """Verify unseen layout with ₹, 'Expiry:', and paraphrased approved claim passes cleanly."""
    products = load_product_master()
    clean_img = _render_synthetic_pack(tmp_path / "unseen_clean.png")
    report = check_artwork(clean_img, artwork_id="UNSEEN_1", products=products)
    assert report.is_clean, f"Unexpected findings: {report.findings}"


def test_unseen_ingredient_swap_and_small_qty(tmp_path: Path) -> None:
    """Verify unseen defect detection for swapped ingredients (1.11) and undersized Net Qty (2.1)."""
    products = load_product_master()
    swapped = (
        "Glycerin, Aqua, Niacinamide, Vitis Vinifera (Red Vine) Extract, "
        "Resveratrol, Sodium Hyaluronate, Phenoxyethanol, Ethylhexylglycerin."
    )
    bad_img = _render_synthetic_pack(
        tmp_path / "unseen_bad.png",
        ingredients=swapped,
        qty_font_size=8,
        claims=["Miracle skin repair"],
    )
    report = check_artwork(bad_img, artwork_id="UNSEEN_2", products=products)
    err_types = {f.error_type for f in report.findings}
    assert "INGREDIENT_ORDER_MISMATCH" in err_types
    assert "FONT_SIZE_VIOLATION" in err_types
    assert "FORBIDDEN_ABSOLUTE_CLAIM" in err_types
    for f in report.findings:
        assert f.rule_id in {"1.11", "2.1", "3.1", "3.2", "3.3"}
