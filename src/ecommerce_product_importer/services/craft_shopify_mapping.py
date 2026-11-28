from collections import defaultdict

import pandas as pd


def craft_category_tags(category: str) -> list[str]:
    parts = set(category.casefold().split(";"))
    tags = ["fritid"]

    if "jackor" in parts:
        tags.append("fritid-jackor")

    elif "huvudbonad" in parts:
        tags.append("fritid-huvudbonader")

    elif "handskar" in parts:
        tags.append("fritid-handskar")

    elif "skor" in parts:
        tags.append("fritid-skor")

    elif "väskor" in parts:
        tags.append("fritid-vaskor")

    elif parts & {"flaskor", "tillbehör"}:
        tags.append("fritid-tillbehor")

    elif parts & {
        "underställsset",
        "underställströja",
        "underställssbyxa",
    }:
        tags.extend(["fritid-understall", "fritid-underklader"])

    elif parts & {"kalsonger", "panties", "trosor", "strumpa"}:
        tags.append("fritid-underklader")

    elif parts & {"väst", "fleecevest"}:
        tags.append("fritidsvastar")

    elif parts & {"t-shirt", "piké", "polo"}:
        tags.append("fritid-tshirt-pike")

    elif parts & {
        "tights",
        "short tights",
        "wind tights",
        "zip tights",
        "fleece tights",
        "sport bh",
        "singlet",
        "bibs",
        "hot pants",
        "träningsbyxor",
    }:
        tags.append("fritid-traning")

    elif "underdelar" in parts:
        tags.append("fritid-byxor-shorts")

    elif "överdelar" in parts:
        tags.append("fritid-trojor")

    else:
        raise ValueError(f"Unmapped Craft category: {category}")

    return tags


def build_craft_shopify_preview(rows: list[dict]) -> pd.DataFrame:
    color_names = defaultdict(set)

    for row in rows:
        if row["Color (sv)"]:
            color_names[str(row["Color code"])].add(row["Color (sv)"])

    records = []

    for row in rows:
        code = str(row["Color code"])
        names = color_names[code]

        color = row["Color (sv)"] or (
            next(iter(names)) if len(names) == 1 else f"Färg {code}"
        )

        main_image = row["Main image"] or ""
        images = dict.fromkeys(
            url.strip()
            for url in [
                main_image,
                *str(row["All images"] or "").split(","),
            ]
            if url.strip()
        )

        records.append(
            {
                "Handle": f"craft-{row['Product number']}".lower(),
                "Title": row["Product name (sv)"],
                "Body (HTML)": row["Description (sv)"] or "",
                "Vendor": "Craft",
                "Source Category": row["Category (sv)"],
                "Suggested Collection": "",
                "Collection Mapping Status": "REVIEW_REQUIRED",
                "Tags": ",".join(
                    craft_category_tags(row["Category (sv)"])
                    + (["sale"] if row["is_sale"] else [])
                    + (["outgoing"] if row["is_outgoing"] else [])
                    + (["upcoming"] if row["is_upcoming"] else [])
                ),
                "Option1 Name": "Färg",
                "Option1 Value": color,
                "Option2 Name": "Storlek",
                "Option2 Value": row["Size name"],
                "Variant SKU": row["Sku"],
                "Variant Barcode": row["Ean"],
                "Main Image": main_image,
                "Variant Image": main_image,
                "Image URLs": ";".join(images),
                "Shopify Price": row["price"],
                "Compare At Price": row["compare_at_price"],
                "Inventory Tracked": row["inventory_tracked"],
                "Inventory Policy": row["inventory_policy"],
                "Price Status": "READY",
                "Color Code": code,
                "Size Code": str(row["Size code"]),
            }
        )

    return pd.DataFrame(records)
