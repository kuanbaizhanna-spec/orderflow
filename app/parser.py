"""Order draft from a customer message (WhatsApp / Instagram).

Rule-based baseline for the AI feature (lab 12): no model, no data leaves the server.
The operator always checks and confirms the draft.
"""

import re

NUM_WORDS = {
    "бір": 1,
    "екі": 2,
    "үш": 3,
    "төрт": 4,
    "бес": 5,
    "алты": 6,
    "один": 1,
    "одна": 1,
    "одно": 1,
    "два": 2,
    "две": 2,
    "три": 3,
    "четыре": 4,
    "пять": 5,
}
STOP = {
    "сәлем",
    "салем",
    "сәлеметсіз",
    "здравствуйте",
    "привет",
    "добрый",
    "рахмет",
    "спасибо",
    "пожалуйста",
    "өтінемін",
    "иә",
    "да",
}
UPPER = "А-ЯӘІҢҒҮҰҚӨҺЁA-Z"


def _keys(product):
    return [product["name"].lower(), *product["aliases"].split()]


def parse_message(text, products):
    """products: rows/dicts with id, name, aliases. Returns name, phone, pickup, items[{product_id, qty}]."""
    tokens = [t for t in re.sub(r"[,;!?()«»\"]", " ", text.lower()).split() if t]

    def match(tok):
        return next((p for p in products if any(tok.startswith(k) for k in _keys(p))), None)

    items = {}
    for i, tok in enumerate(tokens):
        product = match(tok)
        if not product:
            continue
        qty = 1
        for prev in reversed(tokens[max(0, i - 2) : i]):
            if re.fullmatch(r"\d{1,2}", prev):
                qty = int(prev)
                break
            if prev in NUM_WORDS:
                qty = NUM_WORDS[prev]
                break
            if match(prev):
                break
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if re.fullmatch(r"[xх×]\d{1,2}", nxt):
            qty = int(nxt[1:])
        items[product["id"]] = items.get(product["id"], 0) + qty

    pickup = ""
    m = re.search(r"(?<!\d)(\d{1,2})[:.](\d{2})(?!\d)", text)
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        pickup = f"{int(m[1]):02d}:{m[2]}"

    phone = ""
    m = re.search(r"(?:\+7|8)[\s-]?\(?\d{3}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}", text)
    if m:
        phone = "+7" + re.sub(r"\D", "", m[0])[1:]

    name = ""
    m = re.search(rf"(?:атым|есімім|меня зовут|это)\s+([{UPPER}]\w+)", text)
    if m:
        name = m[1]
    else:
        for word in reversed(re.split(r"[\s,.!?;:()]+", text)):
            if re.fullmatch(rf"[{UPPER}][^\W\d_]+", word) and word.lower() not in STOP and not match(word.lower()):
                name = word
                break

    return {
        "name": name,
        "phone": phone,
        "pickup": pickup,
        "items": [{"product_id": pid, "qty": min(qty, 99)} for pid, qty in items.items()],
    }
