import asyncio
import runpy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.auth.dependencies import get_current_active_user
from app.database import get_db
from app.main import app, lifespan, login_json
from app.models.calculation import Calculation
from app.models.user import User
from app.schemas.user import UserLogin, UserResponse


@pytest.fixture
def api_client(db_session):
    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_active_user] = lambda: api_user
    api_user = UserResponse(
        id=uuid4(),
        username="apiuser",
        email="apiuser@example.com",
        first_name="API",
        last_name="User",
        is_active=True,
        is_verified=False,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    try:
        yield TestClient(app), api_user
    finally:
        app.dependency_overrides.clear()


def registration_payload(**overrides):
    payload = {
        "first_name": "Route",
        "last_name": "Test",
        "username": f"route_{uuid4().hex[:12]}",
        "email": f"route.{uuid4()}@example.com",
        "password": "SecurePass123",
        "confirm_password": "SecurePass123",
    }
    return payload | overrides


def test_web_and_health_routes(api_client):
    client, _ = api_client
    for path in ("/", "/login", "/register", "/dashboard"):
        response = client.get(path)
        assert response.status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_registration_routes_and_duplicate_response(api_client):
    client, _ = api_client
    payload = registration_payload()
    assert client.post("/register", json=payload).status_code == 201
    duplicate = client.post("/auth/register", json=payload)
    assert duplicate.status_code == 400
    assert duplicate.json()["detail"] == "Username or email already exists"

    without_optional_profile = registration_payload(
        username=None, first_name="", last_name=""
    )
    response = client.post("/auth/register", json=without_optional_profile)
    assert response.status_code == 201
    assert response.json()["username"] == without_optional_profile["email"].split("@")[0]
    assert response.json()["first_name"] == "User"
    assert response.json()["last_name"] == "Account"


def test_login_routes_success_and_failure(api_client):
    client, _ = api_client
    user = registration_payload()
    assert client.post("/register", json=user).status_code == 201

    success = client.post(
        "/login", json={"email": user["email"], "password": user["password"]}
    )
    assert success.status_code == 200
    assert success.json()["access_token"]

    invalid_password = client.post(
        "/auth/login", json={"username": user["username"], "password": "Incorrect"}
    )
    assert invalid_password.status_code == 401
    assert invalid_password.json()["detail"] == "Invalid username or password"

    missing_identifier = client.post("/auth/login", json={"password": "SecurePass123"})
    assert missing_identifier.status_code == 422
    assert missing_identifier.json()["detail"] == "Username or email is required"

    form_success = client.post(
        "/auth/token",
        data={"username": user["username"], "password": user["password"]},
    )
    assert form_success.status_code == 200
    assert form_success.json()["token_type"] == "bearer"

    form_failure = client.post(
        "/auth/token", data={"username": user["username"], "password": "wrong"}
    )
    assert form_failure.status_code == 401


@pytest.mark.parametrize("expires_at", [None, datetime(2026, 1, 1)])
def test_login_normalizes_missing_or_naive_expiration(
    api_client, db_session, monkeypatch, expires_at
):
    _, api_user = api_client
    monkeypatch.setattr(
        User,
        "authenticate",
        lambda *_: {
            "access_token": "access",
            "refresh_token": "refresh",
            "expires_at": expires_at,
            "user": api_user,
        },
    )
    response = login_json(UserLogin(username="apiuser", password="password"), db_session)
    assert response.expires_at.tzinfo is not None


def test_calculation_create_error_and_crud_routes(api_client, db_session, monkeypatch):
    client, api_user = api_client
    user = User(
        id=api_user.id,
        first_name=api_user.first_name,
        last_name=api_user.last_name,
        email=api_user.email,
        username=api_user.username,
        password="not-used",
    )
    db_session.add(user)
    db_session.commit()

    created = client.post(
        "/calculations", json={"type": "addition", "inputs": [2, 3]}
    )
    assert created.status_code == 201
    calculation_id = created.json()["id"]
    assert created.json()["result"] == 5
    assert len(client.get("/calculations").json()) == 1
    assert client.get(f"/calculations/{calculation_id}").status_code == 200

    unchanged = client.put(f"/calculations/{calculation_id}", json={})
    assert unchanged.status_code == 200
    updated = client.put(
        f"/calculations/{calculation_id}", json={"inputs": [4, 5]}
    )
    assert updated.status_code == 200
    assert updated.json()["result"] == 9

    assert client.delete(f"/calculations/{calculation_id}").status_code == 204
    assert client.get(f"/calculations/{calculation_id}").status_code == 404

    invalid_id = "not-a-uuid"
    assert client.get(f"/calculations/{invalid_id}").status_code == 400
    assert client.put(f"/calculations/{invalid_id}", json={}).status_code == 400
    assert client.delete(f"/calculations/{invalid_id}").status_code == 400
    missing_id = str(uuid4())
    assert client.get(f"/calculations/{missing_id}").status_code == 404
    assert client.put(f"/calculations/{missing_id}", json={}).status_code == 404
    assert client.delete(f"/calculations/{missing_id}").status_code == 404

    monkeypatch.setattr(
        Calculation, "create", classmethod(lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("bad calculation")))
    )
    bad_calculation = client.post(
        "/calculations", json={"type": "addition", "inputs": [2, 3]}
    )
    assert bad_calculation.status_code == 400
    assert bad_calculation.json()["detail"] == "bad calculation"


def test_lifespan_creates_tables(monkeypatch):
    from app.main import Base

    calls = []
    monkeypatch.setattr(Base.metadata, "create_all", lambda **kwargs: calls.append(kwargs))
    async def run_lifespan():
        async with lifespan(app):
            assert calls == [{"bind": __import__("app.main", fromlist=["engine"]).engine}]

    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(asyncio.run, run_lifespan()).result()


def test_main_module_runs_uvicorn(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    runpy.run_path("app/main.py", run_name="__main__")
    assert calls
