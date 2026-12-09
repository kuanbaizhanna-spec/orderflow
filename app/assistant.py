"""Chat helper for customers on the shop page.

Same approach as the order parser (ADR-003): rules on our own data, nothing is sent to an outside service.
Answers questions about the menu, prices, delivery, payment, recommendations and order status,
and puts recognised items into the cart.
"""

import re
from datetime import date, timedelta

from flask import url_for

from .parser import parse_message

STATUS = {
    "new": "қабылданды, кезекте тұр",
    "cooking": "дайындалып жатыр",
    "ready": "дайын",
    "done": "берілді",
    "cancelled": "бас тартылды",
}
HELP = (
    "Мен OrderFlow көмекшісімін ☕ Мысалы, былай жазыңыз:\n"
    "• «2 латте мен круассан» — себетке саламын\n"
    "• «Латте қанша тұрады?» немесе «Мәзір»\n"
    "• «Не ұсынасыз?»\n"
    "• «Жеткізу бар ма?», «Картамен төлеуге бола ма?»\n"
    "• «OF-0012 тапсырысым қайда? +7 701 111 22 33»"
)


def money(n):
    return f"{int(n):,}".replace(",", " ") + " ₸"


def has(text, *words):
    return any(w in text for w in words)


def reply(message, products, db):
    """Returns {"text": ..., "items": [...] (to put in the cart), "link": ... (optional)}."""
    text = message.strip()
    low = text.lower()
    if not text:
        return {"text": HELP}

    # order status: needs both the order number and the phone it was placed with
    m = re.search(r"(?:of|оф)[\s-]*0*(\d{1,6})\b", low)
    if m or has(low, "тапсырысым", "статус", "заказ где", "мой заказ", "қайда"):
        if not m:
            return {"text": "Тапсырыс нөмірін (мысалы, OF-0012) және тапсырыс берген телефоныңызды жазыңыз."}
        phone = parse_message(text, products)["phone"]
        if not phone:
            return {"text": f"OF-{int(m[1]):04d} тапсырысын тексеру үшін тапсырыс берген телефоныңызды жазыңыз."}
        row = db.execute(
            "SELECT o.id, o.status, o.track, o.kind, o.courier FROM orders o JOIN clients c ON c.id = o.client_id"
            " WHERE o.id = ? AND c.phone = ?",
            (int(m[1]), phone),
        ).fetchone()
        if row is None:
            # same answer whether the number or the phone is wrong, so nobody can probe other orders
            return {"text": "Мұндай нөмір мен телефонға тапсырыс табылмады. Нөмір мен телефонды тексеріңіз."}
        state = STATUS[row["status"]]
        if row["status"] == "ready" and row["kind"] == "delivery" and row["courier"]:
            state = "курьерде, жолда 🚚"
        return {
            "text": f"OF-{row['id']:04d} тапсырысыңыз {state}.",
            "link": url_for("views.track", token=row["track"]),
        }

    draft = parse_message(text, products)
    by_id = {p["id"]: p for p in products}

    # a price question about named items: answer, do not touch the cart
    if draft["items"] and has(low, "қанша", "баға", "сколько", "цена", "стоит", "тұрады"):
        lines = [f"{by_id[i['product_id']]['name']} — {money(by_id[i['product_id']]['price'])}" for i in draft["items"]]
        return {"text": "\n".join(lines)}

    if draft["items"]:
        names = ", ".join(f"{by_id[i['product_id']]['name']} ×{i['qty']}" for i in draft["items"])
        total = sum(by_id[i["product_id"]]["price"] * i["qty"] for i in draft["items"])
        extra = " Мекенжайды да толтырдым." if draft["address"] else ""
        return {
            "text": f"Себетке салдым: {names} ({money(total)}).{extra} "
            "Атыңыз бен телефоныңызды жазып, «Тапсырыс беру» басыңыз.",
            "items": draft["items"],
            "address": draft["address"],
        }

    if has(low, "мәзір", "меню", "не бар", "бағалар", "цены", "ассортимент", "что есть"):
        return {"text": "Мәзір:\n" + "\n".join(f"• {p['name']} — {money(p['price'])}" for p in products)}

    if has(low, "ұсын", "кеңес", "посовет", "рекоменд", "не алсам", "что взять", "танымал", "популяр"):
        since = (date.today() - timedelta(days=7)).isoformat()
        top = db.execute(
            "SELECT i.product_id, i.name, SUM(i.qty) AS n FROM order_items i JOIN orders o ON o.id = i.order_id"
            " JOIN products p ON p.id = i.product_id AND p.active = 1"
            " WHERE date(o.created_at) >= ? AND o.status != 'cancelled'"
            " GROUP BY i.product_id ORDER BY n DESC LIMIT 2",
            (since,),
        ).fetchall()
        if top:
            names = " және ".join(
                f"{r['name']} ({money(by_id[r['product_id']]['price'])})" for r in top if r["product_id"] in by_id
            )
            return {
                "text": f"Осы аптада ең көп алынғаны: {names}. "
                f"Себетке салайын ба? «1 {top[0]['name'].lower()}» деп жазыңыз."
            }
        return {"text": "Мәзірден таңдаңыз — бәрі дәмді ☕ «Мәзір» деп жазсаңыз, бағаларын көрсетемін."}

    if has(low, "жеткіз", "доставк", "привез", "курьер"):
        return {
            "text": "Иә, жеткіземіз 🚚 Тапсырыс бергенде «Жеткізу» таңдап, мекенжайды жазыңыз. "
            "Тапсырыс дайын болғанда курьер алып шығады, ал бақылау бетінен «Жолда» екенін көресіз."
        }

    if has(low, "төле", "карта", "оплат", "налич", "қолма-қол", "kaspi", "каспи"):
        return {
            "text": "Екі тәсіл бар: 💳 сайтта бірден картамен немесе 💵 тапсырысты алғанда (қолма-қол не карта). "
            "Карта деректері сақталмайды, төлемнен кейін чек шығады."
        }

    if has(low, "сәлем", "салем", "привет", "здравств", "салам", "hello"):
        return {"text": "Сәлеметсіз бе! 😊 " + HELP}

    if has(low, "рахмет", "спасибо", "раxмет"):
        return {"text": "Әрқашан көмектесуге дайынмын! Ас болсын ☕"}

    return {"text": "Кешіріңіз, түсінбедім 🙏\n" + HELP}
