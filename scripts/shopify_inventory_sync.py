import argparse
import json
from collections import Counter
from pathlib import Path

from ecommerce_product_importer.services.inventory_sync import (
    build_inventory_plan,
    load_inventory,
)
from ecommerce_product_importer.services.shopify_sync import (
    fetch_products,
    get_access_token,
    get_shopify_config,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--craft", type=Path, required=True)
    parser.add_argument("--dj", type=Path, required=True)
    args = parser.parse_args()

    sources = {
        "craft": load_inventory(args.craft),
        "dj": load_inventory(args.dj),
    }

    print("DRY_RUN - No Shopify changes")

    shop, client_id, client_secret = get_shopify_config()
    token = get_access_token(shop, client_id, client_secret)
    products = fetch_products(shop, token)

    all_results = []

    for supplier, rows in sources.items():
        plan = build_inventory_plan(rows, products, supplier)
        all_results.extend(plan)

        print(f"\n{supplier.upper()}")
        print(f"Total SKU: {len(rows)}")

        for status, count in sorted(Counter(row["status"] for row in plan).items()):
            print(f"{status}: {count}")

    output = Path("data/inventory_sync_preview.json")
    output.write_text(
        json.dumps(all_results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"\nReport: {output}")


if __name__ == "__main__":
    main()
