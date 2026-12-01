from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.database import get_db
from app.models.calculation import Calculation, Division
from app.models.user import User
from app.schemas.calculation import CalculationBase, CalculationUpdate
from app.schemas.user import PasswordUpdate, UserCreate


def test_database_dependency_closes_session(monkeypatch):
    class FakeSession:
        closed = False

        def close(self):
            self.closed = True

    session = FakeSession()
    monkeypatch.setitem(get_db.__globals__, "SessionLocal", lambda: session)
    dependency = get_db()
    assert next(dependency) is session
    with pytest.raises(StopIteration):
        next(dependency)
    assert session.closed


def test_calculation_factory_repr_and_abstract_method():
    calculation = Calculation.create("addition", uuid4(), [1, 2])
    assert repr(calculation) == "<Calculation(type=addition, inputs=[1, 2])>"
    with pytest.raises(NotImplementedError):
        Calculation.get_result(object())
    with pytest.raises(ValueError, match="Unsupported calculation type"):
        Calculation.create("square-root", uuid4(), [4])


@pytest.mark.parametrize(
    "calculation_type, inputs, expected",
    [
        ("subtraction", [10, 3, 2], 5),
        ("multiplication", [2, 3, 4], 24),
        ("division", [100, 2, 5], 10),
    ],
)
def test_calculation_models_compute_results(calculation_type, inputs, expected):
    calculation = Calculation.create(calculation_type, uuid4(), inputs)
    assert calculation.get_result() == expected


@pytest.mark.parametrize(
    "calculation_type",
    ["addition", "subtraction", "multiplication", "division"],
)
def test_calculation_models_reject_invalid_inputs(calculation_type):
    calculation = Calculation.create(calculation_type, uuid4(), [1, 2])
    calculation.inputs = (1, 2)
    with pytest.raises(ValueError, match="Inputs must be a list"):
        calculation.get_result()

    calculation.inputs = [1]
    with pytest.raises(ValueError, match="at least two numbers"):
        calculation.get_result()


def test_division_model_rejects_zero_divisor():
    with pytest.raises(ValueError, match="Cannot divide by zero"):
        Division(user_id=uuid4(), inputs=[5, 0]).get_result()


def test_user_helpers_and_invalid_registration(db_session, fake_user_data):
    user = User(
        first_name="Before",
        last_name="Update",
        email=fake_user_data["email"],
        username=fake_user_data["username"],
        hashed_password="stored-hash",
    )
    assert user.hashed_password == "stored-hash"
    original_timestamp = datetime.now(timezone.utc)
    assert user.update(first_name="After") is user
    assert user.first_name == "After"
    assert user.updated_at >= original_timestamp

    with pytest.raises(ValueError, match="at least 6 characters"):
        User.register(db_session, {"email": "short@example.com", "password": "short"})
    with pytest.raises(ValueError, match="at least 6 characters"):
        User.register(db_session, {"email": "missing@example.com"})


def test_user_verify_token_claim_edge_cases(monkeypatch):
    from app.core.config import settings
    from jose import jwt

    no_subject = jwt.encode(
        {"other": "claim"},
        settings.JWT_SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    invalid_subject = jwt.encode(
        {"sub": "not-a-uuid"},
        settings.JWT_SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    assert User.verify_token(no_subject) is None
    assert User.verify_token(invalid_subject) is None
    assert User.verify_token("invalid.token") is None


@pytest.mark.parametrize(
    "password, expected",
    [
        ("short", "at least 8"),
        ("lowercase123", "uppercase"),
        ("UPPERCASE123", "lowercase"),
        ("NoDigitsHere", "digit"),
    ],
)
def test_user_create_rejects_password_strength(password, expected):
    with pytest.raises(ValidationError, match=expected):
        UserCreate(email="schema@example.com", password=password)


def test_user_create_rejects_mismatched_confirmation():
    with pytest.raises(ValidationError, match="Passwords do not match"):
        UserCreate(
            email="schema@example.com",
            password="SecurePass123",
            confirm_password="Different123",
        )
    invalid_short_password = UserCreate.model_construct(password="short")
    with pytest.raises(ValueError, match="at least 8 characters"):
        invalid_short_password.validate_password_strength()


def test_calculation_schema_validator_edges():
    with pytest.raises(ValidationError, match="Type must be one of"):
        CalculationBase(type=5, inputs=[1, 2])
    with pytest.raises(ValidationError, match="valid list"):
        CalculationBase(type="addition", inputs=(1, 2))
    with pytest.raises(ValidationError, match="Cannot divide by zero"):
        CalculationBase(type="division", inputs=[5, 0])

    invalid_update = CalculationUpdate.model_construct(inputs=[1])
    with pytest.raises(ValueError, match="At least two numbers"):
        invalid_update.validate_inputs()
    invalid_base = CalculationBase.model_construct(type="addition", inputs=[1])
    with pytest.raises(ValueError, match="At least two numbers"):
        invalid_base.validate_inputs()


def test_password_update_validation():
    data = {
        "current_password": "OldPass123",
        "new_password": "NewPass123",
        "confirm_new_password": "NewPass123",
    }
    assert PasswordUpdate(**data).new_password == "NewPass123"

    with pytest.raises(ValidationError, match="do not match"):
        PasswordUpdate(**(data | {"confirm_new_password": "Mismatch123"}))
    with pytest.raises(ValidationError, match="different"):
        PasswordUpdate(**(data | {"new_password": "OldPass123", "confirm_new_password": "OldPass123"}))
