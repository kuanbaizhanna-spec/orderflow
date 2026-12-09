import os
import random
import secrets
import sqlite3
from datetime import datetime, timedelta

import click
from flask import current_app, g
from werkzeug.security import generate_password_hash

PRODUCTS = [
    ("Латте", 1200, "латт latte"),
    ("Капучино", 1100, "капуч cappuc"),
    ("Американо", 900, "американ americ"),
    ("Раф", 1400, "раф raf"),
    ("Круассан", 800, "круасс croiss"),
    ("Чизкейк", 1500, "чизкейк cheesec"),
    ("Сэндвич", 1300, "сэндв сендв sandw"),
    ("Шай", 600, "шай чай tea"),
]


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def audit(action, details=""):
    user = g.user["username"] if g.get("user") else "-"
    get_db().execute(
        "INSERT INTO audit (at, user, action, details) VALUES (?, ?, ?, ?)",
        (now(), user, action, details),
    )


def init_db():
    with current_app.open_resource("schema.sql") as f:
        get_db().executescript(f.read().decode("utf-8"))
    migrate()


def migrate():
    """Add columns that older databases do not have yet."""
    db = get_db()
    cols = {r[1] for r in db.execute("PRAGMA table_info(orders)")}
    if not cols:
        return
    if "done_at" not in cols:
        db.execute("ALTER TABLE orders ADD COLUMN done_at TEXT")
        # old handed-over orders: best guess is the creation time
        db.execute("UPDATE orders SET done_at = created_at WHERE status = 'done'")
    for col, ddl in [
        ("kind", "TEXT NOT NULL DEFAULT 'pickup'"),
        ("address", "TEXT NOT NULL DEFAULT ''"),
        ("courier", "TEXT"),
        ("pay_method", "TEXT"),
        ("paid_at", "TEXT"),
        ("paid_by", "TEXT"),
        ("cash_received", "INTEGER"),
        ("card_last4", "TEXT"),
        ("auth_code", "TEXT"),
        ("track", "TEXT"),
        ("user_id", "INTEGER"),
    ]:
        if col not in cols:
            db.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
    # every order needs a tracking link, including ones made before the shop existed
    for (oid_,) in db.execute("SELECT id FROM orders WHERE track IS NULL").fetchall():
        db.execute("UPDATE orders SET track = ? WHERE id = ?", (secrets.token_urlsafe(12), oid_))
    # Kaspi was removed as a method: it was a cashless payment, so it counts as card
    db.execute("UPDATE orders SET pay_method = 'card' WHERE pay_method = 'kaspi'")
    users_sql = db.execute("SELECT sql FROM sqlite_master WHERE name = 'users'").fetchone()
    if users_sql and "'client'" not in users_sql[0]:
        # SQLite cannot change a CHECK constraint in place: rebuild the table with the new roles
        db.executescript("""
            ALTER TABLE users RENAME TO users_old;
            CREATE TABLE users (
              id INTEGER PRIMARY KEY,
              username TEXT UNIQUE NOT NULL,
              password_hash TEXT NOT NULL,
              role TEXT NOT NULL CHECK (role IN ('client', 'courier', 'operator', 'manager', 'admin')),
              failed INTEGER NOT NULL DEFAULT 0,
              locked_until TEXT,
              client_id INTEGER
            );
            INSERT INTO users (id, username, password_hash, role, failed, locked_until)
              SELECT id, username, password_hash, role, failed, locked_until FROM users_old;
            DROP TABLE users_old;
        """)
    db.commit()


def seed_base(password):
    """Users and catalog; does nothing if users already exist."""
    db = get_db()
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return False
    for role in ("admin", "manager", "operator", "courier"):
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (role, generate_password_hash(password), role),
        )
    db.executemany("INSERT INTO products (name, price, aliases) VALUES (?, ?, ?)", PRODUCTS)
    db.commit()
    return True


