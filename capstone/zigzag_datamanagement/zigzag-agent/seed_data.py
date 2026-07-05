"""Generates data/zigzag.sqlite: a fake F&B chain + Buzzmetrics-style buzz DB.

Deterministic (fixed seed) so eval cases stay stable across runs. Run with:

    uv run python seed_data.py

Deliberately includes data-quality gaps so check_data_quality has something
to catch:
  - "Zigzag Riverside" (store 6) only has 3 orders — small-sample warning.
  - ~12% of orders have a NULL total_amount — missing-data warning.
  - ~15% of customers have a NULL phone — missing-data warning.
  - A handful of reviews embed a phone number/email in the comment text —
    PII-in-free-text redaction.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta

from faker import Faker

from utils.db import DATA_DIR, DB_PATH

SEED = 42
random.seed(SEED)
fake = Faker()
Faker.seed(SEED)

TODAY = date(2026, 7, 5)
DATA_START = TODAY - timedelta(days=3 * 365)  # 3 years of order history

REGIONS = ["South", "North", "Central"]

STORES = [
    # (name, region, opened_date)
    ("Zigzag District 1", "South", DATA_START),
    ("Zigzag Thu Duc", "South", DATA_START + timedelta(days=120)),
    ("Zigzag Binh Thanh", "South", DATA_START + timedelta(days=200)),
    ("Zigzag Cau Giay", "North", DATA_START + timedelta(days=60)),
    ("Zigzag Hoan Kiem", "North", DATA_START + timedelta(days=300)),
    # Deliberately sparse: opened 20 days ago, only 3 orders ever.
    ("Zigzag Riverside", "Central", TODAY - timedelta(days=20)),
]
SPARSE_STORE_INDEX = 5  # "Zigzag Riverside"
SPARSE_STORE_ORDER_COUNT = 3

PRODUCTS = [
    # (name, category, price)
    ("Americano", "Coffee", 39000),
    ("Cafe Sua Da", "Coffee", 35000),
    ("Caramel Macchiato", "Coffee", 55000),
    ("Cold Brew", "Coffee", 49000),
    ("Espresso Shot", "Coffee", 29000),
    ("Matcha Latte", "Tea", 52000),
    ("Peach Oolong Tea", "Tea", 45000),
    ("Jasmine Green Tea", "Tea", 39000),
    ("Thai Milk Tea", "Tea", 45000),
    ("Lychee Black Tea", "Tea", 42000),
    ("Croissant", "Pastry", 32000),
    ("Tiramisu Slice", "Pastry", 45000),
    ("Cheese Tart", "Pastry", 35000),
    ("Banana Bread", "Pastry", 30000),
    ("Potato Chips", "Snack", 25000),
    ("Mixed Nuts Cup", "Snack", 28000),
    ("Yogurt Parfait", "Snack", 38000),
    ("Egg Sandwich", "Snack", 40000),
]

MEMBERSHIP_TIERS = ["Bronze", "Silver", "Gold", "Platinum"]
CHANNELS = ["in_store", "app", "delivery_partner"]
CAMPAIGN_CHANNELS = ["Facebook", "TikTok", "Instagram"]
PLATFORMS = ["Facebook", "TikTok", "Instagram"]
SENTIMENTS = ["positive", "neutral", "negative"]
REVIEW_SOURCES = ["Google Maps", "App Store", "Facebook Page", "In-store Kiosk"]

CAMPAIGNS = [
    ("Summer Iced Tea Launch", DATA_START + timedelta(days=400), 30, 250_000_000, "TikTok"),
    ("Gold Member Double Points", DATA_START + timedelta(days=500), 21, 120_000_000, "Facebook"),
    ("Matcha Season", DATA_START + timedelta(days=650), 45, 300_000_000, "Instagram"),
    ("Back to School Combo", DATA_START + timedelta(days=800), 30, 150_000_000, "TikTok"),
    ("Tet Holiday Gift Set", DATA_START + timedelta(days=980), 25, 400_000_000, "Facebook"),
]

# A few review comments deliberately embed contact info to test redaction.
PII_LEAK_COMMENTS = [
    "Great matcha latte! Text me at 0901234567 if you have a referral code.",
    "Loved the service, reach out to me at customer.fan99@gmail.com for feedback.",
    "Ordered via delivery, driver called 0987654321 to confirm address.",
]
CLEAN_COMMENTS = [
    "Great coffee, friendly staff!",
    "A bit slow during rush hour but the drinks are worth it.",
    "My go-to spot for matcha latte.",
    "Store was out of oat milk, disappointing.",
    "Cozy place to work from, good wifi.",
    "Portion size for the pastry could be bigger.",
    "Best cold brew in the city.",
    "Staff forgot my order, had to ask twice.",
]


def random_date(start: date, end: date) -> date:
    span = (end - start).days
    return start + timedelta(days=random.randint(0, max(span, 0)))


_WEEKEND_BOOST = 1.35
_MAX_DATE_WEIGHT = 1.0 * _WEEKEND_BOOST


def weighted_order_date(start: date, end: date) -> date:
    """Picks an order date with a growth trend + weekend seasonality.

    Plain uniform-random dates make a monthly revenue chart look like flat
    noise, which doesn't read as a believable business. Rejection-samples
    against a weight that ramps from 0.4x (oldest) to 1.0x (most recent),
    times a 1.35x boost on Saturday/Sunday, so the same order volume
    trends upward over time and shows a realistic weekly rhythm.
    """
    span = max((end - start).days, 1)
    while True:
        day_offset = random.randint(0, span)
        candidate = start + timedelta(days=day_offset)
        growth_weight = 0.4 + 0.6 * (day_offset / span)
        weekend_weight = _WEEKEND_BOOST if candidate.weekday() >= 5 else 1.0
        acceptance = (growth_weight * weekend_weight) / _MAX_DATE_WEIGHT
        if random.random() < acceptance:
            return candidate


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT NOT NULL,
            region TEXT NOT NULL,
            membership_tier TEXT NOT NULL,
            join_date TEXT NOT NULL
        );

        CREATE TABLE stores (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            region TEXT NOT NULL,
            opened_date TEXT NOT NULL
        );

        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL
        );

        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            store_id INTEGER NOT NULL REFERENCES stores(id),
            order_date TEXT NOT NULL,
            total_amount REAL,
            channel TEXT NOT NULL
        );

        CREATE TABLE order_items (
            order_id INTEGER NOT NULL REFERENCES orders(id),
            product_id INTEGER NOT NULL REFERENCES products(id),
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE campaigns (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            budget REAL NOT NULL,
            channel TEXT NOT NULL
        );

        CREATE TABLE social_mentions (
            id INTEGER PRIMARY KEY,
            campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
            platform TEXT NOT NULL,
            post_date TEXT NOT NULL,
            sentiment TEXT NOT NULL,
            engagement_count INTEGER NOT NULL
        );

        CREATE TABLE reviews (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            store_id INTEGER NOT NULL REFERENCES stores(id),
            rating INTEGER NOT NULL,
            comment TEXT,
            review_date TEXT NOT NULL,
            source TEXT NOT NULL
        );
        """
    )


