from argparse import ArgumentParser
from pathlib import Path

from ecommerce_product_importer.readers.craft_reader import read_craft_export
from ecommerce_product_importer.services.shopify_sync import (
    get_shopify_config,
    get_access_token,
)
from scripts.dj_shopify_collections_preview import graphql

PRODUCT_QUERY = """
query ($cursor: String, $publication: ID!) {
  products(first: 100, after: $cursor) {
    nodes {
      id
      handle
      title
      status
      tags
      publishedOnPublication(publicationId: $publication)
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""

ACTIVATE_MUTATION = """
mutation ($product: ProductUpdateInput!) {
  productUpdate(product: $product) {
    product { id status }
    userErrors { field message }
  }
}
"""

PUBLISH_MUTATION = """
mutation ($id: ID!, $input: [PublicationInput!]!) {
  publishablePublish(id: $id, input: $input) {
    publishable { publishedOnPublication(publicationId: $publication) }
    userErrors { field message }
  }
}
""".replace(
    "$input: [PublicationInput!]!", "$input: [PublicationInput!]!, $publication: ID!"
)


def main():
    parser = ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm", default="")
    args = parser.parse_args()

    if args.apply and args.confirm != "PUBLISH-CRAFT":
        raise SystemExit("Missing confirmation")

    rows = read_craft_export(
        Path("data/craft/raw/craft_full.xlsx"),
        Path("data/craft/raw/craft_sale.xlsx"),
    )

    all_handles = {f"craft-{r['Product number']}".lower() for r in rows}

    excluded = {
        f"craft-{r['Product number']}".lower()
        for r in rows
        if r["is_sale"] or r["is_outgoing"] or r["is_upcoming"]
    }

    allowed = all_handles - excluded

    shop, client_id, secret = get_shopify_config()
    token = get_access_token(shop, client_id, secret)

    query = """
    query {
      publications(first: 50) {
        nodes {
          id
          catalog { title }
        }
        pageInfo { hasNextPage }
      }
    }
    """

    data = graphql(shop, token, query, {})["publications"]

    if data["pageInfo"]["hasNextPage"]:
        raise SystemExit("Publication pagination required")

    online_store = [
        p
        for p in data["nodes"]
        if (p.get("catalog") or {}).get("title", "").casefold()
        in {"online store", "webbshop", "webbutik"}
    ]

    if len(online_store) != 1:
        raise SystemExit(f"Check publications: {data['nodes']}")

    publication_id = online_store[0]["id"]

    products = []
    cursor = None

    while True:
        data = graphql(
            shop,
            token,
            PRODUCT_QUERY,
            {
                "cursor": cursor,
                "publication": publication_id,
            },
        )["products"]

        products.extend(data["nodes"])

        if not data["pageInfo"]["hasNextPage"]:
            break

        cursor = data["pageInfo"]["endCursor"]

    selected = [p for p in products if p["handle"] in allowed]

    blocked = [
        p
        for p in selected
        if {t.casefold() for t in p["tags"]} & {"sale", "outgoing", "upcoming"}
        or p["status"] not in {"DRAFT", "ACTIVE"}
    ]

    if blocked:
        raise SystemExit(f"Blocked products: {blocked}")

    if len(selected) != 369 or len(allowed) != 369:
        raise SystemExit("Unexpected product count")

    pending = [
        p
        for p in selected
        if p["status"] != "ACTIVE" or not p["publishedOnPublication"]
    ]

    print("Mode:", "APPLY" if args.apply else "DRY_RUN")
    print("Allowed products:", len(selected))
    print("Excluded products:", len(excluded))
    print("Already active and published:", len(selected) - len(pending))
    print("Pending publication:", len(pending))

    if not args.apply:
        return

    for product in pending:
        product_id = product["id"]

        if product["status"] == "DRAFT":
            result = graphql(
                shop,
                token,
                ACTIVATE_MUTATION,
                {
                    "product": {
                        "id": product_id,
                        "status": "ACTIVE",
                    }
                },
            )["productUpdate"]

            if result["userErrors"] or not result["product"]:
                raise RuntimeError(result)

        if not product["publishedOnPublication"]:
            result = graphql(
                shop,
                token,
                PUBLISH_MUTATION,
                {
                    "id": product_id,
                    "input": [{"publicationId": publication_id}],
                    "publication": publication_id,
                },
            )["publishablePublish"]

            if result["userErrors"]:
                raise RuntimeError(result)

            if not result["publishable"]["publishedOnPublication"]:
                raise RuntimeError("Publication verification failed")

        print("PUBLISHED:", product["handle"], flush=True)

    print("Completed:", len(pending))


if __name__ == "__main__":
    main()
