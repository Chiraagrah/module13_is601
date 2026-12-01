import uuid

import pytest
import requests


@pytest.fixture
def base_url(fastapi_server: str) -> str:
    return fastapi_server.rstrip("/")


@pytest.fixture
def registered_user(base_url: str) -> dict:
    user = {
        "first_name": "Playwright",
        "last_name": "User",
        "email": f"playwright.{uuid.uuid4()}@example.com",
        "username": f"pw_{uuid.uuid4().hex[:10]}",
        "password": "ValidPass123",
        "confirm_password": "ValidPass123",
    }
    response = requests.post(f"{base_url}/register", json=user)
    assert response.status_code == 201
    return user


@pytest.mark.e2e
def test_registration_success_ui(page, base_url: str):
    email = f"register.{uuid.uuid4()}@example.com"
    page.goto(f"{base_url}/register")
    page.fill("#username", f"user_{uuid.uuid4().hex[:8]}")
    page.fill("#email", email)
    page.fill("#first_name", "Front")
    page.fill("#last_name", "End")
    page.fill("#password", "ValidPass123")
    page.fill("#confirm_password", "ValidPass123")
    page.click("button[type=submit]")

    page.wait_for_selector("#successAlert:not(.hidden)")
    assert "Registration successful" in page.inner_text("#successMessage")


@pytest.mark.e2e
def test_login_success_ui(page, base_url: str, registered_user: dict):
    page.goto(f"{base_url}/login")
    page.fill("#email", registered_user["email"])
    page.fill("#password", registered_user["password"])
    page.click("button[type=submit]")

    page.wait_for_selector("#successAlert:not(.hidden)")
    assert "Login successful" in page.inner_text("#successMessage")
    assert page.evaluate("localStorage.getItem('access_token')") is not None


@pytest.mark.e2e
def test_short_password_registration_error_ui(page, base_url: str):
    page.goto(f"{base_url}/register")
    page.fill("#username", f"short_{uuid.uuid4().hex[:8]}")
    page.fill("#email", f"short.{uuid.uuid4()}@example.com")
    page.fill("#first_name", "Short")
    page.fill("#last_name", "Password")
    page.fill("#password", "short")
    page.fill("#confirm_password", "short")
    page.click("button[type=submit]")

    page.wait_for_selector("#errorAlert:not(.hidden)")
    assert "Password must be at least 8 characters" in page.inner_text("#errorMessage")


@pytest.mark.e2e
def test_wrong_password_login_error_ui(page, base_url: str, registered_user: dict):
    page.goto(f"{base_url}/login")
    page.fill("#email", registered_user["email"])
    page.fill("#password", "WrongPass123")
    page.click("button[type=submit]")

    page.wait_for_selector("#errorAlert:not(.hidden)")
    assert "Invalid" in page.inner_text("#errorMessage")
