import asyncio
import builtins
from concurrent.futures import ThreadPoolExecutor
import importlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException
from jose import jwt

from app.auth import jwt as auth_jwt
from app.auth import redis as auth_redis
from app.models.user import User
from app.schemas.token import TokenType


def run_async(coroutine):
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coroutine).result()


def test_password_hash_and_verification():
    encoded = auth_jwt.get_password_hash("SecurePass123")
    assert encoded != "SecurePass123"
    assert auth_jwt.verify_password("SecurePass123", encoded)
    assert not auth_jwt.verify_password("WrongPassword", encoded)


@pytest.mark.parametrize("token_type", [TokenType.ACCESS, TokenType.REFRESH])
def test_create_and_decode_token(token_type, monkeypatch):
    async def not_blacklisted(_jti):
        return False

    monkeypatch.setattr(auth_jwt, "is_blacklisted", not_blacklisted)
    user_id = uuid4()
    token = auth_jwt.create_token(user_id, token_type)
    payload = run_async(auth_jwt.decode_token(token, token_type))
    assert payload["sub"] == str(user_id)
    assert payload["type"] == token_type.value


def test_create_token_custom_expiration_and_encode_error(monkeypatch):
    token = auth_jwt.create_token(
        "user-id", TokenType.ACCESS, expires_delta=timedelta(minutes=2)
    )
    assert jwt.get_unverified_claims(token)["sub"] == "user-id"

    monkeypatch.setattr(auth_jwt.jwt, "encode", lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("encode failed")))
    with pytest.raises(HTTPException) as error:
        auth_jwt.create_token("user-id", TokenType.ACCESS)
    assert error.value.status_code == 500
    assert "encode failed" in error.value.detail


def test_decode_rejects_expired_invalid_type_and_blacklisted_tokens(monkeypatch):
    expired = auth_jwt.create_token(
        "expired", TokenType.ACCESS, expires_delta=timedelta(seconds=-1)
    )
    monkeypatch.setattr(auth_jwt, "is_blacklisted", lambda _jti: asyncio.sleep(0, result=False))
    with pytest.raises(HTTPException, match="Token has expired"):
        run_async(auth_jwt.decode_token(expired, TokenType.ACCESS))

    secret = auth_jwt.settings.JWT_SECRET_KEY
    wrong_type = jwt.encode(
        {
            "sub": "user",
            "type": TokenType.REFRESH.value,
            "exp": datetime.now(timezone.utc) + timedelta(minutes=1),
            "iat": datetime.now(timezone.utc),
            "jti": "wrong-type",
        },
        secret,
        algorithm=auth_jwt.settings.ALGORITHM,
    )
    with pytest.raises(HTTPException, match="Invalid token type"):
        run_async(auth_jwt.decode_token(wrong_type, TokenType.ACCESS))

    valid = auth_jwt.create_token("user", TokenType.ACCESS)
    monkeypatch.setattr(auth_jwt, "is_blacklisted", lambda _jti: asyncio.sleep(0, result=True))
    with pytest.raises(HTTPException, match="Token has been revoked"):
        run_async(auth_jwt.decode_token(valid, TokenType.ACCESS))

    with pytest.raises(HTTPException, match="Could not validate credentials"):
        run_async(auth_jwt.decode_token("not-a-token", TokenType.ACCESS))
    monkeypatch.setattr(auth_jwt, "is_blacklisted", lambda _jti: asyncio.sleep(0, result=False))
    assert run_async(
        auth_jwt.decode_token(expired, TokenType.ACCESS, verify_exp=False)
    )["sub"] == "expired"


def test_jwt_get_current_user_success_missing_inactive_and_decode_error(
    db_session, test_user, monkeypatch
):
    async def not_blacklisted(_jti):
        return False

    monkeypatch.setattr(auth_jwt, "is_blacklisted", not_blacklisted)
    token = auth_jwt.create_token(test_user.id, TokenType.ACCESS)
    assert run_async(auth_jwt.get_current_user(token, db_session)).id == test_user.id

    missing_token = auth_jwt.create_token(uuid4(), TokenType.ACCESS)
    with pytest.raises(HTTPException) as not_found:
        run_async(auth_jwt.get_current_user(missing_token, db_session))
    assert not_found.value.status_code == 401

    test_user.is_active = False
    db_session.commit()
    with pytest.raises(HTTPException) as inactive:
        run_async(auth_jwt.get_current_user(token, db_session))
    assert inactive.value.status_code == 401

    async def missing_subject(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(auth_jwt, "decode_token", missing_subject)
    with pytest.raises(HTTPException) as malformed:
        run_async(auth_jwt.get_current_user("token", db_session))
    assert malformed.value.status_code == 401


def test_redis_optional_and_available_paths(monkeypatch):
    async def exercise_optional_redis():
        monkeypatch.setattr(auth_redis, "redis_asyncio", None)
        assert await auth_redis.get_redis() is None
        await auth_redis.add_to_blacklist("jti", 60)
        assert await auth_redis.is_blacklisted("jti") is False

    run_async(exercise_optional_redis())

    class FakeRedis:
        def __init__(self):
            self.values = {}

        async def set(self, key, value, ex):
            self.values[key] = (value, ex)

        async def exists(self, key):
            return key in self.values

    redis_client = FakeRedis()

    class FakeRedisLibrary:
        @staticmethod
        def from_url(_url):
            return redis_client

    async def exercise_redis():
        monkeypatch.setattr(auth_redis, "redis_asyncio", FakeRedisLibrary)
        if hasattr(auth_redis.get_redis, "redis"):
            del auth_redis.get_redis.redis
        assert await auth_redis.get_redis() is redis_client
        await auth_redis.add_to_blacklist("active-jti", 60)
        assert await auth_redis.is_blacklisted("active-jti")

    run_async(exercise_redis())
    del auth_redis.get_redis.redis


def test_redis_client_import_is_optional(monkeypatch):
    original_import = builtins.__import__

    def import_without_redis(name, *args, **kwargs):
        if name == "redis":
            raise ImportError("Redis client is unavailable")
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "__import__", import_without_redis)
        importlib.reload(auth_redis)
        assert auth_redis.redis_asyncio is None

    importlib.reload(auth_redis)
    assert auth_redis.redis_asyncio is not None
