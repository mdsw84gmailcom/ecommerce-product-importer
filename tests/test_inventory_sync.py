import json

import pytest

from ecommerce_product_importer.services.inventory_sync import (
    build_inventory_plan,
    load_inventory,
)


def test_load_inventory(tmp_path):
    path = tmp_path / "stock.json"

    path.write_text(
        json.dumps(
            [
                {
                    "productNumber": "123",
                    "variations": [
                        {
                            "colorCode": "99",
                            "skus": [
                                {
                                    "sku": "123-99-5",
                                    "availability": 10,
                                }
                            ],
                        }
                    ],
                }
            ]
        )
    )

    rows = load_inventory(path)

    assert len(rows) == 1
    assert rows[0]["sku"] == "123-99-5"
    assert rows[0]["quantity"] == 10


@pytest.mark.parametrize("quantity", [-1, None, "10", True])
def test_invalid_stock(tmp_path, quantity):
    path = tmp_path / "stock.json"

    path.write_text(
        json.dumps(
            [
                {
                    "productNumber": "123",
                    "variations": [
                        {
                            "skus": [
                                {
                                    "sku": "123-99-5",
                                    "availability": quantity,
                                }
                            ],
                        }
                    ],
                }
            ]
        )
    )

    with pytest.raises(ValueError):
        load_inventory(path)


def test_inventory_matching():
    rows = [
        {
            "sku": "123-99-5",
            "product_number": "123",
            "quantity": 10,
        }
    ]

    products = [
        {
            "handle": "craft-123",
            "variants": {
                "nodes": [
                    {
                        "id": "variant-1",
                        "sku": "123-99-5",
                    }
                ],
            },
        }
    ]

    result = build_inventory_plan(rows, products, "craft")

    assert result[0]["status"] == "MATCHED"
    assert result[0]["variant_id"] == "variant-1"


def test_wrong_supplier():
    rows = [
        {
            "sku": "123-99-5",
            "product_number": "123",
            "quantity": 10,
        }
    ]

    products = [
        {
            "handle": "dj-123",
            "variants": {
                "nodes": [
                    {
                        "id": "variant-1",
                        "sku": "123-99-5",
                    }
                ],
            },
        }
    ]

    result = build_inventory_plan(rows, products, "craft")

    assert result[0]["status"] == "NOT_FOUND"
