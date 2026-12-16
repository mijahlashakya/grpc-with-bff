"""Single source of truth for the demo dataset.

Both the JSON/REST server and the gRPC server serve *these exact records*, so
any size or wire-format difference you observe is purely an encoding
difference, not a payload difference.
"""

CATEGORY_NAMES = {
    0: "CATEGORY_UNSPECIFIED",
    1: "ELECTRONICS",
    2: "APPAREL",
    3: "GROCERY",
    4: "INDUSTRIAL",
}

PRODUCTS = [
    {
        "id": 1001,
        "sku": "ELEC-4K-TV-55",
        "name": "55 inch 4K Smart Television",
        "price": 649.99,
        "stock": 132,
        "active": True,
        "category": 1,
        "tags": ["television", "4k", "smart-home"],
        "dims": {"width_cm": 123.4, "height_cm": 71.2, "depth_cm": 8.5, "weight_kg": 14.75},
        "updated_at": 1757000000,
    },
    {
        "id": 1002,
        "sku": "APP-HOODIE-BLK-L",
        "name": "Heavyweight Cotton Hoodie",
        "price": 59.5,
        "stock": 940,
        "active": True,
        "category": 2,
        "tags": ["apparel", "cotton", "unisex"],
        "dims": {"width_cm": 55.0, "height_cm": 70.0, "depth_cm": 3.0, "weight_kg": 0.82},
        "updated_at": 1757000111,
    },
    {
        "id": 1003,
        "sku": "GRO-COFFEE-1KG",
        "name": "Single Origin Coffee Beans 1kg",
        "price": 24.0,
        "stock": 0,
        "active": False,
        "category": 3,
        "tags": ["coffee", "arabica"],
        "dims": {"width_cm": 14.0, "height_cm": 30.0, "depth_cm": 9.0, "weight_kg": 1.02},
        "updated_at": 1757000222,
    },
    {
        "id": 1004,
        "sku": "IND-BEARING-6204",
        "name": "Deep Groove Ball Bearing 6204",
        "price": 3.85,
        "stock": 15420,
        "active": True,
        "category": 4,
        "tags": ["bearing", "steel", "iso"],
        "dims": {"width_cm": 4.7, "height_cm": 4.7, "depth_cm": 1.4, "weight_kg": 0.11},
        "updated_at": 1757000333,
    },
    {
        "id": 1005,
        "sku": "ELEC-USBC-HUB-7",
        "name": "7-Port USB-C Hub with PD",
        "price": 89.95,
        "stock": 271,
        "active": True,
        "category": 1,
        "tags": ["usb-c", "hub", "accessory"],
        "dims": {"width_cm": 11.0, "height_cm": 3.2, "depth_cm": 5.6, "weight_kg": 0.19},
        "updated_at": 1757000444,
    },
]

BY_ID = {p["id"]: p for p in PRODUCTS}


def as_rest_json(product):
    """REST representation: enum rendered as a human readable string, which is
    what a typical JSON API would do."""
    out = dict(product)
    out["category"] = CATEGORY_NAMES[product["category"]]
    return out
