import csv
import io
import re
import secrets
import time
from datetime import date, datetime

from flask import Blueprint, Response, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .assistant import reply
from .auth import role_required
from .db import audit, get_db, now
from .parser import parse_message

bp = Blueprint("views", __name__)

STATUSES = [("new", "Жаңа"), ("cooking", "Дайындалуда"), ("ready", "Дайын"), ("done", "Берілді")]
STATUS_NAMES = dict(STATUSES) | {"cancelled": "Бас тартылды"}
FLOW = [s for s, _ in STATUSES]
KINDS = {"hall": "Залда", "pickup": "Алып кету", "delivery": "Жеткізу"}
PAY_METHODS = {"cash": "Қолма-қол", "card": "Карта"}


@bp.app_template_filter("money")
def money(value):
    return f"{int(value):,}".replace(",", " ") + " ₸"


@bp.app_template_filter("oid")
def oid(value):
    return f"OF-{int(value):04d}"


def orders_with_items(where, args=()):
    db = get_db()
    rows = db.execute(
        f"SELECT o.*, c.name AS client, c.phone FROM orders o JOIN clients c ON c.id = o.client_id "
        f"WHERE {where} ORDER BY o.created_at",
        args,
    ).fetchall()
    items = {}
    if rows:
        marks = ",".join("?" * len(rows))
        for it in db.execute(f"SELECT * FROM order_items WHERE order_id IN ({marks})", [r["id"] for r in rows]):
            items.setdefault(it["order_id"], []).append(dict(it))
    return [dict(r, items=items.get(r["id"], [])) for r in rows]


def is_late(o, today, hhmm):
    # a pickup earlier than the order time means tomorrow, so it is not late
    return (
        o["status"] not in ("done", "cancelled")
        and bool(o["pickup"])
        and o["created_at"][:10] == today
        and o["pickup"] >= o["created_at"][11:16]
        and o["pickup"] < hhmm
    )


@bp.route("/health")
def health():
    get_db().execute("SELECT 1")
    return {"status": "ok"}


@bp.route("/board")
@role_required("operator")
def board():
    today, hhmm = date.today().isoformat(), datetime.now().strftime("%H:%M")
    q = request.args.get("q", "").strip().lower()
    pay = request.args.get("pay", "all")
    orders = orders_with_items("o.status != 'cancelled' AND (o.status != 'done' OR date(o.created_at) = ?)", (today,))
    if q:
        orders = [
            o
            for o in orders
            if q in " ".join([oid(o["id"]), o["client"], o["phone"] or "", *(i["name"] for i in o["items"])]).lower()
        ]
    if pay in ("paid", "unpaid"):
        orders = [o for o in orders if bool(o["paid"]) == (pay == "paid")]
    for o in orders:
        o["late"] = is_late(o, today, hhmm)
    columns = [
        (s, name, sorted((o for o in orders if o["status"] == s), key=lambda o: o["pickup"] or "99"))
        for s, name in STATUSES
    ]
    return render_template(
        "board.html",
        columns=columns,
        q=q,
        pay=pay,
        active=sum(o["status"] != "done" for o in orders),
        kinds=KINDS,
        pay_methods=PAY_METHODS,
        late=sum(o["late"] for o in orders),
        flow=FLOW,
    )


def empty_form():
    return {
        "name": "",
        "phone": "",
        "pickup": "",
        "kind": "pickup",
        "address": "",
        "pay_method": "",
        "note": "",
        "message": "",
        "items": [],
    }


