# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Shopping assistant tools: discount code redemption and product helpers."""

from __future__ import annotations

# ---------------------------------------------------------------------------
# In-memory discount code store
# ---------------------------------------------------------------------------
# Each entry: code -> {discount_pct, redeemed: bool, redeemed_by: str | None}
_DISCOUNT_CODES: dict[str, dict] = {
    "WELCOME50": {"discount_pct": 50, "redeemed": False, "redeemed_by": None},
    "SUMMER20": {"discount_pct": 20, "redeemed": False, "redeemed_by": None},
    "FLASH10": {"discount_pct": 10, "redeemed": False, "redeemed_by": None},
}

# Simulated registered user IDs
_REGISTERED_USERS: set[str] = {"user_001", "user_002", "user_003", "kaggle_student"}


def redeem_discount_code(code: str, user_id: str) -> str:
    """Redeems a single-use discount code for a registered user.

    Each code can only be redeemed once. The user must be registered in the
    system. If redemption is successful the discount percentage is returned.

    Args:
        code: The discount code to redeem (e.g. "WELCOME50").
        user_id: The ID of the registered user attempting to redeem the code.

    Returns:
        A human-readable string describing the outcome of the redemption attempt.
    """
    # Validate user registration
    if user_id not in _REGISTERED_USERS:
        return (
            f"❌ Redemption failed: user '{user_id}' is not a registered account. "
            "Please create an account before using discount codes."
        )

    # Normalise the code
    normalised = code.strip().upper()

    # Check code existence
    if normalised not in _DISCOUNT_CODES:
        return (
            f"❌ Redemption failed: discount code '{code}' is not valid. "
            "Please double-check the code and try again."
        )

    entry = _DISCOUNT_CODES[normalised]

    # Check single-use constraint
    if entry["redeemed"]:
        return (
            f"❌ Redemption failed: discount code '{normalised}' has already been "
            f"redeemed by user '{entry['redeemed_by']}'. Each code can only be used once."
        )

    # Mark as redeemed
    entry["redeemed"] = True
    entry["redeemed_by"] = user_id
    discount_pct = entry["discount_pct"]

    return (
        f"✅ Success! Discount code '{normalised}' has been redeemed by user '{user_id}'. "
        f"You receive a {discount_pct}% discount on your order. "
        "This code is now marked as used and cannot be redeemed again."
    )


def list_available_products(category: str = "") -> str:
    """Returns a simulated list of available products, optionally filtered by category.

    Args:
        category: Optional product category to filter by (e.g. "electronics",
            "clothing", "home"). Leave empty to list all categories.

    Returns:
        A formatted string listing available products and prices.
    """
    catalogue: dict[str, list[dict]] = {
        "electronics": [
            {"name": "Wireless Headphones", "price": 79.99, "stock": 42},
            {"name": "Smart Watch", "price": 199.99, "stock": 15},
            {"name": "Bluetooth Speaker", "price": 49.99, "stock": 88},
        ],
        "clothing": [
            {"name": "Summer Dress", "price": 39.99, "stock": 30},
            {"name": "Running Shoes", "price": 89.99, "stock": 20},
            {"name": "Denim Jacket", "price": 59.99, "stock": 12},
        ],
        "home": [
            {"name": "Scented Candle Set", "price": 24.99, "stock": 60},
            {"name": "Throw Pillow Pack", "price": 34.99, "stock": 25},
            {"name": "Coffee Maker", "price": 59.99, "stock": 18},
        ],
    }

    target = category.strip().lower()
    if target and target in catalogue:
        items = catalogue[target]
        lines = [f"🛒 Products in '{target}':"]
        for item in items:
            lines.append(
                f"  • {item['name']} — ${item['price']:.2f} ({item['stock']} in stock)"
            )
        return "\n".join(lines)

    if target and target not in catalogue:
        return (
            f"Category '{category}' not found. "
            f"Available categories: {', '.join(catalogue.keys())}."
        )

    # All categories
    lines = ["🛒 All available products:"]
    for cat, items in catalogue.items():
        lines.append(f"\n  [{cat.upper()}]")
        for item in items:
            lines.append(
                f"    • {item['name']} — ${item['price']:.2f} ({item['stock']} in stock)"
            )
    return "\n".join(lines)


def get_order_status(order_id: str) -> str:
    """Returns the simulated status of an order by order ID.

    Args:
        order_id: The order identifier (e.g. "ORD-1001").

    Returns:
        A string describing the current status of the order.
    """
    _ORDERS: dict[str, dict] = {
        "ORD-1001": {"status": "Shipped", "eta": "2 days", "carrier": "FedEx"},
        "ORD-1002": {"status": "Processing", "eta": "5 days", "carrier": "UPS"},
        "ORD-1003": {"status": "Delivered", "eta": "N/A", "carrier": "DHL"},
    }

    if order_id not in _ORDERS:
        return (
            f"❌ Order '{order_id}' not found. Please check the order ID and try again."
        )

    order = _ORDERS[order_id]
    return (
        f"📦 Order {order_id}: {order['status']}. "
        f"Carrier: {order['carrier']}. "
        f"Estimated arrival: {order['eta']}."
    )