def seed_demo(days=7):
    """Example orders for the demo stand. Not real customer data."""
    db = get_db()
    rnd = random.Random(7)
    people = [
        ("Айгерім", "+77011112233"),
        ("Марат", "+77029998877"),
        ("Дана", "+77475556677"),
        ("Ерлан", "+77075554433"),
        ("Әсел", "+77781234567"),
        ("Нұрлан", "+77013332211"),
        ("Мадина", "+77058889900"),
        ("Тимур", "+77714445566"),
    ]
    for name, phone in people:
        db.execute("INSERT OR IGNORE INTO clients (name, phone, created_at) VALUES (?, ?, ?)", (name, phone, now()))
    clients = {r["phone"]: r["id"] for r in db.execute("SELECT id, phone FROM clients")}
    products = db.execute("SELECT * FROM products WHERE active = 1").fetchall()
    addresses = [
        "Абай даңғылы 45, 12 пәтер",
        "Төле би көшесі 120",
        "Жібек жолы 33, 2 подъезд",
        "Әл-Фараби 17, кеңсе 301",
        "Қонаев көшесі 8",
    ]
    today = datetime.now()
    for day in range(days - 1, -1, -1):
        n = 12 if day == 0 else rnd.randint(14, 22)
        last_hour = max(9, today.hour) if day == 0 else 20
        for k in range(n):
            created = (today - timedelta(days=day)).replace(
                hour=8 + k * (last_hour - 8) // n, minute=rnd.randrange(60), second=0
            )
            status = "done" if day else rnd.choice(["new", "new", "cooking", "cooking", "ready", "done"])
            base = created if status == "done" else max(created, today)
            pickup = (base + timedelta(minutes=rnd.randint(20, 80))).strftime("%H:%M")
            picked = {}
            for _ in range(rnd.randint(1, 3)):
                p = rnd.choice(products)
                picked[p["id"]] = (p, picked.get(p["id"], (p, 0))[1] + rnd.randint(1, 2))
            total = sum(p["price"] * q for p, q in picked.values())
            _, phone = rnd.choice(people)
            # demo shows more deliveries than the real 10% so the courier page is not empty
            kind = rnd.choice(["hall", "hall", "pickup", "delivery", "delivery"])
            paid = int(status == "done" or rnd.random() < 0.6)
            cur = db.execute(
                "INSERT INTO orders (client_id, channel, pickup, status, paid, total, created_at, created_by, done_at,"
                " kind, address, pay_method, paid_at, paid_by) VALUES (?, ?, ?, ?, ?, ?, ?, 'demo', ?, ?, ?, ?, ?, ?)",
                (
                    clients[phone],
                    "Сайт",
                    pickup,
                    status,
                    paid,
                    total,
                    created.strftime("%Y-%m-%d %H:%M:%S"),
                    (created + timedelta(minutes=rnd.randint(10, 40))).strftime("%Y-%m-%d %H:%M:%S")
                    if status == "done"
                    else None,
                    kind,
                    rnd.choice(addresses) if kind == "delivery" else "",
                    rnd.choice(["cash", "card"]) if paid else None,
                    created.strftime("%Y-%m-%d %H:%M:%S") if paid else None,
                    "demo" if paid else None,
                ),
            )
            db.executemany(
                "INSERT INTO order_items (order_id, product_id, name, price, qty) VALUES (?, ?, ?, ?, ?)",
                [(cur.lastrowid, p["id"], p["name"], p["price"], q) for p, q in picked.values()],
            )
    db.commit()
    migrate()  # gives demo orders their tracking links


@click.command("init-db")
def init_db_command():
    """Create tables (safe to run again)."""
    init_db()
    click.echo("Дерекқор дайын.")


@click.command("seed")
@click.option("--demo", is_flag=True, help="Демо тапсырыстарды да қосу.")
def seed_command(demo):
    """Create tables, default users and catalog."""
    init_db()
    password = os.environ.get("DEMO_PASSWORD", "orderflow2026")
    if seed_base(password):
        click.echo(f"Пайдаланушылар: admin / manager / operator / courier, құпиясөз: {password} (өзгертіңіз!)")
        if demo:
            seed_demo()
            click.echo("Демо тапсырыстар қосылды.")
    else:
        click.echo("Дерекқорда деректер бар, ештеңе өзгермеді.")


def init_app(app):
    app.teardown_appcontext(close_db)
    with app.app_context():
        migrate()
    app.cli.add_command(init_db_command)
    app.cli.add_command(seed_command)
