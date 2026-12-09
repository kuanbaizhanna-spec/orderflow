from conftest import csrf
from test_orders import order_data

from app.db import get_db


def register(client, phone="+7 701 111 22 33", name="Айгерім", password="secret-pass"):  # noqa: S107 (test-only)
    token = csrf(client, "/register")
    return client.post(
        "/register", data={"csrf": token, "name": name, "phone": phone, "password": password, "password2": password}
    )


def test_register_validation(client):
    token = csrf(client, "/register")
    base = {
        "csrf": token,
        "name": "Дана",
        "phone": "+7 747 555 66 77",
        "password": "secret-pass",
        "password2": "secret-pass",
    }
    for override, message in [
        ({"name": ""}, "Атыңызды"),
        ({"phone": "123"}, "Телефон форматы"),
        ({"password": "short", "password2": "short"}, "8 таңба"),
        ({"password2": "other-pass"}, "сәйкес келмейді"),
    ]:
        assert message in client.post("/register", data={**base, **override}).get_data(as_text=True), override


def test_register_login_with_phone_and_prefilled_shop(client, app):
    r = register(client)
    assert r.headers["Location"] == "/"
    html = client.get("/").get_data(as_text=True)
    assert 'value="Айгерім"' in html and 'value="+77011112233"' in html and "readonly" in html
    assert "Менің тапсырыстарым" in html and "👤 Айгерім" in html
    token = csrf(client, "/")
    client.post("/logout", data={"csrf": token})
    assert "аккаунт бар" in register(client).get_data(as_text=True)  # same phone twice
    token = csrf(client)
    r = client.post("/login", data={"username": "8 (701) 111-22-33", "password": "secret-pass", "csrf": token})
    assert r.headers["Location"] == "/"
    with app.app_context():
        u = get_db().execute("SELECT role, client_id FROM users WHERE username = '+77011112233'").fetchone()
        assert u["role"] == "client" and u["client_id"]


def test_client_orders_history_and_repeat(client, app):
    register(client)
    token = csrf(client, "/")
    # a different phone in the form is ignored: account orders use the account phone
    client.post("/", data=order_data(token, phone="+7 700 000 00 00", kind="delivery", address="Абай 45"))
    html = client.get("/me").get_data(as_text=True)
    assert "OF-0001" in html and "Абай 45" in html and "Қабылданды" in html
    with app.app_context():
        o = get_db().execute("SELECT o.user_id, c.phone FROM orders o JOIN clients c ON c.id = o.client_id").fetchone()
        assert o["user_id"] and o["phone"] == "+77011112233"
    html = client.get("/").get_data(as_text=True)
    assert 'value="Абай 45"' in html  # last delivery address is remembered
    html = client.get("/?repeat=1").get_data(as_text=True)
    assert "OF-0001 тапсырысы себетке салынды" in html and 'value="2" data-price="1200"' in html


def test_client_sees_only_own_orders_and_no_staff_pages(client):
    register(client)
    token = csrf(client, "/")
    client.post("/", data=order_data(token))
    client.post("/logout", data={"csrf": token})
    register(client, phone="+7 747 555 66 77", name="Дана")
    assert "OF-0001" not in client.get("/me").get_data(as_text=True)
    assert "OF-0001 тапсырысы себетке" not in client.get("/?repeat=1").get_data(as_text=True)
    for path in ("/board", "/reports", "/clients", "/deliveries", "/users", "/audit"):
        assert client.get(path).status_code == 403, path


def test_guest_order_still_works_and_me_needs_login(client):
    token = csrf(client, "/")
    assert client.post("/", data=order_data(token)).headers["Location"].startswith("/t/")
    assert "/login" in client.get("/me").headers["Location"]


def test_admin_cannot_create_client_accounts(client, as_role):
    token = as_role("admin")
    data = {"csrf": token, "username": "x", "password": "long-enough", "role": "client"}
    assert "Логин мен рөлді" in client.post("/users", data=data).get_data(as_text=True)
