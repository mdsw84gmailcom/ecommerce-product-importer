import argparse
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from openpyxl import load_workbook

from ecommerce_product_importer.services.shopify_sync import (
    get_shopify_config,
    get_access_token,
)
from scripts.dj_shopify_collections_preview import graphql


def walk(data):
    if isinstance(data, dict):
        if "sku" in data and "tracked" in data:
            yield data
        else:
            for value in data.values():
                yield from walk(value)
    elif isinstance(data, list):
        for value in data:
            yield from walk(value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")

    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--sku")
    selection.add_argument("--all", action="store_true")

    args = parser.parse_args()

    if args.apply and not (args.sku or args.all):
        raise SystemExit("Välj --sku eller --all")

    if args.apply and date.today() != date(2026, 12, 31):
        raise SystemExit("Kontrollera aktuell pris- och lagerexport först.")

    workbook = load_workbook(
        "data/dj/raw/dj_sale_2026-12-31.xlsx",
        read_only=True,
        data_only=True,
    )

    rows = workbook.active.values
    headers = next(rows)

    source = {
        row["Sku"]: row
        for row in (dict(zip(headers, values)) for values in rows)
        if row["Sku"]
    }

    audit = json.loads(
        Path("data/inventory_audit.json").read_text(encoding="utf-8-sig")
    )

    candidates = []

    for item in walk(audit):
        if item["supplier"] != "dj" or item["shopify_sale"]:
            continue

        row = source.get(item["sku"])

        if row and (
            row["Tags"] == "Outlet" or row["Custom Tags"] == "Super Sale Badge"
        ):
            candidates.append(item)

    if len(candidates) != 33:
        raise SystemExit("Oväntat antal kandidater. Kontrollera rapporten.")

    if args.sku:
        candidates = [item for item in candidates if item["sku"] == args.sku]

    if not candidates:
        raise SystemExit("Ingen matchande SKU")

    shop, client_id, secret = get_shopify_config()
    token = get_access_token(shop, client_id, secret)

    def call(query, variables):
        return graphql(shop, token, query, variables)

    def mutate(query, variables, field):
        result = call(query, variables)[field]

        if result["userErrors"]:
            raise RuntimeError(result["userErrors"])

        return result

    query = """
    query ($ids: [ID!]!) {
      nodes(ids: $ids) {
        ... on ProductVariant {
          id
          sku
          price
          compareAtPrice
          inventoryPolicy
          product { id handle tags }
          inventoryItem {
            id
            tracked
            inventoryLevels(first: 10) {
              pageInfo { hasNextPage }
              nodes {
                location { id name }
                quantities(names: ["available", "committed"]) {
                  name quantity
                }
              }
            }
          }
        }
      }
    }
    """

    variants = call(
        query,
        {"ids": [item["variant_id"] for item in candidates]},
    )["nodes"]

    plan = []

    for item, variant in zip(candidates, variants, strict=True):
        row = source[item["sku"]]

        if not variant or variant["sku"] != item["sku"]:
            raise RuntimeError("SKU mismatch")

        if variant["product"]["handle"] != (f"dj-{row['Product number']}".lower()):
            raise RuntimeError("Product mismatch")

        old_price = (Decimal(str(row["Rek. ut"])) * Decimal("1.25")).quantize(
            Decimal("0.01")
        )

        new_price = (Decimal(str(row["ÅF-pris"])) * Decimal("2.5")).quantize(
            Decimal("0.01")
        )

        inventory = variant["inventoryItem"]
        current_price = Decimal(variant["price"])
        compare_price = Decimal(variant["compareAtPrice"] or "0")

        if (
            current_price == new_price
            and compare_price == old_price
            and inventory["tracked"]
            and "sale" in variant["product"]["tags"]
        ):
            print("ALREADY_APPLIED:", item["sku"])
            continue

        if (
            current_price != old_price
            or new_price >= old_price
            or compare_price > current_price
            or inventory["tracked"]
            or variant["inventoryPolicy"] != "DENY"
        ):
            raise RuntimeError(f"Unexpected variant state: {item['sku']}")

        levels = inventory["inventoryLevels"]

        if levels["pageInfo"]["hasNextPage"]:
            raise RuntimeError("Inventory pagination required")

        if len(levels["nodes"]) != 1:
            raise RuntimeError("Unexpected inventory locations")

        level = levels["nodes"][0]

        if level["location"]["name"] != "Butiksplats":
            raise RuntimeError("Wrong inventory location")

        quantities = {q["name"]: q["quantity"] for q in level["quantities"]}

        if quantities["available"] != 0 or quantities["committed"] != 0:
            raise RuntimeError(f"Unexpected inventory: {item['sku']}")

        stock = int(row["Stock"])

        if stock < 0 or stock != row["Stock"]:
            raise RuntimeError("Invalid stock")

        plan.append((variant, old_price, new_price, stock, level))

        print(
            item["sku"],
            f"{old_price} -> {new_price}",
            f"Lager: {stock}",
        )

    print("Planned:", len(plan))

    if not args.apply:
        print("DRY RUN - Inga ändringar")
        return

    update_variant = """
    mutation ($id: ID!, $variants: [ProductVariantsBulkInput!]!) {
      productVariantsBulkUpdate(
        productId: $id,
        variants: $variants,
        allowPartialUpdates: false
      ) {
        productVariants { id price compareAtPrice }
        userErrors { field message }
      }
    }
    """

    set_inventory = """
    mutation ($input: InventorySetQuantitiesInput!, $key: String!) {
      inventorySetQuantities(input: $input) @idempotent(key: $key) {
        inventoryAdjustmentGroup { createdAt }
        userErrors { field message }
      }
    }
    """

    add_tags = """
    mutation ($id: ID!, $tags: [String!]!) {
      tagsAdd(id: $id, tags: $tags) {
        node { id }
        userErrors { field message }
      }
    }
    """

    for variant, old_price, new_price, stock, level in plan:
        product_id = variant["product"]["id"]

        mutate(
            update_variant,
            {
                "id": product_id,
                "variants": [
                    {
                        "id": variant["id"],
                        "price": str(new_price),
                        "compareAtPrice": str(old_price),
                        "inventoryPolicy": "DENY",
                        "inventoryItem": {"tracked": True},
                    }
                ],
            },
            "productVariantsBulkUpdate",
        )

        mutate(
            set_inventory,
            {
                "key": str(uuid4()),
                "input": {
                    "name": "available",
                    "reason": "correction",
                    "quantities": [
                        {
                            "inventoryItemId": variant["inventoryItem"]["id"],
                            "locationId": level["location"]["id"],
                            "changeFromQuantity": 0,
                            "quantity": stock,
                        }
                    ],
                },
            },
            "inventorySetQuantities",
        )

        mutate(
            add_tags,
            {"id": product_id, "tags": ["sale"]},
            "tagsAdd",
        )

        print("ACTIVATED:", variant["sku"], flush=True)

    print("Completed:", len(plan))


if __name__ == "__main__":
    main()
