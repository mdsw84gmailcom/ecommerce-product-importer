from argparse import ArgumentParser

from scripts.dj_shopify_collections_preview import graphql
from ecommerce_product_importer.services.shopify_sync import (
    get_access_token,
    get_shopify_config,
)

COLLECTIONS = {
    "Fritidsjackor": "fritid-jackor",
    "Fritidsbyxor & shorts": "fritid-byxor-shorts",
    "Fritid – Tröjor & Hoodies": "fritid-trojor",
    "Träningskläder & tights": "fritid-traning",
    "Underställ": "fritid-understall",
    "Sport- & fritidsskor": "fritid-skor",
    "Mössor, kepsar & pannband": "fritid-huvudbonader",
    "Fritidshandskar": "fritid-handskar",
    "Sport- & fritidsväskor": "fritid-vaskor",
    "Sport- & fritidstillbehör": "fritid-tillbehor",
}

QUERY = """
query ($cursor: String) {
  collections(first: 100, after: $cursor) {
    nodes { title handle }
    pageInfo { hasNextPage endCursor }
  }
}
"""

MUTATION = """
mutation ($input: CollectionInput!) {
  collectionCreate(input: $input) {
    collection { id title handle }
    userErrors { field message }
  }
}
"""


def main():
    parser = ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    shop, client_id, secret = get_shopify_config()
    token = get_access_token(shop, client_id, secret)

    cursor = None
    existing = []

    while True:
        data = graphql(shop, token, QUERY, {"cursor": cursor})["collections"]
        existing.extend(data["nodes"])

        if not data["pageInfo"]["hasNextPage"]:
            break

        cursor = data["pageInfo"]["endCursor"]

    titles = {c["title"].casefold() for c in existing}
    handles = {c["handle"] for c in existing}
    created = 0

    for title, tag in COLLECTIONS.items():
        if title.casefold() in titles or tag in handles:
            print(f"EXISTS – {title}")
            continue

        if not args.apply:
            print(f"DRY_RUN – {title} | {tag}")
            continue

        variables = {
            "input": {
                "title": title,
                "handle": tag,
                "ruleSet": {
                    "appliedDisjunctively": False,
                    "rules": [
                        {
                            "column": "TAG",
                            "relation": "EQUALS",
                            "condition": "fritid",
                        },
                        {
                            "column": "TAG",
                            "relation": "EQUALS",
                            "condition": tag,
                        },
                    ],
                },
            }
        }

        result = graphql(shop, token, MUTATION, variables)["collectionCreate"]

        if result["userErrors"] or not result["collection"]:
            raise RuntimeError(result)

        created += 1
        print(f"CREATED – {title}")

    print(f"Collections created: {created}")


if __name__ == "__main__":
    main()