@bp.route("/", methods=("GET", "POST"))
def shop():
    """Public menu and checkout: customers order only through the site."""
    db = get_db()
    products = db.execute("SELECT * FROM products WHERE active = 1 ORDER BY id").fetchall()
    form = empty_form()
    ai = None
    me = client_account()
    if me:
        form.update(name=me["name"], phone=me["phone"])
        last = db.execute(
            "SELECT address FROM orders WHERE user_id = ? AND kind = 'delivery' ORDER BY id DESC LIMIT 1",
            (g.user["id"],),
        ).fetchone()
        if last:
            form["address"] = last["address"]
        repeat = request.args.get("repeat", type=int)
        if request.method == "GET" and repeat:
            old = orders_with_items("o.id = ? AND o.user_id = ?", (repeat, g.user["id"]))
            if old:
                form.update(kind=old[0]["kind"], address=old[0]["address"] or form["address"])
                form["items"] = [{"product_id": i["product_id"], "qty": i["qty"]} for i in old[0]["items"]]
                flash(f"{oid(repeat)} тапсырысы себетке салынды. Тексеріп, «Тапсырыс беру» басыңыз.")
    if request.method == "POST":
        f = request.form
        form.update(
            name=f.get("name", "").strip()[:80],
            phone=f.get("phone", "").strip(),
            pickup=f.get("pickup", "").strip(),
            kind=f.get("kind", ""),
            address=f.get("address", "").strip()[:200],
            pay_method=f.get("pay_method", ""),
            note=f.get("note", "").strip()[:500],
            message=f.get("message", "")[:1000],
            items=[
                {"product_id": p, "qty": q}
                for p, q in zip(f.getlist("product_id"), f.getlist("qty"), strict=False)
                if p and q.strip() not in ("", "0")
            ],
        )
        if me:
            form["phone"] = me["phone"]  # the account's orders always go to the account's phone
        if f.get("action") == "parse":
            draft = parse_message(form["message"], products)
            form.update({k: v for k, v in draft.items() if v})
            by_id = {p["id"]: p for p in products}
            ai = dict(draft, items=[(by_id[i["product_id"]]["name"], i["qty"]) for i in draft["items"]])
            audit("ai_parse", f"items={len(draft['items'])}")
            db.commit()
        elif not form["phone"]:
            flash("Телефон нөміріңізді жазыңыз — тапсырыс бойынша хабарласу үшін.")
        elif form["pay_method"] == "cash":
            # online the customer either pays by card now or pays on receipt
            flash("Сайтта қолма-қол төлем жоқ: картамен қазір немесе алғанда төлеңіз.")
        else:
            errors, order_id = save_order(form, {p["id"]: p for p in products})
            if not errors:
                track = db.execute("SELECT track FROM orders WHERE id = ?", (order_id,)).fetchone()[0]
                return redirect(url_for("views.track", token=track))
            for e in errors:
                flash(e)
    qty = {int(i["product_id"]): int(i["qty"]) for i in form["items"] if str(i["product_id"]).isdigit()}
    return render_template("shop.html", form=form, products=products, qty=qty, kinds=KINDS, ai=ai, me=me)


def client_account():
    """The logged-in customer's client row, or None for guests and staff."""
    if not g.user or g.user["role"] != "client":
        return None
    return get_db().execute("SELECT * FROM clients WHERE id = ?", (g.user["client_id"],)).fetchone()


@bp.route("/me")
def my_orders():
    if not client_account():
        return redirect(url_for("auth.login", next=request.path))
    orders = orders_with_items("o.user_id = ?", (g.user["id"],))[::-1]
    return render_template("me.html", orders=orders, steps=dict(CUSTOMER_STATUS), methods=PAY_METHODS)


CUSTOMER_STATUS = [("new", "Қабылданды"), ("cooking", "Дайындалуда"), ("ready", "Дайын"), ("done", "Берілді")]


def order_by_token(token):
    row = get_db().execute("SELECT id FROM orders WHERE track = ?", (token,)).fetchone()
    if row is None:
        abort(404)
    return orders_with_items("o.id = ?", (row["id"],))[0]


@bp.route("/assistant", methods=("POST",))
def assistant():
    """Chat helper on the shop page (no login, CSRF-protected like every form)."""
    db = get_db()
    products = db.execute("SELECT * FROM products WHERE active = 1 ORDER BY id").fetchall()
    answer = reply(request.form.get("message", "")[:500], products, db)
    audit("assistant", request.form.get("message", "")[:80])
    db.commit()
    return jsonify(answer)


@bp.route("/t/<token>")
def track(token):
    """Customer's order page; the unguessable token is the only key, no login."""
    o = order_by_token(token)
    return render_template("track.html", o=o, steps=CUSTOMER_STATUS, flow=FLOW, methods=PAY_METHODS)


@bp.route("/t/<token>/receipt")
def track_receipt(token):
    o = order_by_token(token)
    if not o["paid"]:
        abort(404)
    return render_template("receipt.html", o=o, methods=PAY_METHODS, nxt=url_for("views.track", token=token))


