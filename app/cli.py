"""CLI runner to check artworks and export output/check_results.csv."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path

from app.checker import check_artwork
from app.master import load_product_master

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARTWORKS_DIR = PROJECT_ROOT / "data" / "artworks"
DEFAULT_OUTPUT_CSV = PROJECT_ROOT / "output" / "check_results.csv"


def _numbered_artwork_id(path: Path) -> str | None:
    """Match primary numbered artworks A01..A12 (excluding versioned revisions like A02_v2)."""
    m = re.match(r"^(A\d{2})_(?!v\d+_)", path.name)
    return m.group(1) if m else None


def export_batch_csv(
    artworks_dir: Path = DEFAULT_ARTWORKS_DIR,
    output_csv: Path = DEFAULT_OUTPUT_CSV,
    include_versions: bool = False,
) -> list[tuple[str, str, str]]:
    """Run checks on numbered artworks A01-A12 and write output/check_results.csv."""
    products = load_product_master()
    rows: list[tuple[str, str, str]] = []

    image_paths = sorted(artworks_dir.glob("*.png"))
    for path in image_paths:
        art_id = _numbered_artwork_id(path)
        if art_id is None:
            if not include_versions:
                continue
            m = re.match(r"^(A\d{2}_v\d+)_", path.name)
            art_id = m.group(1) if m else path.stem

        report = check_artwork(path, artwork_id=art_id, products=products)
        for f in report.findings:
            rows.append((f.artwork, f.error_type, f.detail))

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["artwork", "error_type", "detail"])
        writer.writerows(rows)

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Pack Artwork Compliance Checker CLI")
    parser.add_argument("--image", type=Path, help="Optional single artwork image path to inspect")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV, help="Output CSV path")
    parser.add_argument("--include-versions", action="store_true", help="Include revised versions like A02_v2")
    args = parser.parse_args()

    if args.image:
        report = check_artwork(args.image)
        print(f"Artwork: {report.artwork_id} | Product: {report.matched_product_name} | Clean: {report.is_clean}")
        for f in report.findings:
            print(f"  - [{f.error_type}] (Rule {f.rule_id}) {f.detail}")
    else:
        rows = export_batch_csv(output_csv=args.output, include_versions=args.include_versions)
        print(f"Wrote {len(rows)} rows to {args.output}")
        for art, err, det in rows:
            print(f"{art},{err},{det}")


if __name__ == "__main__":
    main()
