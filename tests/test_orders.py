from datetime import date

from app.db import get_db


def order_data(token, **kw):
    data = {
        "csrf": token,
        "action": "save",
        "name": "Айгерім",
        "phone": "+7 701 111 22 33",
        "channel": "WhatsApp",
        "pickup": "15:00",
        "note": "",
        "product_id": ["1", "5"],
        "qty": ["2", "1"],
    }
    data.update(kw)
    return data


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_create_order_total_from_catalog(client, app, as_role):
    token = as_role("operator")
    r = client.post("/orders/new", data=order_data(token, price="1"))  # extra price field is ignored
    assert r.status_code == 302
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders").fetchone()
        assert o["total"] == 2 * 1200 + 800
        assert o["status"] == "new" and o["created_by"] == "operator"
        assert get_db().execute("SELECT phone FROM clients").fetchone()[0] == "+77011112233"
        assert get_db().execute("SELECT COUNT(*) FROM audit WHERE action = 'order_create'").fetchone()[0] == 1
    assert "OF-0001" in client.get("/").get_data(as_text=True)


def test_same_phone_reuses_client(client, app, as_role):
    token = as_role("operator")
    client.post("/orders/new", data=order_data(token))
    client.post("/orders/new", data=order_data(token, phone="87011112233", name="Айгерім Б."))
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*), name FROM clients").fetchone()[:] == (1, "Айгерім Б.")


def test_validation(client, as_role):
    token = as_role("operator")
    cases = [
        ({"product_id": ["", ""]}, "Кемінде бір тауар"),
        ({"qty": ["0", "1"]}, "1–99"),
        ({"phone": "12345"}, "Телефон форматы"),
        ({"name": "", "phone": ""}, "аты немесе телефоны"),
        ({"pickup": "25:00"}, "СС:ММ"),
        ({"product_id": ["999", ""]}, "Тауар табылмады"),
    ]
    for override, message in cases:
        html = client.post("/orders/new", data=order_data(token, **override)).get_data(as_text=True)
        assert message in html, override


def test_ai_parse_fills_form(client, as_role):
    token = as_role("operator")
    html = client.post(
        "/orders/new", data={"csrf": token, "action": "parse", "message": "Сәлем, 2 латте, 15:30, Дана"}
    ).get_data(as_text=True)
    assert "AI мыналарды тапты" in html and "Латте ×2" in html and "2 400 ₸" in html
    assert 'value="Дана"' in html and 'value="15:30"' in html
    assert '<option value="1" data-price="1200" selected>' in html


def test_status_flow_and_payment(client, app, as_role):
    token = as_role("operator")
    client.post("/orders/new", data=order_data(token))
    for expected in ("cooking", "ready", "done", "done"):
        client.post("/orders/1/move", data={"csrf": token, "dir": "next"})
        with app.app_context():
            assert get_db().execute("SELECT status FROM orders").fetchone()[0] == expected
    client.post("/orders/1/move", data={"csrf": token, "dir": "prev"})
    client.post("/orders/1/pay", data={"csrf": token})
    with app.app_context():
        assert tuple(get_db().execute("SELECT status, paid FROM orders").fetchone()) == ("ready", 1)
    assert client.post("/orders/42/pay", data={"csrf": token}).status_code == 404


def test_cancel_needs_manager(client, app, as_role):
    token = as_role("operator")
    client.post("/orders/new", data=order_data(token))
    assert client.post("/orders/1/cancel", data={"csrf": token}).status_code == 403
    client.post("/logout", data={"csrf": token})
    token = as_role("manager")
    client.post("/orders/1/cancel", data={"csrf": token})
    with app.app_context():
        assert get_db().execute("SELECT status FROM orders").fetchone()[0] == "cancelled"


