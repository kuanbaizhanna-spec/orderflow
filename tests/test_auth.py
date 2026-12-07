from conftest import csrf, login


def test_redirects_to_login(client):
    r = client.get("/board")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_login_and_logout(client):
    assert login(client, "operator").status_code == 302
    assert "Тапсырыстар тақтасы" in client.get("/board").get_data(as_text=True)
    client.post("/logout", data={"csrf": csrf(client, "/")})
    assert client.get("/board").status_code == 302


def test_wrong_password(client):
    r = login(client, "operator", "wrong")
    assert r.status_code == 200 and "қате" in r.get_data(as_text=True)


def test_lockout_after_five_failures(client):
    for _ in range(5):
        login(client, "manager", "wrong")
    r = login(client, "manager")  # correct password, but locked
    assert "бұғатталған" in r.get_data(as_text=True)
    assert client.get("/board").status_code == 302


def test_post_without_csrf_rejected(client):
    assert client.post("/login", data={"username": "admin", "password": "x"}).status_code == 400


def test_open_redirect_blocked(client):
    token = csrf(client)
    r = client.post("/login?next=//evil.com", data={"username": "admin", "password": "test-pass-123", "csrf": token})
    assert r.headers["Location"] == "/board"


def test_operator_cannot_open_manager_pages(client, as_role):
    as_role("operator")
    for path in ("/reports", "/clients", "/catalog", "/users", "/audit"):
        assert client.get(path).status_code == 403, path


def test_manager_cannot_open_admin_pages(client, as_role):
    as_role("manager")
    assert client.get("/reports").status_code == 200
    assert client.get("/users").status_code == 403


def test_admin_creates_user(client, as_role):
    token = as_role("admin")
    r = client.post("/users", data={"username": "aru", "password": "short", "role": "operator", "csrf": token})
    assert "8 таңба" in r.get_data(as_text=True)
    client.post("/users", data={"username": "aru", "password": "long-enough", "role": "operator", "csrf": token})
    client.post("/logout", data={"csrf": token})
    assert login(client, "aru", "long-enough").status_code == 302