def save_order(form, products):
    errors, items = [], []
    for it in form["items"]:
        try:
            p, qty = products[int(it["product_id"])], int(it["qty"])
        except (KeyError, ValueError, TypeError):
            errors.append("Тауар табылмады немесе саны қате.")
            continue
        if not 1 <= qty <= 99:
            errors.append(f"{p['name']}: саны 1–99 аралығында болуы керек.")
            continue
        items.append((p, qty))
    if not items:
        errors.append("Кемінде бір тауар қосыңыз.")
    phone = ""
    if form["phone"]:
        digits = re.sub(r"\D", "", form["phone"])
        if len(digits) != 11 or digits[0] not in "78":
            errors.append("Телефон форматы: +7 7xx xxx xx xx.")
        phone = "+7" + digits[1:]
    if not form["name"] and not phone:
        errors.append("Клиенттің аты немесе телефоны керек.")
    if form["pickup"] and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", form["pickup"]):
        errors.append("Алу уақыты СС:ММ форматында болуы керек.")
    if form["pay_method"] not in ("", *PAY_METHODS):
        errors.append("Төлем тәсілі қате.")
    if form["kind"] not in KINDS:
        errors.append("Тапсырыс түрін таңдаңыз.")
    elif form["kind"] == "delivery" and not form["address"]:
        errors.append("Жеткізу үшін мекенжай керек.")
    if errors:
        return errors, None
    # total is computed from catalog prices on the server, never taken from the form
    total = sum(p["price"] * q for p, q in items)
    payment = None
    if form["pay_method"]:
        try:
            payment = take_payment(form["pay_method"], request.form, total)
        except ValueError as exc:
            audit("payment_declined", f"жаңа тапсырыс: {exc}")
            get_db().commit()
            return [str(exc)], None

    db = get_db()
    client = (
        db.execute("SELECT * FROM clients WHERE phone = ?", (phone,)).fetchone()
        if phone
        else db.execute("SELECT * FROM clients WHERE phone IS NULL AND name = ?", (form["name"],)).fetchone()
    )
    if client:
        client_id = client["id"]
        if form["name"] and form["name"] != client["name"]:
            db.execute("UPDATE clients SET name = ? WHERE id = ?", (form["name"], client_id))
    else:
        client_id = db.execute(
            "INSERT INTO clients (name, phone, created_at) VALUES (?, ?, ?)",
            (form["name"] or phone, phone or None, now()),
        ).lastrowid
    order_id = db.execute(
        "INSERT INTO orders (client_id, channel, pickup, paid, total, note, created_at, created_by, kind, address,"
        " track, user_id) VALUES (?, 'Сайт', ?, 0, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            client_id,
            form["pickup"] or None,
            total,
            form["note"],
            now(),
            g.user["username"] if g.user and g.user["role"] != "client" else "сайт",
            form["kind"],
            form["address"] if form["kind"] == "delivery" else "",
            secrets.token_urlsafe(12),
            g.user["id"] if g.user and g.user["role"] == "client" else None,
        ),
    ).lastrowid
    db.executemany(
        "INSERT INTO order_items (order_id, product_id, name, price, qty) VALUES (?, ?, ?, ?, ?)",
        [(order_id, p["id"], p["name"], p["price"], q) for p, q in items],
    )
    audit("order_create", f"{oid(order_id)} total={total}")
    if payment:
        save_payment(order_id, form["pay_method"], total, *payment)
    db.commit()
    return [], order_id


def get_order(order_id):
    o = get_db().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if o is None:
        abort(404)
    return o


@bp.route("/orders/<int:order_id>/move", methods=("POST",))
@role_required("operator")
def move(order_id):
    o = get_order(order_id)
    target = request.form.get("status")  # set by drag & drop; buttons send dir
    step = 1 if request.form.get("dir") == "next" else -1
    if o["status"] not in FLOW or (target and target not in FLOW):
        abort(400)
    new = target or FLOW[min(max(FLOW.index(o["status"]) + step, 0), len(FLOW) - 1)]
    if new != o["status"]:
        # done_at drives the daily report: set when handed over, cleared if moved back
        get_db().execute(
            "UPDATE orders SET status = ?, done_at = ? WHERE id = ?",
            (new, now() if new == "done" else None, order_id),
        )
        audit("order_status", f"{oid(order_id)} {o['status']}→{new}")
        get_db().commit()
    return redirect(url_for("views.board", q=request.form.get("q") or None))


def back_to(default):
    nxt = request.values.get("next", "")
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for(default)


# Demo terminal: these test cards are refused, like a real bank would (see README)
DECLINED_CARDS = {"4000000000000002": "Банк төлемді қабылдамады: картада қаражат жеткіліксіз."}


