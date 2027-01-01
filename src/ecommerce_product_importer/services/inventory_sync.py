import json
from collections import defaultdict
from pathlib import Path


def load_inventory(path: Path) -> list[dict]:
    products = json.loads(path.read_text(encoding="utf-8-sig"))

    if not isinstance(products, list) or not products:
        raise ValueError("Invalid or empty inventory export")

    rows = []
    seen = set()

    for product in products:
        for variation in product["variations"]:
            for item in variation["skus"]:
                sku = item.get("sku")
                quantity = item.get("availability")

                if not isinstance(sku, str) or not sku.strip():
                    raise ValueError("Missing or invalid SKU")

                if sku in seen:
                    raise ValueError(f"Duplicate SKU: {sku}")

                if type(quantity) is not int or quantity < 0:
                    raise ValueError(f"Invalid stock: {sku}")

                seen.add(sku)

                rows.append(
                    {
                        "sku": sku,
                        "product_number": product["productNumber"],
                        "color_code": variation.get("colorCode", ""),
                        "quantity": quantity,
                    }
                )

    if not rows:
        raise ValueError("No SKU records found")

    return rows


def build_inventory_plan(
    rows: list[dict],
    products: list[dict],
    supplier: str,
) -> list[dict]:
    if supplier not in {"craft", "dj"}:
        raise ValueError("Unsupported supplier")

    index = defaultdict(list)

    for product in products:
        if not product["handle"].startswith(f"{supplier}-"):
            continue

        for variant in product["variants"]["nodes"]:
            index[variant["sku"]].append((product, variant))

    plan = []

    for row in rows:
        matches = index.get(row["sku"], [])
        result = {**row, "supplier": supplier}

        if not matches:
            result["status"] = "NOT_FOUND"

        elif len(matches) > 1:
            result["status"] = "DUPLICATE"

        else:
            product, variant = matches[0]
            expected_handle = (f"{supplier}-{row['product_number']}").lower()

            if product["handle"] != expected_handle:
                result["status"] = "PRODUCT_MISMATCH"
            else:
                result["status"] = "MATCHED"
                result["variant_id"] = variant["id"]

        plan.append(result)

    return plan
