import re

import pytest

from app import create_app
from app.db import init_db, seed_base

PASSWORD = "test-pass-123"  # noqa: S105 (test-only)


@pytest.fixture
def app(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.sqlite"), "SECRET_KEY": "test"})
    with app.app_context():
        init_db()
        seed_base(PASSWORD)
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, path="/login"):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html)[1]


def login(client, username, password=PASSWORD):
    token = csrf(client)
    return client.post("/login", data={"username": username, "password": password, "csrf": token})


@pytest.fixture
def as_role(client):
    def _login(role):
        login(client, role)
        return csrf(client, "/login")  # every role can open it, couriers have no board

    return _login