def charge_card(number, expiry, cvv, amount):
    """Checks the card like a terminal does and returns (last4, auth_code) or raises ValueError.

    shortcut: no real bank is called and no money moves; replace with the acquirer API (Halyk/Kaspi Pay)
    when the cafe signs an acquiring contract. The full number and CVV are never stored or logged.
    """
    digits = re.sub(r"[\s-]", "", number)
    if not re.fullmatch(r"\d{16}", digits):
        raise ValueError("Карта нөмірі 16 цифрдан тұруы керек.")
    total = sum(int(d) if i % 2 == 0 else sum(divmod(int(d) * 2, 10)) for i, d in enumerate(reversed(digits)))
    if total % 10:
        raise ValueError("Карта нөмірі қате (бақылау цифры сәйкес емес).")
    m = re.fullmatch(r"(\d{2})\s*/\s*(\d{2})", expiry.strip())
    if not m or not 1 <= int(m[1]) <= 12:
        raise ValueError("Мерзімі АА/ЖЖ форматында болуы керек, мысалы 08/28.")
    if (2000 + int(m[2]), int(m[1])) < (date.today().year, date.today().month):
        raise ValueError("Картаның мерзімі өтіп кеткен.")
    if not re.fullmatch(r"\d{3}", cvv.strip()):
        raise ValueError("CVV — карта артындағы 3 цифр.")
    if digits in DECLINED_CARDS:
        raise ValueError(DECLINED_CARDS[digits])
    return digits[-4:], f"{secrets.randbelow(10**6):06d}"


def take_payment(method, values, total):
    """Cash: checks the amount given; card: charges it. Returns (received, last4, auth) or raises ValueError."""
    if method not in PAY_METHODS:
        raise ValueError("Төлем тәсілін таңдаңыз.")
    if method == "card":
        return None, *charge_card(
            values.get("card_number", ""), values.get("card_expiry", ""), values.get("card_cvv", ""), total
        )
    try:
        received = int(values.get("received", ""))
    except ValueError:
        received = -1
    if received < total:
        raise ValueError(f"Клиенттен кемінде {money(total)} алу керек.")
    return received, None, None


def save_payment(order_id, method, total, received, last4, auth):
    get_db().execute(
        "UPDATE orders SET paid = 1, pay_method = ?, paid_at = ?, paid_by = ?, cash_received = ?,"
        " card_last4 = ?, auth_code = ? WHERE id = ?",
        (
            method,
            now(),
            g.user["username"] if g.user and g.user["role"] != "client" else "сайт (онлайн)",
            received,
            last4,
            auth,
            order_id,
        ),
    )
    card = f" ****{last4}, код {auth}" if last4 else ""
    audit("payment", f"{oid(order_id)} {money(total)} {PAY_METHODS[method]}{card}")


@bp.route("/orders/<int:order_id>/pay", methods=("GET", "POST"))
@role_required("courier")
def pay(order_id):
    o = get_order(order_id)
    home = "views.deliveries" if g.user["role"] == "courier" else "views.board"
    # a courier takes money only for the delivery they carry
    if g.user["role"] == "courier" and o["courier"] != g.user["username"]:
        abort(403)
    if o["paid"]:
        flash(f"{oid(order_id)} бұрын төленген.")
        return redirect(back_to(home))
    if o["status"] == "cancelled":
        abort(400)
    error = None
    if request.method == "POST":
        method = request.form.get("method", "")
        try:
            payment = take_payment(method, request.form, o["total"])
        except ValueError as exc:
            error = str(exc)
            audit("payment_declined", f"{oid(order_id)} {error}")
            get_db().commit()
        if not error:
            save_payment(order_id, method, o["total"], *payment)
            get_db().commit()
            return redirect(url_for("views.receipt", order_id=order_id, next=back_to(home)))
    order = orders_with_items("o.id = ?", (order_id,))[0]
    return render_template("pay.html", o=order, methods=PAY_METHODS, error=error, nxt=back_to(home))


@bp.route("/orders/<int:order_id>/receipt")
@role_required("courier")
def receipt(order_id):
    o = get_order(order_id)
    if g.user["role"] == "courier" and o["courier"] != g.user["username"]:
        abort(403)
    if not o["paid"]:
        abort(404)
    order = orders_with_items("o.id = ?", (order_id,))[0]
    home = "views.deliveries" if g.user["role"] == "courier" else "views.board"
    return render_template("receipt.html", o=order, methods=PAY_METHODS, nxt=back_to(home))