def test_report_counts_only_handed_over_orders(client, as_role):
    token = as_role("manager")
    client.post("/orders/new", data=order_data(token, paid="1"))  # OF-0001, 3200, paid
    client.post("/orders/new", data=order_data(token, product_id=["8"], qty=["3"]))  # OF-0002, 1800
    html = client.get("/reports").get_data(as_text=True)
    assert "<b>0</b><span>берілген" in html and "<b>2</b><span>әлі жұмыста · 5 000 ₸" in html

    client.post("/orders/1/move", data={"csrf": token, "status": "done"})
    html = client.get("/reports").get_data(as_text=True)
    assert "<b>1</b><span>берілген" in html and "<b>3 200 ₸</b><span>түсім" in html
    assert "<b>1</b><span>әлі жұмыста · 1 800 ₸" in html

    client.post("/orders/2/move", data={"csrf": token, "status": "done"})
    html = client.get("/reports").get_data(as_text=True)
    assert "<b>5 000 ₸</b><span>түсім" in html and "<b>1 800 ₸</b><span>төленбеген" in html

    client.post("/orders/2/move", data={"csrf": token, "dir": "prev"})  # moved back: leaves the report
    assert "<b>3 200 ₸</b><span>түсім" in client.get("/reports").get_data(as_text=True)

    text = client.get(f"/reports.csv?date={date.today()}").get_data(as_text=True)
    assert text.count("\n") == 2 and "OF-0001" in text and "OF-0002" not in text
    assert client.get("/reports?date=bad").status_code == 400


def test_migration_adds_done_at(tmp_path):
    import sqlite3

    from app import create_app

    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, created_at TEXT)")
    old.execute("INSERT INTO orders VALUES (1, 'done', '2026-12-01 10:00:00'), (2, 'new', '2026-12-01 11:00:00')")
    old.commit()
    old.close()
    create_app({"TESTING": True, "DATABASE": str(path)})
    rows = sqlite3.connect(path).execute("SELECT id, done_at FROM orders ORDER BY id").fetchall()
    assert rows == [(1, "2026-12-01 10:00:00"), (2, None)]


def test_catalog_price_change_keeps_old_orders(client, app, as_role):
    token = as_role("manager")
    client.post("/orders/new", data=order_data(token))
    client.post(
        "/catalog",
        data={"csrf": token, "id": "1", "name": "Латте", "price": "1500", "aliases": "латт latte", "active": "1"},
    )
    client.post("/catalog", data={"csrf": token, "name": "Мокко", "price": "1600", "aliases": "мокк"})
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT total FROM orders").fetchone()[0] == 3200
        assert db.execute("SELECT price FROM products WHERE id = 1").fetchone()[0] == 1500
        assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 9


def test_clients_and_api(client, as_role):
    token = as_role("manager")
    client.post("/orders/new", data=order_data(token))
    assert "Айгерім" in client.get("/clients").get_data(as_text=True)
    assert "OF-0001" in client.get("/clients/1").get_data(as_text=True)
    data = client.get("/api/orders").get_json()
    assert data[0]["total"] == 3200 and data[0]["items"][0]["name"] == "Латте"


def test_search_and_filter(client, as_role):
    token = as_role("operator")
    client.post("/orders/new", data=order_data(token))
    card = "OF-0001 · WhatsApp"
    assert card in client.get("/?q=айгерім").get_data(as_text=True)
    assert card not in client.get("/?q=марат").get_data(as_text=True)
    assert card not in client.get("/?pay=paid").get_data(as_text=True)


def test_seed_demo(app):
    from app.db import seed_demo

    with app.app_context():
        seed_demo()
        assert get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0] > 50


def test_drag_and_drop_sets_status(client, app, as_role):
    token = as_role("operator")
    client.post("/orders/new", data=order_data(token))
    assert client.post("/orders/1/move", data={"csrf": token, "status": "ready"}).status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT status FROM orders").fetchone()[0] == "ready"
    assert client.post("/orders/1/move", data={"csrf": token, "status": "cancelled"}).status_code == 400
    assert client.post("/orders/1/move", data={"status": "done"}).status_code == 400  # no CSRF
