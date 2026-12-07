from app.db import PRODUCTS
from app.parser import parse_message

CATALOG = [{"id": i, "name": n, "aliases": a} for i, (n, _, a) in enumerate(PRODUCTS, 1)]
LATTE, CAPPUCCINO, AMERICANO, CROISSANT, CHEESECAKE, SANDWICH, TEA = 1, 2, 3, 5, 6, 7, 8


def items(result):
    return {i["product_id"]: i["qty"] for i in result["items"]}


def test_kazakh_message():
    r = parse_message("Сәлем, 2 латте мен круассан, 15:00-де аламын, Айгерім", CATALOG)
    assert items(r) == {LATTE: 2, CROISSANT: 1}
    assert r["pickup"] == "15:00"
    assert r["name"] == "Айгерім"


def test_russian_message_with_phone():
    r = parse_message("Здравствуйте! Два капучино и чизкейк на 9.30, Марат +7 701 123 45 67", CATALOG)
    assert items(r) == {CAPPUCCINO: 2, CHEESECAKE: 1}
    assert r["pickup"] == "09:30"
    assert r["phone"] == "+77011234567"
    assert r["name"] == "Марат"


def test_number_words_and_x_suffix():
    r = parse_message("салем, үш американо, сэндвич х2, атым Ерлан 87075554433", CATALOG)
    assert items(r) == {AMERICANO: 3, SANDWICH: 2}
    assert r["name"] == "Ерлан"
    assert r["phone"] == "+77075554433"


def test_repeated_product_is_summed():
    assert items(parse_message("латте, шай, тағы 2 латте", CATALOG)) == {LATTE: 3, TEA: 1}


def test_nothing_found():
    r = parse_message("сәлем, бүгін ашықсыздар ма?", CATALOG)
    assert r["items"] == [] and r["pickup"] == "" and r["phone"] == ""


def test_invalid_time_ignored():
    assert parse_message("латте 25:99", CATALOG)["pickup"] == ""


def test_delivery_with_address_keyword():
    r = parse_message(
        "Сәлем, 2 латте мен круассан жеткізіп беріңіз, мекенжай: Абай даңғылы 45, 12 пәтер, Айгерім +7 701 111 22 33",
        CATALOG,
    )
    assert r["kind"] == "delivery" and r["address"] == "Абай даңғылы 45, 12 пәтер"
    assert r["name"] == "Айгерім" and items(r) == {LATTE: 2, CROISSANT: 1}


def test_delivery_russian_and_street_word():
    r = parse_message("Здравствуйте, доставка: два капучино, адрес Толе би 120, кв 5, Марат 87011234567", CATALOG)
    assert (r["kind"], r["address"], r["name"]) == ("delivery", "Толе би 120, кв 5", "Марат")
    r = parse_message("латте, Жібек жолы көшесі 33, 2 подъезд, Дана", CATALOG)
    assert (r["kind"], r["address"], r["name"]) == ("delivery", "Жібек жолы көшесі 33, 2 подъезд", "Дана")


def test_no_delivery_without_hints():
    r = parse_message("Здравствуйте! Два капучино и чизкейк на 9.30, Марат", CATALOG)
    assert r["kind"] == "" and r["address"] == ""


def test_address_case_ending_is_dropped():
    r = parse_message("2 латте, Абай даңғылы 45-ке жеткізіңіз, Дана", CATALOG)
    assert r["address"] == "Абай даңғылы 45" and r["name"] == "Дана"
    assert parse_message("мекенжай: Жібек жолы 33-ке", CATALOG)["address"] == "Жібек жолы 33"
