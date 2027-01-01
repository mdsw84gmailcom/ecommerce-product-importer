import argparse
import json
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

import requests

from ecommerce_product_importer.services.shopify_sync import (
    get_access_token,
    get_graphql_url,
    get_shopify_config,
)

parser = argparse.ArgumentParser()
parser.add_argument("--apply", action="store_true")
parser.add_argument("--sku")
parser.add_argument("--all", action="store_true", dest="all_skus")
args = parser.parse_args()

path = Path("data/inventory_audit.json")
rows = json.loads(path.read_text(encoding="utf-8"))

plan = []
skipped = Counter()

for row in rows:
    if not row["tracked"] or not row["shopify_sale"] or row["policy"] != "DENY":
        skipped["NOT_ELIGIBLE"] += 1
        continue

    locations = row["locations"]

    if len(locations) != 1 or locations[0]["location"]["name"] != "Butiksplats":
        skipped["WRONG_LOCATION"] += 1
        continue

    level = locations[0]
    quantities = {q["name"]: q["quantity"] for q in level["quantities"]}

    if quantities.get("committed") != 0:
        skipped["COMMITTED_OR_UNKNOWN"] += 1
        continue

    current = quantities.get("available")
    target = row["quantity"]

    if type(current) is not int:
        skipped["INVALID_CURRENT_STOCK"] += 1
        continue

    if type(target) is not int or target < 0:
        raise ValueError("Invalid supplier stock")

    if current == target:
        skipped["UNCHANGED"] += 1
        continue

    plan.append(
        {
            "supplier": row["supplier"],
            "sku": row["sku"],
            "inventoryItemId": row["inventory_item_id"],
            "locationId": level["location"]["id"],
            "changeFromQuantity": current,
            "quantity": target,
        }
    )

Path("data/inventory_update_plan.json").write_text(
    json.dumps(plan, indent=2),
    encoding="utf-8",
)

print("Planned updates:", len(plan))
print("By supplier:", Counter(r["supplier"] for r in plan))
print("Skipped:", skipped)
print("Going to zero:", sum(r["quantity"] == 0 for r in plan))

for row in plan[:10]:
    print(
        row["sku"],
        row["changeFromQuantity"],
        "->",
        row["quantity"],
    )

if not args.apply:
    print("DRY_RUN - No Shopify changes")
    raise SystemExit(0)

if time.time() - path.stat().st_mtime > 900:
    raise RuntimeError("Run inventory audit again")

if args.all_skus == bool(args.sku):
    raise RuntimeError("Select --sku or --all")

selected = plan if args.all_skus else [r for r in plan if r["sku"] == args.sku]

if not selected:
    raise RuntimeError("No updates selected")

if not args.all_skus and len(selected) != 1:
    raise RuntimeError("Select exactly one SKU")

keys = {(r["inventoryItemId"], r["locationId"]) for r in selected}

if len(keys) != len(selected):
    raise RuntimeError("Duplicate inventory targets")

shop, client_id, client_secret = get_shopify_config()
token = get_access_token(shop, client_id, client_secret)

mutation = """
mutation UpdateStock(
  $input: InventorySetQuantitiesInput!,
  $key: String!
) {
  inventorySetQuantities(input: $input)
  @idempotent(key: $key) {
    inventoryAdjustmentGroup {
      changes {
        name
        delta
      }
    }
    userErrors {
      field
      message
      code
    }
  }
}
"""

updated = 0

for start in range(0, len(selected), 20):
    batch = selected[start : start + 20]

    quantities = [
        {key: value for key, value in row.items() if key not in {"supplier", "sku"}}
        for row in batch
    ]

    response = requests.post(
        get_graphql_url(shop),
        headers={"X-Shopify-Access-Token": token},
        json={
            "query": mutation,
            "variables": {
                "key": str(uuid4()),
                "input": {
                    "name": "available",
                    "reason": "correction",
                    "quantities": quantities,
                },
            },
        },
        timeout=30,
    )

    response.raise_for_status()
    payload = response.json()

    if payload.get("errors"):
        raise RuntimeError(payload["errors"])

    result = payload["data"]["inventorySetQuantities"]

    if result["userErrors"]:
        raise RuntimeError(result["userErrors"])

    if not result["inventoryAdjustmentGroup"]:
        raise RuntimeError("Update not confirmed")

    updated += len(batch)
    print(f"UPDATED: {updated}/{len(selected)}")

print(f"Completed: {updated} inventory updates")
