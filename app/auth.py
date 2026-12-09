import functools
import hmac
import re
import secrets
from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import audit, get_db, now

bp = Blueprint("auth", __name__)

ROLES = {"client": -1, "courier": 0, "operator": 1, "manager": 2, "admin": 3}
ROLE_NAMES = {"client": "Клиент", "courier": "Курьер", "operator": "Оператор", "manager": "Менеджер", "admin": "Әкімші"}
MAX_FAILS = 5
LOCK_MINUTES = 15


@bp.before_app_request
def load_user_and_check_csrf():
    uid = session.get("uid")
    g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone() if uid else None
    if g.user and g.user["role"] == "client":
        row = get_db().execute("SELECT name FROM clients WHERE id = ?", (g.user["client_id"],)).fetchone()
        g.display_name = row["name"] if row else g.user["username"]
    if request.method == "POST":
        token = session.get("csrf", "")
        if not token or not hmac.compare_digest(token, request.form.get("csrf", "")):
            abort(400, "CSRF токені жарамсыз. Бетті жаңартып, қайталаңыз.")


@bp.app_context_processor
def inject():
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    return {
        "csrf_token": csrf_token,
        "ROLE_NAMES": ROLE_NAMES,
        "can": lambda role: g.user is not None and ROLES[g.user["role"]] >= ROLES[role],
    }


def role_required(role):
    def decorator(view):
        @functools.wraps(view)
        def wrapped(**kwargs):
            if g.user is None:
                return redirect(url_for("auth.login", next=request.path))
            if ROLES[g.user["role"]] < ROLES[role]:
                abort(403)
            return view(**kwargs)

        return wrapped

    return decorator


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        db = get_db()
        username = request.form.get("username", "").strip()
        # clients log in with their phone, in any spelling: 8 701 ..., +7 (701) ...
        digits = re.sub(r"\D", "", username)
        if len(digits) == 11 and digits[0] in "78" and not re.search(r"[A-Za-z]", username):
            username = "+7" + digits[1:]
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        stamp = datetime.now().isoformat(timespec="seconds")
        if user and user["locked_until"] and user["locked_until"] > stamp:
            flash(f"Аккаунт уақытша бұғатталған. {LOCK_MINUTES} минуттан кейін қайталаңыз.")
            audit("login_locked", username)
        elif user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            db.execute("UPDATE users SET failed = 0, locked_until = NULL WHERE id = ?", (user["id"],))
            session.clear()
            session["uid"] = user["id"]
            g.user = user
            audit("login")
            db.commit()
            nxt = request.args.get("next", "")
            # only local paths, so the login form cannot redirect to another site
            home = url_for({"client": "views.shop", "courier": "views.deliveries"}.get(user["role"], "views.board"))
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else home)
        else:
            if user:
                fails = user["failed"] + 1
                lock = None
                if fails >= MAX_FAILS:
                    lock = (datetime.now() + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds")
                    fails = 0
                db.execute("UPDATE users SET failed = ?, locked_until = ? WHERE id = ?", (fails, lock, user["id"]))
            audit("login_failed", username)
            flash("Логин немесе құпиясөз қате.")
        db.commit()
    return render_template("login.html")


@bp.route("/register", methods=("GET", "POST"))
def register():
    """Customer account: the phone is the login. Staff accounts are made only by the admin."""
    if g.user:
        return redirect(url_for("views.shop"))
    form = {"name": "", "phone": ""}
    if request.method == "POST":
        db = get_db()
        form = {"name": request.form.get("name", "").strip()[:80], "phone": request.form.get("phone", "").strip()}
        password = request.form.get("password", "")
        digits = re.sub(r"\D", "", form["phone"])
        phone = "+7" + digits[1:]
        if not form["name"]:
            flash("Атыңызды жазыңыз.")
        elif len(digits) != 11 or digits[0] not in "78":
            flash("Телефон форматы: +7 7xx xxx xx xx.")
        elif len(password) < 8:
            flash("Құпиясөз кемінде 8 таңба болуы керек.")
        elif password != request.form.get("password2", ""):
            flash("Құпиясөздер сәйкес келмейді.")
        elif db.execute("SELECT 1 FROM users WHERE username = ?", (phone,)).fetchone():
            flash("Бұл телефонмен аккаунт бар. Кіріңіз.")
        else:
            client = db.execute("SELECT id FROM clients WHERE phone = ?", (phone,)).fetchone()
            client_id = (
                client["id"]
                if client
                else db.execute(
                    "INSERT INTO clients (name, phone, created_at) VALUES (?, ?, ?)", (form["name"], phone, now())
                ).lastrowid
            )
            uid = db.execute(
                "INSERT INTO users (username, password_hash, role, client_id) VALUES (?, ?, 'client', ?)",
                (phone, generate_password_hash(password), client_id),
            ).lastrowid
            session.clear()
            session["uid"] = uid
            g.user = db.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            audit("register", phone)
            db.commit()
            flash(f"Қош келдіңіз, {form['name']}! Енді тапсырыстарыңыз «Менің тапсырыстарым» бетінде сақталады.")
            return redirect(url_for("views.shop"))
    return render_template("register.html", form=form)


@bp.route("/logout", methods=("POST",))
def logout():
    if g.user:
        audit("logout")
        get_db().commit()
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/users", methods=("GET", "POST"))
@role_required("admin")
def users():
    db = get_db()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "")
        if not username or role not in ROLES or role == "client":
            flash("Логин мен рөлді толтырыңыз.")
        elif len(password) < 8:
            flash("Құпиясөз кемінде 8 таңба болуы керек.")
        elif db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            flash("Мұндай логин бар.")
        else:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, generate_password_hash(password), role),
            )
            audit("user_create", f"{username} ({role})")
            db.commit()
            flash(f"{username} қосылды.")
            return redirect(url_for("auth.users"))
    rows = db.execute("SELECT id, username, role, locked_until FROM users ORDER BY id").fetchall()
    return render_template("users.html", users=rows)
