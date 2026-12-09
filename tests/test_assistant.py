from conftest import csrf
from test_orders import order_data


def ask(client, token, text):
    r = client.post("/assistant", data={"csrf": token, "message": text})
    assert r.status_code == 200
    return r.get_json()


def test_assistant_puts_items_in_cart_and_answers_questions(client):
    token = csrf(client, "/")
    a = ask(client, token, "2 латте мен круассан, Абай даңғылы 45-ке жеткізіңіз")
    assert a["items"] == [{"product_id": 1, "qty": 2}, {"product_id": 5, "qty": 1}]
    assert "Себетке салдым: Латте ×2, Круассан ×1 (3 200 ₸)" in a["text"] and a["address"] == "Абай даңғылы 45"
    a = ask(client, token, "Латте қанша тұрады?")
    assert a["text"] == "Латте — 1 200 ₸" and "items" not in a
    assert "Шай — 600 ₸" in ask(client, token, "Мәзір")["text"]
    assert "жеткіземіз" in ask(client, token, "Жеткізу бар ма?")["text"]
    assert "картамен" in ask(client, token, "Картамен төлеуге бола ма?")["text"]
    assert "түсінбедім" in ask(client, token, "ауа райы қандай")["text"]
    assert "Мысалы" in ask(client, token, "")["text"]


def test_assistant_recommends_last_week_best_seller(client):
    token = csrf(client, "/")
    client.post("/", data=order_data(token, product_id=["8"], qty=["5"]))
    assert "Шай" in ask(client, token, "Не ұсынасыз?")["text"]


def test_order_status_needs_matching_phone(client, app):
    token = csrf(client, "/")
    client.post("/", data=order_data(token))  # OF-0001, phone +77011112233
    assert "телефоныңызды" in ask(client, token, "OF-0001 тапсырысым қайда?")["text"]
    wrong = ask(client, token, "OF-0001 қайда? +7 700 000 00 00")
    missing = ask(client, token, "OF-0099 қайда? +7 701 111 22 33")
    assert wrong["text"] == missing["text"] and "link" not in wrong  # no hint which part was wrong
    a = ask(client, token, "OF-0001 қайда? +7 701 111 22 33")
    assert a["text"] == "OF-0001 тапсырысыңыз қабылданды, кезекте тұр." and a["link"].startswith("/t/")


def test_assistant_requires_csrf(client):
    assert client.post("/assistant", data={"message": "мәзір"}).status_code == 400
