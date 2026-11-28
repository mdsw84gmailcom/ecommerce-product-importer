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


def read_craft_export(full_path: Path, sale_path: Path) -> list[dict]:
    full = read_excel(full_path)
    sale = read_excel(sale_path)

    if missing := sale.keys() - full.keys():
        raise ValueError(f"Unknown sale SKUs: {sorted(missing)}")

    products = []

    for sku, row in full.items():
        if sku in EXCLUDED_DUPLICATE_SKUS:
            continue
        is_sale = sku in sale
        recommended = Decimal(str(row["Rek. ut"]))
        cost = Decimal(str((sale[sku] if is_sale else row)["ÅF-pris"]))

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
                "price": price,
                "compare_at_price": recommended if is_sale else None,
                "inventory_tracked": is_sale,
                "inventory_quantity": 0 if is_sale else None,
                "inventory_policy": "DENY" if is_sale else "CONTINUE",
            }
        )

    return products
