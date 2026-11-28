from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from openpyxl import load_workbook

REQUIRED_COLUMNS = {
    "Product name (sv)",
    "Product number",
    "All images",
    "Main image",
    "Rek. ut",
    "ÅF-pris",
    "Brand",
    "Category (sv)",
    "Description (sv)",
    "Color (sv)",
    "Color code",
    "Variation number",
    "Size code",
    "Size name",
    "Sku",
    "Ean",
    "Active",
}

EXCLUDED_DUPLICATE_SKUS = {
    "1916631-950000-S/M",
    "1916631-999000-4",
    "1916633-950000-4",
    "1916712-999000-4",
    "1916713-999000-S/M",
}


def read_excel(path: Path) -> dict[str, dict]:
    workbook = load_workbook(path, read_only=True, data_only=True)

    try:
        rows = workbook.active.values
        headers = next(rows)
        missing = REQUIRED_COLUMNS - set(headers)

        if missing:
            raise ValueError(f"Missing columns: {sorted(missing)}")

        result = {}

        for values in rows:
            if not any(values):
                continue

            row = dict(zip(headers, values))
            sku = str(row["Sku"] or "").strip()

            if not sku or sku in result:
                raise ValueError(f"Missing or duplicate SKU: {sku}")

            result[sku] = row

        return result
    finally:
        workbook.close()


def read_craft_tags(path: Path) -> dict[str, str]:
    workbook = load_workbook(path, read_only=True, data_only=True)

    try:
        rows = workbook.active.values
        headers = next(rows)

        return {
            str(row["Product number"]): str(row["Tags"] or "")
            for values in rows
            if (row := dict(zip(headers, values)))["Product number"]
        }
    finally:
        workbook.close()


def read_craft_export(full_path: Path, sale_path: Path) -> list[dict]:
    full = read_excel(full_path)
    sale = read_excel(sale_path)
    tags = read_craft_tags(full_path.parent / "craft_tags.xlsx")

    catalog = {**full, **sale}
    products = []

    for sku, row in catalog.items():
        if sku in EXCLUDED_DUPLICATE_SKUS:
            continue

        product_id = str(row["Product number"])

        if product_id not in tags:
            raise ValueError(f"Missing product tags: {product_id}")

        tag = str(row.get("Tags") or tags[product_id]).casefold()

        is_sale = sku in sale
        is_outgoing = tag == "outlet"
        is_upcoming = tag in {"upcomming", "upcoming"}
        tracked = is_sale or is_outgoing or is_upcoming

        recommended = Decimal(str(row["Rek. ut"]))
        cost = Decimal(str(row["ÅF-pris"]))

        price = (
            (cost * Decimal("2.5")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if is_sale
            else recommended
        )

        if price <= 0 or (is_sale and price >= recommended):
            raise ValueError(f"Invalid price for SKU: {sku}")

        products.append(
            {
                **row,
                "is_sale": is_sale,
                "is_outgoing": is_outgoing,
                "is_upcoming": is_upcoming,
                "price": price,
                "compare_at_price": recommended if is_sale else None,
                "inventory_tracked": tracked,
                "inventory_quantity": 0 if tracked else None,
                "inventory_policy": "DENY" if tracked else "CONTINUE",
            }
        )

    return products
