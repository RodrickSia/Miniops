from tests.conftest import make_project, signup


def test_first_user_is_org_admin_and_second_is_not(client):
    first = signup(client, "alice")
    second = signup(client, "bob")
    assert client.get("/api/auth/me", headers=first).json()["is_org_admin"] is True
    assert client.get("/api/auth/me", headers=second).json()["is_org_admin"] is False


def test_login_sets_session_cookie_and_rejects_bad_password(client):
    signup(client, "alice", "correct-horse")
    assert (
        client.post("/api/auth/login", json={"username": "alice", "password": "nope-nope"}).status_code == 401
    )
    resp = client.post("/api/auth/login", json={"username": "Alice", "password": "correct-horse"})
    assert resp.status_code == 200
    assert "mb_session" in resp.cookies
    assert client.get("/api/auth/me").status_code == 200  # cookie auth works without headers


def test_duplicate_and_invalid_usernames(client):
    signup(client, "alice")
    assert (
        client.post("/api/auth/signup", json={"username": "alice", "password": "12345678"}).status_code == 409
    )
    assert (
        client.post("/api/auth/signup", json={"username": "a b", "password": "12345678"}).status_code == 422
    )


def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/auth/verify").status_code == 401


def test_api_tokens_authenticate_and_can_be_revoked(client):
    headers = signup(client, "alice")
    created = client.post("/api/tokens", json={"name": "ci"}, headers=headers).json()
    assert created["token"].startswith("mbt_")
    token_headers = {"Authorization": f"Bearer {created['token']}"}
    assert client.get("/api/auth/me", headers=token_headers).json()["username"] == "alice"
    listed = client.get("/api/tokens", headers=headers).json()
    assert [t["name"] for t in listed] == ["ci"] and "token" not in listed[0]
    assert client.delete(f"/api/tokens/{created['id']}", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=token_headers).status_code == 401


def test_forward_auth_accepts_sessions(client):
    headers = signup(client, "alice")
    resp = client.get("/api/auth/verify", headers=headers)
    assert resp.status_code == 200 and resp.headers["X-MB-User"] == "alice"


def test_me_lists_project_memberships(client):
    headers = signup(client, "alice")
    make_project(client, headers, "Fraud Detection")
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["projects"] == [{"slug": "fraud-detection", "name": "Fraud Detection", "role": "admin"}]
