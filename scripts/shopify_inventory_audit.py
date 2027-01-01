import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

import requests

from ecommerce_product_importer.services.shopify_sync import (
    get_access_token,
    get_graphql_url,
    get_shopify_config,
)

shop, client_id, client_secret = get_shopify_config()
token = get_access_token(shop, client_id, client_secret)

headers = {"X-Shopify-Access-Token": token}

rows = json.loads(Path("data/inventory_sync_preview.json").read_text(encoding="utf-8"))

matched = {row["variant_id"]: row for row in rows if row["status"] == "MATCHED"}

query = """
query Audit($ids: [ID!]!) {
  nodes(ids: $ids) {
    ... on ProductVariant {
      id
      sku
      price
      compareAtPrice
      inventoryPolicy
      product {
        handle
      }
      inventoryItem {
        id
        tracked
        inventoryLevels(first: 10) {
          pageInfo {
            hasNextPage
          }
          nodes {
            location {
              id
              name
            }
            quantities(names: ["available", "committed"]) {
              name
              quantity
            }
          }
        }
      }
    }
  }
}
"""

results = []
ids = list(matched)

for start in range(0, len(ids), 20):
    response = requests.post(
        get_graphql_url(shop),
        headers=headers,
        json={
            "query": query,
            "variables": {"ids": ids[start : start + 20]},
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    if payload.get("errors"):
        raise RuntimeError(payload["errors"])

    for variant in payload["data"]["nodes"]:
        if variant is None:
            raise RuntimeError("Missing Shopify variant")

        row = matched[variant["id"]]
        item = variant["inventoryItem"]
        levels = item["inventoryLevels"]

        if levels["pageInfo"]["hasNextPage"]:
            raise RuntimeError("Incomplete inventory levels")

        expected_handle = (f"{row['supplier']}-{row['product_number']}").lower()

        if (
            variant["sku"] != row["sku"]
            or variant["product"]["handle"] != expected_handle
        ):
            raise RuntimeError("Variant mismatch")

        results.append(
            {
                **row,
                "inventory_item_id": item["id"],
                "tracked": item["tracked"],
                "policy": variant["inventoryPolicy"],
                "shopify_sale": bool(
                    variant["compareAtPrice"]
                    and Decimal(variant["compareAtPrice"]) > Decimal(variant["price"])
                ),
                "locations": levels["nodes"],
            }
        )

if len(results) != len(matched):
    raise RuntimeError("Incomplete audit")

Path("data/inventory_audit.json").write_text(
    json.dumps(results, indent=2, ensure_ascii=False),
    encoding="utf-8",
)

print("AUDIT - No Shopify changes")

for supplier in ("craft", "dj"):
    subset = [r for r in results if r["supplier"] == supplier]

    print(f"\n{supplier.upper()}")
    print("Tracked:", Counter(r["tracked"] for r in subset))
    print("Policy:", Counter(r["policy"] for r in subset))
    print("Sale:", Counter(r["shopify_sale"] for r in subset))
    print(
        "Locations:",
        Counter(level["location"]["name"] for r in subset for level in r["locations"]),
    )

print("\nReport: data/inventory_audit.json")
