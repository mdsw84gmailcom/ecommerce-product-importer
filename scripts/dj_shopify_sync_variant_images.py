import csv
from argparse import ArgumentParser
from datetime import datetime, date
from pathlib import Path

from ecommerce_product_importer.readers.dj_reader import read_dj_export
from ecommerce_product_importer.services.dj_lifecycle import evaluate_dj_rows
from ecommerce_product_importer.services.dj_shopify_mapping import (
    build_dj_shopify_preview,
)
from ecommerce_product_importer.services.shopify_sync import (
    fetch_products,
    get_access_token,
    get_shopify_config,
)
from ecommerce_product_importer.services.shopify_variant_media import (
    sync_variant_media,
)


def parse_args():
    parser = ArgumentParser(
        description="Sync variant images for existing D&J products in Shopify."
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        default=Path("data/dj/raw/dj_full.xlsx"),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional limit for number of products to process",
    )
    parser.add_argument(
        "--only-handle",
        default="",
        help="Only process one handle, e.g. dj-410003",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    rows = read_dj_export(args.input)
    old_rows = read_dj_export(
        Path("data/dj/raw/2026-10-17_10_12_42_848_uSuPYpFT2kqeNGBM4MEg4A.xlsx")
    )

    merged = {row.sku: row for row in old_rows}
    merged.update({row.sku: row for row in rows})
    rows = list(merged.values())
    evaluated = evaluate_dj_rows(rows, today=date.today())
    preview = build_dj_shopify_preview(evaluated)

    expected_by_handle = {}

    for handle, group in preview.groupby("Handle"):
        expected = {
            str(row["Variant SKU"]).strip(): str(row["Main Image"]).strip()
            for _, row in group.iterrows()
            if str(row["Main Image"]).strip()
        }

        if expected:
            expected_by_handle[handle] = expected

    shop, client_id, client_secret = get_shopify_config()
    access_token = get_access_token(shop, client_id, client_secret)
    live_products = fetch_products(shop, access_token)

    live_by_handle = {
        product["handle"]: product
        for product in live_products
        if str(product.get("handle", "")).startswith("dj-")
    }

    handles = sorted(set(expected_by_handle) & set(live_by_handle))

    failed_handles = {
        "dj-411160",
        "dj-411329",
        "dj-411330",
        "dj-411338",
    }

    handles = [h for h in handles if h in failed_handles]

    if args.only_handle:
        handles = [h for h in handles if h == args.only_handle]

    if args.limit > 0:
        handles = handles[: args.limit]

    print(f"D&J products in Shopify: {len(live_by_handle)}")
    print(f"D&J products with image plan: {len(expected_by_handle)}")
    print(f"Selected products: {len(handles)}")

    log_dir = Path("data/dj/reports")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"dj_variant_image_sync_{datetime.now():%Y%m%d_%H%M%S}.csv"

    completed = 0
    failed = 0

    with log_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["handle", "product_id", "status", "assigned", "error"])

        for handle in handles:
            product = live_by_handle[handle]
            product_id = product.get("id")

            if not product_id:
                writer.writerow([handle, "", "FAILED", 0, "Missing product id"])
                print(f"{handle}: FAILED - Missing product id")
                failed += 1
                continue

            try:
                count = sync_variant_media(
                    shop,
                    access_token,
                    product_id,
                    expected_by_handle[handle],
                )
                writer.writerow([handle, product_id, "OK", count, ""])
                print(f"{handle}: OK - Verified image assignments: {count}")
                completed += 1
            except Exception as exc:
                writer.writerow([handle, product_id, "FAILED", 0, str(exc)])
                print(f"{handle}: FAILED - {exc}")
                failed += 1

            file.flush()

    print(f"Completed: {completed}")
    print(f"Failed: {failed}")
    print(f"Log: {log_path}")


if __name__ == "__main__":
    main()