@bp.route("/orders/<int:order_id>/unpay", methods=("POST",))
@role_required("manager")
def unpay(order_id):
    o = get_order(order_id)
    if o["paid"]:
        get_db().execute(
            "UPDATE orders SET paid = 0, pay_method = NULL, paid_at = NULL, paid_by = NULL, cash_received = NULL"
            " WHERE id = ?",
            (order_id,),
        )
        audit("payment_cancel", f"{oid(order_id)} {money(o['total'])} {PAY_METHODS.get(o['pay_method'], '?')}")
        get_db().commit()
        flash(f"{oid(order_id)} төлемі жойылды.")
    return redirect(back_to("views.board"))


@bp.route("/orders/<int:order_id>/cancel", methods=("POST",))
@role_required("manager")
def cancel(order_id):
    get_order(order_id)
    get_db().execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order_id,))
    audit("order_cancel", oid(order_id))
    get_db().commit()
    flash(f"{oid(order_id)} тапсырысынан бас тартылды.")
    return redirect(url_for("views.board"))


@bp.route("/deliveries")
@role_required("courier")
def deliveries():
    """Courier view: today's delivery orders that are not handed over yet."""
    orders = orders_with_items(
        "o.kind = 'delivery' AND o.status IN ('new', 'cooking', 'ready') AND date(o.created_at) = ?",
        (date.today().isoformat(),),
    )
    me = g.user["username"]
    groups = [
        ("Менде — жолда", [o for o in orders if o["courier"] == me]),
        ("Дайын — алып кетуге болады", [o for o in orders if o["status"] == "ready" and not o["courier"]]),
        ("Дайындалып жатыр", [o for o in orders if o["status"] in ("new", "cooking") and not o["courier"]]),
        ("Басқа курьерде", [o for o in orders if o["courier"] and o["courier"] != me]),
    ]
    delivered = (
        get_db()
        .execute(
            "SELECT COUNT(*) FROM orders WHERE kind = 'delivery' AND status = 'done'"
            " AND courier = ? AND date(done_at) = ?",
            (me, date.today().isoformat()),
        )
        .fetchone()[0]
    )
    return render_template("deliveries.html", groups=groups, delivered=delivered)


@bp.route("/orders/<int:order_id>/take", methods=("POST",))
@role_required("courier")
def take(order_id):
    o = get_order(order_id)
    if o["kind"] != "delivery" or o["status"] != "ready" or o["courier"]:
        flash(f"{oid(order_id)} тапсырысын алуға болмайды: ол дайын емес немесе басқа курьерде.")
    else:
        get_db().execute("UPDATE orders SET courier = ? WHERE id = ?", (g.user["username"], order_id))
        audit("delivery_take", oid(order_id))
        get_db().commit()
    return redirect(url_for("views.deliveries"))


@bp.route("/orders/<int:order_id>/delivered", methods=("POST",))
@role_required("courier")
def delivered(order_id):
    o = get_order(order_id)
    if o["courier"] != g.user["username"] or o["status"] == "done":
        abort(403)
    if not o["paid"]:
        flash(f"{oid(order_id)}: алдымен төлемді қабылдаңыз.")
        return redirect(url_for("views.deliveries"))
    get_db().execute("UPDATE orders SET status = 'done', done_at = ? WHERE id = ?", (now(), order_id))
    audit("delivery_done", oid(order_id))
    get_db().commit()
    flash(f"{oid(order_id)} жеткізілді ✓")
    return redirect(url_for("views.deliveries"))


@bp.route("/clients")
@role_required("manager")
def clients():
    rows = (
        get_db()
        .execute(
            "SELECT c.*, COUNT(o.id) AS n, COALESCE(SUM(o.total), 0) AS total, MAX(o.created_at) AS last"
            " FROM clients c LEFT JOIN orders o ON o.client_id = c.id AND o.status != 'cancelled'"
            " GROUP BY c.id ORDER BY total DESC"
        )
        .fetchall()
    )
    return render_template("clients.html", clients=rows)


@bp.route("/clients/<int:client_id>")
@role_required("manager")
def client(client_id):
    c = get_db().execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
    if c is None:
        abort(404)
    orders = orders_with_items("o.client_id = ?", (client_id,))[::-1]
    return render_template("client.html", client=c, orders=orders, names=STATUS_NAMES)


