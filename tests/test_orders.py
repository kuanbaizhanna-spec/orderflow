from datetime import date

from conftest import csrf

from app.db import get_db

TEST_CARD = {"card_number": "4242 4242 4242 4242", "card_expiry": "12/39", "card_cvv": "123"}


def paid_order(client, token, order_id, method="cash", **kw):
    """Create an order and pay for it through the payment page, like the operator does."""
    client.post("/", data=order_data(token, **kw))
    pay = {"cash": {"received": "100000"}, "card": TEST_CARD}[method]
    client.post(f"/orders/{order_id}/pay", data={"csrf": token, "method": method, **pay})


def order_data(token, **kw):
    data = {
        "csrf": token,
        "action": "save",
        "name": "Айгерім",
        "phone": "+7 701 111 22 33",
        "channel": "WhatsApp",
        "kind": "pickup",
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
    r = client.post("/", data=order_data(token, price="1"))  # extra price field is ignored
    assert r.status_code == 302
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders").fetchone()
        assert o["total"] == 2 * 1200 + 800
        assert o["status"] == "new" and o["created_by"] == "operator"
        assert get_db().execute("SELECT phone FROM clients").fetchone()[0] == "+77011112233"
        assert get_db().execute("SELECT COUNT(*) FROM audit WHERE action = 'order_create'").fetchone()[0] == 1
    assert "OF-0001" in client.get("/board").get_data(as_text=True)


def test_same_phone_reuses_client(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    client.post("/", data=order_data(token, phone="87011112233", name="Айгерім Б."))
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*), name FROM clients").fetchone()[:] == (1, "Айгерім Б.")


def test_validation(client, as_role):
    token = as_role("operator")
    cases = [
        ({"product_id": ["", ""]}, "Кемінде бір тауар"),
        ({"qty": ["100", "1"]}, "1–99"),
        ({"qty": ["0", "0"]}, "Кемінде бір тауар"),
        ({"phone": "12345"}, "Телефон форматы"),
        ({"name": "", "phone": ""}, "Телефон нөміріңізді жазыңыз"),
        ({"pickup": "25:00"}, "СС:ММ"),
        ({"product_id": ["999", ""]}, "Тауар табылмады"),
    ]
    for override, message in cases:
        html = client.post("/", data=order_data(token, **override)).get_data(as_text=True)
        assert message in html, override


def test_ai_fills_the_cart(client):
    token = csrf(client, "/")
    html = client.post(
        "/", data={"csrf": token, "action": "parse", "message": "2 латте, Абай даңғылы 45-ке жеткізіңіз, 15:30, Дана"}
    ).get_data(as_text=True)
    assert "Себетке салдық:</b> Латте ×2" in html
    assert 'value="Дана"' in html and 'value="15:30"' in html and 'value="Абай даңғылы 45"' in html
    assert 'value="delivery" checked' in html
    assert 'name="qty" type="number" min="0" max="99" value="2" data-price="1200"' in html


def test_status_flow_and_payment(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    for expected in ("cooking", "ready", "done", "done"):
        client.post("/orders/1/move", data={"csrf": token, "dir": "next"})
        with app.app_context():
            assert get_db().execute("SELECT status FROM orders").fetchone()[0] == expected
    client.post("/orders/1/move", data={"csrf": token, "dir": "prev"})
    client.post("/orders/1/pay", data={"csrf": token, "method": "card", **TEST_CARD})
    with app.app_context():
        assert tuple(get_db().execute("SELECT status, paid FROM orders").fetchone()) == ("ready", 1)
    assert client.post("/orders/42/pay", data={"csrf": token}).status_code == 404


def test_cancel_needs_manager(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    assert client.post("/orders/1/cancel", data={"csrf": token}).status_code == 403
    client.post("/logout", data={"csrf": token})
    token = as_role("manager")
    client.post("/orders/1/cancel", data={"csrf": token})
    with app.app_context():
        assert get_db().execute("SELECT status FROM orders").fetchone()[0] == "cancelled"


def test_report_counts_only_handed_over_orders(client, as_role):
    token = as_role("manager")
    paid_order(client, token, 1)  # OF-0001, 3200, paid
    client.post("/", data=order_data(token, product_id=["8"], qty=["3"]))  # OF-0002, 1800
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
    client.post("/", data=order_data(token))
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
    client.post("/", data=order_data(token))
    assert "Айгерім" in client.get("/clients").get_data(as_text=True)
    assert "OF-0001" in client.get("/clients/1").get_data(as_text=True)
    data = client.get("/api/orders").get_json()
    assert data[0]["total"] == 3200 and data[0]["items"][0]["name"] == "Латте"


def test_search_and_filter(client, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    card = 'data-id="1"'
    assert card in client.get("/board?q=айгерім").get_data(as_text=True)
    assert card not in client.get("/board?q=марат").get_data(as_text=True)
    assert card not in client.get("/board?pay=paid").get_data(as_text=True)


def test_seed_demo(app):
    from app.db import seed_demo

    with app.app_context():
        seed_demo()
        assert get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0] > 50


def test_drag_and_drop_sets_status(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    assert client.post("/orders/1/move", data={"csrf": token, "status": "ready"}).status_code == 302
    with app.app_context():
        assert get_db().execute("SELECT status FROM orders").fetchone()[0] == "ready"
    assert client.post("/orders/1/move", data={"csrf": token, "status": "cancelled"}).status_code == 400
    assert client.post("/orders/1/move", data={"status": "done"}).status_code == 400  # no CSRF


def test_delivery_needs_address(client, app, as_role):
    token = as_role("operator")
    html = client.post("/", data=order_data(token, kind="delivery")).get_data(as_text=True)
    assert "Жеткізу үшін мекенжай керек" in html
    client.post("/", data=order_data(token, kind="delivery", address="Абай даңғылы 45"))
    client.post("/", data=order_data(token, kind="hall", address="ignored"))
    with app.app_context():
        rows = get_db().execute("SELECT kind, address FROM orders ORDER BY id").fetchall()
        assert [tuple(r) for r in rows] == [("delivery", "Абай даңғылы 45"), ("hall", "")]
    assert "📍 Абай даңғылы 45" in client.get("/board").get_data(as_text=True)


def test_courier_flow(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token, kind="delivery", address="Төле би 120"))
    client.post("/logout", data={"csrf": token})

    token = as_role("courier")
    assert client.get("/board").status_code == 403  # courier has no board
    html = client.get("/deliveries").get_data(as_text=True)
    assert "Төле би 120" in html and "Асханада дайындалып жатыр" in html
    client.post("/orders/1/take", data={"csrf": token})  # not ready yet
    with app.app_context():
        assert get_db().execute("SELECT courier FROM orders").fetchone()[0] is None
        get_db().execute("UPDATE orders SET status = 'ready'")
        get_db().commit()
    client.post("/orders/1/take", data={"csrf": token})
    assert "💳 Төлем қабылдау" in client.get("/deliveries").get_data(as_text=True)
    client.post("/orders/1/delivered", data={"csrf": token})  # not paid yet: refused
    with app.app_context():
        assert get_db().execute("SELECT status FROM orders").fetchone()[0] == "ready"
    client.post("/orders/1/pay", data={"csrf": token, "method": "cash", "received": "5000"})
    assert "✓ Жеткізілді" in client.get("/deliveries").get_data(as_text=True)
    client.post("/orders/1/delivered", data={"csrf": token})
    with app.app_context():
        o = get_db().execute("SELECT status, courier, done_at FROM orders").fetchone()
        assert o["status"] == "done" and o["courier"] == "courier" and o["done_at"]
    assert client.post("/orders/1/delivered", data={"csrf": token}).status_code == 403


def test_courier_cannot_deliver_someone_elses_order(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token, kind="delivery", address="Төле би 120"))
    with app.app_context():
        get_db().execute("UPDATE orders SET status = 'ready', courier = 'other'")
        get_db().commit()
    client.post("/logout", data={"csrf": token})
    token = as_role("courier")
    assert client.post("/orders/1/delivered", data={"csrf": token}).status_code == 403


def test_migration_adds_delivery_columns_and_courier_role(tmp_path):
    import sqlite3

    from app import create_app

    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
          role TEXT NOT NULL CHECK (role IN ('operator', 'manager', 'admin')),
          failed INTEGER NOT NULL DEFAULT 0, locked_until TEXT);
        INSERT INTO users (username, password_hash, role) VALUES ('admin', 'x', 'admin');
        CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, created_at TEXT);
    """)
    old.close()
    create_app({"TESTING": True, "DATABASE": str(path)})
    db = sqlite3.connect(path)
    assert {"kind", "address", "courier", "done_at", "pay_method", "paid_at", "cash_received"} <= {
        r[1] for r in db.execute("PRAGMA table_info(orders)")
    }
    db.execute("INSERT INTO users (username, password_hash, role) VALUES ('kurier', 'x', 'courier')")
    assert db.execute("SELECT username FROM users ORDER BY id").fetchall() == [("admin",), ("kurier",)]


def test_payment_methods_and_cash_change(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))  # 3200
    assert "Төлеуге: <b>3 200 ₸</b>" in client.get("/orders/1/pay").get_data(as_text=True)
    html = client.post("/orders/1/pay", data={"csrf": token, "method": "cash", "received": "3000"}).get_data(
        as_text=True
    )
    assert "кемінде 3 200 ₸" in html
    html = client.post("/orders/1/pay", data={"csrf": token, "method": "bitcoin"}).get_data(as_text=True)
    assert "Төлем тәсілін таңдаңыз" in html
    r = client.post("/orders/1/pay", data={"csrf": token, "method": "cash", "received": "5000"}, follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "Қайтару</span><span>1 800 ₸" in html and "Берілген сома</span><span>5 000 ₸" in html
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders").fetchone()
        assert (o["paid"], o["pay_method"], o["paid_by"], o["cash_received"]) == (1, "cash", "operator", 5000)
    assert "Төленді · Қолма-қол" in client.get("/board").get_data(as_text=True)
    assert "бұрын төленген" in client.get("/orders/1/pay", follow_redirects=True).get_data(as_text=True)


def test_only_manager_cancels_payment(client, app, as_role):
    token = as_role("operator")
    paid_order(client, token, 1, "card")
    assert client.post("/orders/1/unpay", data={"csrf": token}).status_code == 403
    client.post("/logout", data={"csrf": token})
    token = as_role("manager")
    client.post("/orders/1/unpay", data={"csrf": token})
    with app.app_context():
        o = get_db().execute("SELECT paid, pay_method, paid_at FROM orders").fetchone()
        assert tuple(o) == (0, None, None)
        assert get_db().execute("SELECT COUNT(*) FROM audit WHERE action = 'payment_cancel'").fetchone()[0] == 1


def test_courier_cannot_take_money_for_other_orders(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token, kind="delivery", address="Төле би 120"))
    client.post("/logout", data={"csrf": token})
    token = as_role("courier")
    assert client.get("/orders/1/pay").status_code == 403


def test_report_cash_desk_by_method(client, as_role):
    token = as_role("manager")
    paid_order(client, token, 1)  # 3200
    paid_order(client, token, 2, "card", product_id=["8"], qty=["3"])  # 1800
    for i in (1, 2):
        client.post(f"/orders/{i}/move", data={"csrf": token, "status": "done"})
    html = client.get("/reports").get_data(as_text=True)
    assert "<b>3 200 ₸</b><span>Қолма-қол" in html and "<b>1 800 ₸</b><span>Карта" in html
    assert "Қолма-қол" in client.get("/reports.csv").get_data(as_text=True)


def test_old_kaspi_payments_become_card(tmp_path):
    import sqlite3

    from app import create_app

    path = tmp_path / "k.sqlite"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, created_at TEXT, pay_method TEXT)")
    old.execute("INSERT INTO orders VALUES (1, 'done', '2026-12-01 10:00:00', 'kaspi')")
    old.commit()
    old.close()
    create_app({"TESTING": True, "DATABASE": str(path)})
    assert sqlite3.connect(path).execute("SELECT pay_method FROM orders").fetchone()[0] == "card"


def test_card_payment_and_receipt(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))  # 3200
    r = client.post("/orders/1/pay", data={"csrf": token, "method": "card", **TEST_CARD}, follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "✓ Төлем қабылданды" in html and "**** **** **** 4242" in html and "МАҚҰЛДАНДЫ" in html
    with app.app_context():
        db = get_db()
        o = db.execute("SELECT * FROM orders").fetchone()
        assert (o["paid"], o["pay_method"], o["card_last4"]) == (1, "card", "4242") and len(o["auth_code"]) == 6
        # the full card number and CVV must not be stored anywhere
        dump = "\n".join(db.iterdump())
        assert "4242424242424242" not in dump and "4242 4242 4242 4242" not in dump and "'123'" not in dump
    assert "🧾 Чек" in client.get("/board").get_data(as_text=True)


def test_card_errors_and_decline(client, app, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    cases = [
        ({"card_number": "1234"}, "16 цифрдан"),
        ({"card_number": "4242 4242 4242 4241"}, "бақылау цифры"),
        ({"card_expiry": "01/20"}, "мерзімі өтіп кеткен"),
        ({"card_expiry": "13/30"}, "АА/ЖЖ"),
        ({"card_cvv": "12"}, "3 цифр"),
        ({"card_number": "4000 0000 0000 0002"}, "қаражат жеткіліксіз"),
    ]
    for override, message in cases:
        data = {"csrf": token, "method": "card", **TEST_CARD, **override}
        assert message in client.post("/orders/1/pay", data=data).get_data(as_text=True), override
    with app.app_context():
        assert get_db().execute("SELECT paid FROM orders").fetchone()[0] == 0
        assert get_db().execute("SELECT COUNT(*) FROM audit WHERE action = 'payment_declined'").fetchone()[0] == 6


def test_receipt_needs_payment(client, as_role):
    token = as_role("operator")
    client.post("/", data=order_data(token))
    assert client.get("/orders/1/receipt").status_code == 404


def test_customer_orders_without_login_and_tracks_it(client, app):
    token = csrf(client, "/")
    assert "Мәзір" in client.get("/").get_data(as_text=True)
    r = client.post("/", data=order_data(token))
    assert r.status_code == 302 and r.headers["Location"].startswith("/t/")
    link = r.headers["Location"]
    html = client.get(link).get_data(as_text=True)
    assert "Тапсырыс OF-0001" in html and 'class="now"' in html and "Алғанда төлейсіз" in html
    with app.app_context():
        o = get_db().execute("SELECT created_by, channel, paid FROM orders").fetchone()
        assert tuple(o) == ("сайт", "Сайт", 0)
        get_db().execute("UPDATE orders SET status = 'ready'")
        get_db().commit()
    assert "Алып кетуге дайын" in client.get(link).get_data(as_text=True)
    assert client.get("/t/not-a-real-token").status_code == 404
    assert client.get(link + "/receipt").status_code == 404  # not paid yet
    assert client.get("/board").status_code == 302  # customers never see the staff board


def test_customer_pays_by_card_on_the_site(client, app):
    token = csrf(client, "/")
    count = lambda: get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0]  # noqa: E731
    for extra, message in [
        ({"pay_method": "card"}, "16 цифрдан"),
        ({"pay_method": "card", **TEST_CARD, "card_number": "4000 0000 0000 0002"}, "қаражат жеткіліксіз"),
        ({"pay_method": "cash"}, "Сайтта қолма-қол төлем жоқ"),
    ]:
        html = client.post("/", data=order_data(token, **extra)).get_data(as_text=True)
        assert message in html and 'value="Айгерім"' in html, extra
        assert "4000" not in html.split('id="cn"')[1][:200]  # the card number is never echoed back
        with app.app_context():
            assert count() == 0
    r = client.post("/", data=order_data(token, pay_method="card", **TEST_CARD))
    link = r.headers["Location"]
    assert "Төленді · Карта" in client.get(link).get_data(as_text=True)
    receipt = client.get(link + "/receipt").get_data(as_text=True)
    assert "**** **** **** 4242" in receipt and "сайт (онлайн)" in receipt
    with app.app_context():
        assert tuple(get_db().execute("SELECT paid, pay_method, card_last4 FROM orders").fetchone()) == (
            1,
            "card",
            "4242",
        )
