import re
import unicodedata

from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse


def image_filename(url: str) -> str:
    name = PurePosixPath(unquote(urlparse(url).path)).name
    name = name.replace("%20", "_20").replace(" ", "_20").casefold()

    name = re.sub(
        r"_[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?=\.)",
        "",
        name,
    )

    def decode_hex(match):
        values = match.group().split("_")[1:]

        if any(int(value, 16) >= 128 for value in values):
            return bytes.fromhex("".join(values)).decode("utf-8", errors="replace")

        return match.group()

    name = re.sub(r"(?:_[0-9a-f]{2})+", decode_hex, name)
    name = name.replace("_28", "(").replace("_29", ")")

    name = name.replace("_2c", ",")
    name = re.sub(r"_+(?=\.)", "", name)
    return unicodedata.normalize("NFC", name)


def build_variant_media_plan(product: dict, expected: dict) -> list[dict]:
    images = {}

    for media in product["media"]["nodes"]:
        if media["status"] != "READY" or not media.get("image"):
            continue

        name = image_filename(media["image"]["url"])
        images.setdefault(name, []).append(media["id"])

    assignments = []

    for variant in product["variants"]["nodes"]:
        sku = variant["sku"]

        if sku not in expected:
            raise ValueError(f"Unknown SKU: {sku}")

        name = image_filename(expected[sku])
        matches = images.get(name, [])

        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous image: {sku} | {name}")

        current = variant.get("image")

        if current and image_filename(current["url"]) == name:
            continue

        assignments.append(
            {
                "variantId": variant["id"],
                "mediaIds": matches,
            }
        )

    return assignments


def apply_variant_media(shop, token, product_id, assignments):
    if not assignments:
        return 0

    from scripts.dj_shopify_collections_preview import graphql

    mutation = """
    mutation ($productId: ID!, $variantMedia: [ProductVariantAppendMediaInput!]!) {
      productVariantAppendMedia(
        productId: $productId
        variantMedia: $variantMedia
      ) {
        userErrors { field message }
      }
    }
    """

    for start in range(0, len(assignments), 100):
        batch = assignments[start : start + 100]

        result = graphql(
            shop,
            token,
            mutation,
            {
                "productId": product_id,
                "variantMedia": batch,
            },
        )["productVariantAppendMedia"]

        if result["userErrors"]:
            raise RuntimeError(result["userErrors"])

    return len(assignments)


def sync_variant_media(shop, token, product_id, expected):
    import time

    from scripts.dj_shopify_collections_preview import graphql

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
        variants(first: 250) {
          nodes {
            id
            sku
            image { url }
          }
          pageInfo { hasNextPage }
        }
      }
    }
    """

    for _ in range(30):
        product = graphql(shop, token, query, {"id": product_id})["product"]

        if product is None:
            raise RuntimeError("Product not found")

        for key in ("media", "variants"):
            if product[key]["pageInfo"]["hasNextPage"]:
                raise RuntimeError(f"Pagination required: {key}")

        media = product["media"]["nodes"]

        if media and all(m["status"] in {"READY", "FAILED"} for m in media):
            plan = build_variant_media_plan(product, expected)
            count = apply_variant_media(shop, token, product_id, plan)

            for _ in range(10):
                verified = graphql(shop, token, query, {"id": product_id})["product"]

                if not build_variant_media_plan(verified, expected):
                    return count

                time.sleep(2)

            raise RuntimeError("Image verification failed")

        time.sleep(2)

    raise RuntimeError("Images not ready")