@bp.route("/catalog", methods=("GET", "POST"))
@role_required("manager")
def catalog():
    db = get_db()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        aliases = request.form.get("aliases", "").strip().lower()
        try:
            price = int(request.form.get("price", ""))
        except ValueError:
            price = -1
        pid = request.form.get("id")
        if not name or price < 0:
            flash("Атауы мен бағасын дұрыс толтырыңыз.")
        elif pid:
            db.execute(
                "UPDATE products SET name = ?, price = ?, aliases = ?, active = ? WHERE id = ?",
                (name, price, aliases, int(bool(request.form.get("active"))), pid),
            )
            audit("product_update", f"{pid} {name} {price}")
        else:
            db.execute("INSERT INTO products (name, price, aliases) VALUES (?, ?, ?)", (name, price, aliases))
            audit("product_create", f"{name} {price}")
        db.commit()
        return redirect(url_for("views.catalog"))
    return render_template("catalog.html", products=db.execute("SELECT * FROM products ORDER BY id").fetchall())


def build_report(day):
    """Revenue counts only orders handed over (status done) on that day."""
    t0 = time.perf_counter()
    orders = orders_with_items("o.status = 'done' AND date(o.done_at) = ?", (day,))
    active = orders_with_items("o.status IN ('new', 'cooking', 'ready') AND date(o.created_at) = ?", (day,))
    products = {}
    for o in orders:
        for i in o["items"]:
            p = products.setdefault(i["name"], {"qty": 0, "sum": 0})
            p["qty"] += i["qty"]
            p["sum"] += i["qty"] * i["price"]
    revenue = sum(o["total"] for o in orders)
    paid = sum(o["total"] for o in orders if o["paid"])
    return {
        "orders": orders,
        "count": len(orders),
        "revenue": revenue,
        "paid": paid,
        "debt": revenue - paid,
        "avg": revenue // len(orders) if orders else 0,
        "active": len(active),
        "active_sum": sum(o["total"] for o in active),
        "products": sorted(products.items(), key=lambda kv: -kv[1]["sum"]),
        "kinds": {name: sum(o["kind"] == k for o in orders) for k, name in KINDS.items()},
        "methods": {
            name: sum(o["total"] for o in orders if o["paid"] and o["pay_method"] == k)
            for k, name in [*PAY_METHODS.items(), (None, "Тәсілі белгісіз")]
        },
        "ms": (time.perf_counter() - t0) * 1000,
    }


def report_day():
    day = request.args.get("date", date.today().isoformat())
    try:
        date.fromisoformat(day)
    except ValueError:
        abort(400)
    return day


@bp.route("/reports")
@role_required("manager")
def report():
    day = report_day()
    return render_template("report.html", r=build_report(day), day=day, today=date.today().isoformat())


@bp.route("/reports.csv")
@role_required("manager")
def report_csv():
    day = report_day()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["ID", "Берілді", "Клиент", "Телефон", "Тауарлар", "Сома", "Төлем", "Мәртебе"])
    for o in build_report(day)["orders"]:
        w.writerow(
            [
                oid(o["id"]),
                o["done_at"][11:16],
                o["client"],
                o["phone"] or "",
                ", ".join(f"{i['name']} x{i['qty']}" for i in o["items"]),
                o["total"],
                PAY_METHODS.get(o["pay_method"], "Төленді") if o["paid"] else "Жоқ",
                STATUS_NAMES[o["status"]],
            ]
        )
    audit("report_export", day)
    get_db().commit()
    return Response(
        "﻿" + buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=orderflow-{day}.csv"},
    )


@bp.route("/api/orders")
@role_required("operator")
def api_orders():
    """JSON for scripts (e.g. the lab 13 daily summary)."""
    day = report_day()
    return jsonify(
        [
            {
                k: o[k]
                for k in (
                    "id",
                    "created_at",
                    "client",
                    "kind",
                    "address",
                    "status",
                    "paid",
                    "pay_method",
                    "total",
                    "items",
                )
            }
            for o in orders_with_items("date(o.created_at) = ?", (day,))
        ]
    )


@bp.route("/audit")
@role_required("admin")
def audit_log():
    rows = get_db().execute("SELECT * FROM audit ORDER BY id DESC LIMIT 300").fetchall()
    return render_template("audit.html", rows=rows)
