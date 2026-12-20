"""Load product master CSV and rule metadata."""

from __future__ import annotations

import csv
from pathlib import Path

from app.models import ProductMaster

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

RULE_DESCRIPTIONS: dict[str, str] = {
    "1.1": "Product name must match the product master",
    "1.2": "Net quantity (number + unit: ml/l for liquids, g/kg for creams/gels/solids) must match master",
    "1.3": "MRP written as 'MRP Rs X' (or ₹X) must match the product master",
    "1.4": "'Inclusive of all taxes' must appear next to the MRP",
    "1.5": "Batch number labelled 'Batch No.' must be present",
    "1.6": "Manufacturing date (month and year) must be present",
    "1.7": "Expiry ('Use before' or 'Expiry' with month and year) must be present",
    "1.8": "Manufacturer name and full address including PIN code must be present",
    "1.9": "Manufacturing licence number must be present",
    "1.10": "Customer care details (email or phone) must be present",
    "1.11": "Full ingredient list must include every master ingredient in the same order",
    "1.12": "Directions for use and cautions must be present",
    "2.1": "MRP and net quantity must be printed at least as large as the ingredient list text",
    "2.2": "Spelling of product name, ingredient names, and section headings must be correct",
    "3.1": "Only approved claims (or semantically equivalent wording) may appear",
    "3.2": "Medical or therapeutic words are never allowed unless explicitly approved",
    "3.3": "Absolute or guarantee words (100%, guaranteed, permanent, instant results, miracle) are never allowed",
}


def load_product_master(csv_path: Path | None = None) -> list[ProductMaster]:
    """Read product_master.csv into validated ProductMaster objects."""
    path = csv_path or (DEFAULT_DATA_DIR / "product_master.csv")
    products: list[ProductMaster] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            ingredients = [item.strip() for item in row["ingredients_in_order"].split(";") if item.strip()]
            claims = [item.strip() for item in row["approved_claims"].split(";") if item.strip()]
            products.append(
                ProductMaster(
                    product_code=row["product_code"].strip(),
                    product_name=row["product_name"].strip(),
                    variant=row["variant"].strip(),
                    net_quantity=row["net_quantity"].strip(),
                    mrp_inr=float(row["mrp_inr"].strip()),
                    ingredients_in_order=ingredients,
                    approved_claims=claims,
                )
            )
    return products
