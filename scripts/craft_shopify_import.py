from argparse import ArgumentParser
from pathlib import Path

from ecommerce_product_importer.readers.craft_reader import read_craft_export
from ecommerce_product_importer.services.craft_shopify_mapping import (
    build_craft_shopify_preview,
)
from ecommerce_product_importer.services.dj_shopify_create_plan import (
    build_dj_create_plans,
)
from ecommerce_product_importer.services.dj_shopify_mutation_plan import (
    build_dj_mutation_plan,
)
from ecommerce_product_importer.services.dj_shopify_executor import (
    execute_dj_product_create,
)
from ecommerce_product_importer.services.shopify_sync import (
    fetch_products,
    get_access_token,
    get_shopify_config,
)
from ecommerce_product_importer.services.shopify_variant_media import (
    sync_variant_media,
)


def main():
    parser = ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm", default="")
    args = parser.parse_args()

    if not 1 <= args.limit <= 500:
        raise SystemExit("Invalid batch limit")

    if args.apply and args.confirm != "APPLY-CRAFT-DRAFTS":
        raise SystemExit("Missing apply confirmation")

    rows = read_craft_export(
        Path("data/craft/raw/craft_full.xlsx"),
        Path("data/craft/raw/craft_sale.xlsx"),
    )
    preview = build_craft_shopify_preview(rows)

    shop, client_id, secret = get_shopify_config()
    token = get_access_token(shop, client_id, secret)
    tshirt_collection_id = get_tshirt_collection(shop, token)
    live = fetch_products(shop, token)

    live_handles = {p["handle"] for p in live}
    live_skus = {
        str(v["sku"]).strip() for p in live for v in p["variants"]["nodes"] if v["sku"]
    }

    new = preview[~preview["Handle"].isin(live_handles)]
    collisions = set(new["Variant SKU"].astype(str).str.strip()) & live_skus

    if collisions:
        raise SystemExit(f"SKU collisions: {sorted(collisions)}")

    plans = build_dj_create_plans(preview, set(new["Handle"]))
    for plan in plans:
        if "fritid-tshirt-pike" in plan.product_create["tags"]:
            plan.product_create["collectionsToJoin"] = [tshirt_collection_id]

    if args.test:
        selected = []

        for sale in (False, True):
            candidates = [
                p
                for p in plans
                if ("sale" in p.product_create["tags"]) == sale
                and 4 <= len(p.additional_variants) <= 20
                and "fritid-tshirt-pike" not in p.product_create["tags"]
                and len(p.product_create["productOptions"]) == 2
                and all(
                    len(o["values"]) > 1 for o in p.product_create["productOptions"]
                )
            ]

            if not candidates:
                raise SystemExit("Missing suitable test product")

            selected.append(candidates[0])
        else:
            selected = plans[: args.limit]

    print("Mode:", "APPLY" if args.apply else "DRY_RUN")
    print("New products:", len(plans))

    for plan in selected:
        print(
            plan.handle,
            plan.product_create["title"],
            f"Variants: {1 + len(plan.additional_variants)}",
            f"Tags: {plan.product_create['tags']}",
            flush=True,
        )

        try:
            result = execute_dj_product_create(
                shop=shop,
                access_token=token,
                operations=build_dj_mutation_plan([plan]),
                handle=plan.handle,
                apply=args.apply,
            )
            print(result.status, result.product_id or "")
        except Exception as exc:
            raise SystemExit(f"FAILED_OR_PARTIAL: {plan.handle}: {exc}") from exc

        if args.apply:
            expected = {
                str(row["Variant SKU"]): row["Variant Image"]
                for _, row in preview[preview["Handle"] == plan.handle].iterrows()
            }

            count = sync_variant_media(shop, token, result.product_id, expected)
            print("Verified image assignments:", count)


def get_tshirt_collection(shop, token):
    from scripts.dj_shopify_collections_preview import graphql

    query = """
    query {
        collectionByHandle(handle: "fritid-t-shirt-pike") {
        id
        title
        ruleSet {
            appliedDisjunctively
        }
        }
    }
    """

    collection = graphql(shop, token, query, {})["collectionByHandle"]

    if not collection or collection["ruleSet"] is not None:
        raise RuntimeError("Expected manual T-shirt collection")

    return collection["id"]


if __name__ == "__main__":
    main()