def seed_stores(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT INTO stores (id, name, region, opened_date) VALUES (?, ?, ?, ?)",
        [
            (i + 1, name, region, opened.isoformat())
            for i, (name, region, opened) in enumerate(STORES)
        ],
    )


def seed_products(conn: sqlite3.Connection) -> None:
    conn.executemany(
        "INSERT INTO products (id, name, category, price) VALUES (?, ?, ?, ?)",
        [(i + 1, name, cat, price) for i, (name, cat, price) in enumerate(PRODUCTS)],
    )


def seed_customers(conn: sqlite3.Connection, n: int = 200) -> None:
    rows = []
    for i in range(1, n + 1):
        join_date = random_date(DATA_START, TODAY)
        # ~15% missing phone, deliberately, to clear the 10% missing-data
        # warning threshold in check_data_quality.
        phone = None if random.random() < 0.15 else fake.phone_number()
        rows.append(
            (
                i,
                fake.name(),
                phone,
                fake.unique.email(),
                random.choice(REGIONS),
                random.choices(
                    MEMBERSHIP_TIERS, weights=[40, 30, 20, 10], k=1
                )[0],
                join_date.isoformat(),
            )
        )
    conn.executemany(
        "INSERT INTO customers "
        "(id, name, phone, email, region, membership_tier, join_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


def seed_orders_and_items(
    conn: sqlite3.Connection, n_customers: int = 200, n_orders: int = 3000
) -> None:
    order_rows = []
    item_rows = []
    order_id = 1

    regular_store_ids = [i + 1 for i in range(len(STORES)) if i != SPARSE_STORE_INDEX]

    for _ in range(n_orders):
        customer_id = random.randint(1, n_customers)
        store_id = random.choice(regular_store_ids)
        order_date = weighted_order_date(DATA_START, TODAY)
        n_items = random.randint(1, 4)
        items = random.sample(PRODUCTS, k=min(n_items, len(PRODUCTS)))
        item_total = 0.0
        for product in items:
            qty = random.randint(1, 3)
            unit_price = product[2]
            item_total += qty * unit_price
            item_rows.append((order_id, PRODUCTS.index(product) + 1, qty, unit_price))

        # ~12% of orders missing total_amount, deliberately, to clear the
        # 10% missing-data warning threshold in check_data_quality.
        total_amount = None if random.random() < 0.12 else round(item_total, 0)
        channel = random.choices(CHANNELS, weights=[55, 30, 15], k=1)[0]
        order_rows.append(
            (order_id, customer_id, store_id, order_date.isoformat(), total_amount, channel)
        )
        order_id += 1

    # The sparse "newly opened" store: exactly 3 orders, all after opening.
    sparse_store_id = SPARSE_STORE_INDEX + 1
    sparse_opened = STORES[SPARSE_STORE_INDEX][2]
    for _ in range(SPARSE_STORE_ORDER_COUNT):
        customer_id = random.randint(1, n_customers)
        order_date = random_date(sparse_opened, TODAY)
        product = random.choice(PRODUCTS)
        qty = random.randint(1, 2)
        unit_price = product[2]
        item_rows.append((order_id, PRODUCTS.index(product) + 1, qty, unit_price))
        order_rows.append(
            (
                order_id,
                customer_id,
                sparse_store_id,
                order_date.isoformat(),
                round(qty * unit_price, 0),
                "in_store",
            )
        )
        order_id += 1

    conn.executemany(
        "INSERT INTO orders "
        "(id, customer_id, store_id, order_date, total_amount, channel) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        order_rows,
    )
    conn.executemany(
        "INSERT INTO order_items (order_id, product_id, quantity, unit_price) "
        "VALUES (?, ?, ?, ?)",
        item_rows,
    )


def seed_campaigns(conn: sqlite3.Connection) -> None:
    rows = []
    for i, (name, start, duration_days, budget, channel) in enumerate(CAMPAIGNS):
        end = start + timedelta(days=duration_days)
        rows.append((i + 1, name, start.isoformat(), end.isoformat(), budget, channel))
    conn.executemany(
        "INSERT INTO campaigns (id, name, start_date, end_date, budget, channel) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )


def seed_social_mentions(conn: sqlite3.Connection, n: int = 400) -> None:
    rows = []
    for i in range(1, n + 1):
        campaign_id = random.randint(1, len(CAMPAIGNS))
        _, start, duration_days, _, _ = CAMPAIGNS[campaign_id - 1]
        end = start + timedelta(days=duration_days)
        post_date = random_date(start, end)
        sentiment = random.choices(SENTIMENTS, weights=[50, 35, 15], k=1)[0]
        engagement = int(random.lognormvariate(4, 1.2))
        rows.append(
            (i, campaign_id, random.choice(PLATFORMS), post_date.isoformat(), sentiment, engagement)
        )
    conn.executemany(
        "INSERT INTO social_mentions "
        "(id, campaign_id, platform, post_date, sentiment, engagement_count) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )


def seed_reviews(conn: sqlite3.Connection, n_customers: int = 200, n: int = 40) -> None:
    rows = []
    for i in range(1, n + 1):
        customer_id = random.randint(1, n_customers)
        store_id = random.randint(1, len(STORES))
        rating = random.choices([1, 2, 3, 4, 5], weights=[5, 5, 15, 35, 40], k=1)[0]
        if i <= len(PII_LEAK_COMMENTS):
            comment = PII_LEAK_COMMENTS[i - 1]
        else:
            comment = random.choice(CLEAN_COMMENTS)
        review_date = random_date(DATA_START, TODAY)
        rows.append(
            (i, customer_id, store_id, rating, comment, review_date.isoformat(), random.choice(REVIEW_SOURCES))
        )
    conn.executemany(
        "INSERT INTO reviews "
        "(id, customer_id, store_id, rating, comment, review_date, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    try:
        create_schema(conn)
        seed_stores(conn)
        seed_products(conn)
        seed_customers(conn)
        seed_orders_and_items(conn)
        seed_campaigns(conn)
        seed_social_mentions(conn)
        seed_reviews(conn)
        conn.commit()
    finally:
        conn.close()

    print(f"Seeded {DB_PATH}")
    conn = sqlite3.connect(DB_PATH)
    for table in (
        "customers",
        "stores",
        "products",
        "orders",
        "order_items",
        "campaigns",
        "social_mentions",
        "reviews",
    ):
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table}: {count} rows")
    conn.close()


if __name__ == "__main__":
    main()
