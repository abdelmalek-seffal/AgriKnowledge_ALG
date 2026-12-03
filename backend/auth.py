import base64
import binascii
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from dotenv import dotenv_values
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .db import connect

PASSWORD_ITERATIONS = 310_000
ACCESS_TOKEN_TTL = 12 * 60 * 60
_bearer = HTTPBearer(auto_error=False)
_env_file = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str
    role: str
    token_version: int


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return "$".join((
        "pbkdf2_sha256",
        str(PASSWORD_ITERATIONS),
        base64.urlsafe_b64encode(salt).decode("ascii").rstrip("="),
        base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="),
    ))


def verify_password(password: str, password_hash: str) -> bool:
    try:
        scheme, iterations_text, salt_text, digest_text = password_hash.split("$")
        iterations = int(iterations_text)
        if scheme != "pbkdf2_sha256" or not 100_000 <= iterations <= 1_000_000:
            return False
        salt = _decode_part(salt_text)
        expected = _decode_part(digest_text)
    except (ValueError, binascii.Error):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _decode_part(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _configured_value(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    return str(dotenv_values(_env_file).get(name) or "").strip()


def _secret_key() -> bytes:
    secret = _configured_value("AGRIVISION_SECRET_KEY")
    if len(secret.encode("utf-8")) < 32:
        raise HTTPException(
            status_code=503,
            detail="المصادقة غير مهيأة. أنشئ مسؤولاً أولاً عبر python -m backend.create_admin.",
        )
    return secret.encode("utf-8")


def create_access_token(user_id: int, token_version: int) -> str:
    payload = json.dumps(
        {"sub": user_id, "ver": token_version, "exp": int(time.time()) + ACCESS_TOKEN_TTL},
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    signature = hmac.new(_secret_key(), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{base64.urlsafe_b64encode(signature).decode('ascii').rstrip('=')}"


def _read_access_token(token: str) -> dict[str, int]:
    try:
        encoded, signature_text = token.split(".")
        signature = _decode_part(signature_text)
        expected = hmac.new(_secret_key(), encoded.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid signature")
        payload = json.loads(_decode_part(encoded))
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("sub"), int)
            or not isinstance(payload.get("ver"), int)
            or not isinstance(payload.get("exp"), int)
            or payload["exp"] <= int(time.time())
        ):
            raise ValueError("Invalid token claims")
        return payload
    except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
        raise HTTPException(
            status_code=401,
            detail="رمز الدخول غير صالح أو منتهي الصلاحية.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="يتطلب هذا المسار تسجيل الدخول.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    claims = _read_access_token(credentials.credentials)
    with connect() as c:
        row = c.execute(
            "SELECT id,username,role,token_version,is_active FROM users WHERE id=?",
            (claims["sub"],),
        ).fetchone()
    if row is None or not row["is_active"] or row["token_version"] != claims["ver"]:
        raise HTTPException(
            status_code=401,
            detail="الحساب غير نشط أو تم إلغاء رمز الدخول.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return CurrentUser(row["id"], row["username"], row["role"], row["token_version"])


def require_roles(*roles: str) -> Callable[..., CurrentUser]:
    def check_role(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role != "admin" and user.role not in roles:
            raise HTTPException(status_code=403, detail="لا تملك الصلاحية لتنفيذ هذه العملية.")
        return user

    return check_role


def require_device_token(x_device_token: str | None = Header(default=None)) -> None:
    expected = _configured_value("AGRIVISION_DEVICE_TOKEN")
    if len(expected) < 32:
        raise HTTPException(
            status_code=503,
            detail="استقبال الأجهزة غير مهيأ. عيّن AGRIVISION_DEVICE_TOKEN في ملف .env.",
        )
    if not x_device_token or not hmac.compare_digest(x_device_token, expected):
        raise HTTPException(
            status_code=401,
            detail="رمز الجهاز غير صالح.",
            headers={"WWW-Authenticate": "Device"},
        )
