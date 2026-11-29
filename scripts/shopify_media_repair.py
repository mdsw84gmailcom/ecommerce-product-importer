from pathlib import Path

from ecommerce_product_importer.readers.craft_reader import read_craft_export
from ecommerce_product_importer.services.craft_shopify_mapping import (
    build_craft_shopify_preview,
)
from ecommerce_product_importer.services.shopify_sync import (
    get_access_token,
    get_shopify_config,
)
from ecommerce_product_importer.services.shopify_variant_media import (
    image_filename,
)
from scripts.dj_shopify_collections_preview import graphql


def inspect_media(shop, token, product_id, source_urls):
    query = """
    query ($id: ID!) {
      product(id: $id) {
        media(first: 250) {
          nodes {
            id
            status
            ... on MediaImage {
              image { url }
            }
          }
          pageInfo { hasNextPage }
        }
      }
    }
    """

    product = graphql(shop, token, query, {"id": product_id})["product"]

    if not product:
        raise RuntimeError("Product not found")

    if product["media"]["pageInfo"]["hasNextPage"]:
        raise RuntimeError("Pagination required")

    media = product["media"]["nodes"]

    ready = {
        image_filename(m["image"]["url"])
        for m in media
        if m["status"] == "READY" and m.get("image")
    }

    failed = [m["id"] for m in media if m["status"] == "FAILED"]

    missing = [url for url in source_urls if image_filename(url) not in ready]

    print("Ready images:", len(ready))
    print("Failed images:", len(failed))
    print("Missing images:", len(missing))

    for url in missing:
        print(url)

    return failed, missing


def main():
    rows = read_craft_export(
        Path("data/craft/raw/craft_full.xlsx"),
        Path("data/craft/raw/craft_sale.xlsx"),
    )

    preview = build_craft_shopify_preview(rows)
    group = preview[preview["Handle"] == "craft-1916674"]

    source_urls = sorted(
        {
            url.strip()
            for cell in group["Image URLs"]
            for url in cell.split(";")
            if url.strip()
        }
    )

    shop, client_id, secret = get_shopify_config()
    token = get_access_token(shop, client_id, secret)

    failed, missing = inspect_media(
        shop,
        token,
        "gid://shopify/Product/16029158277468",
        source_urls,
    )

    missing_names = {image_filename(url) for url in missing}

    missing_variants = group[
        group["Variant Image"].map(image_filename).isin(missing_names)
    ]

    print("Affected variants:", len(missing_variants))
    print(
        missing_variants[["Variant SKU", "Option1 Value", "Variant Image"]].to_string(
            index=False
        )
    )

    from ecommerce_product_importer.services.shopify_variant_media import (
        sync_variant_media,
    )

    expected = dict(zip(group["Variant SKU"], group["Variant Image"]))

    count = sync_variant_media(
        shop,
        token,
        "gid://shopify/Product/16029158277468",
        expected,
    )

    print("Verified image assignments:", count)


if __name__ == "__main__":
    main()
