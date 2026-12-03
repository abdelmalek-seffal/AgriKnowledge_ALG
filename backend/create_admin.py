import getpass
import hashlib
import os
import re
import secrets
import sqlite3
from pathlib import Path

from dotenv import load_dotenv, set_key

from .auth import hash_password
from .db import connect, init_db

BASE = Path(__file__).resolve().parents[1]
ENV_FILE = BASE / ".env"


def _validate_admin_credentials(username: str, password: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,80}", username):
        raise RuntimeError("The administrator username is invalid.")
    if len(password) < 12 or len(password) > 256:
        raise RuntimeError(
            "The administrator password must be between 12 and 256 characters."
        )


def bootstrap_admin_from_env() -> bool:
    username = os.getenv("AGRIVISION_BOOTSTRAP_ADMIN_USERNAME", "").strip()
    password = os.getenv("AGRIVISION_BOOTSTRAP_ADMIN_PASSWORD", "")

    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return False
        if not username and not password:
            return False
        if not username or not password:
            raise RuntimeError(
                "Set both AGRIVISION_BOOTSTRAP_ADMIN_USERNAME and "
                "AGRIVISION_BOOTSTRAP_ADMIN_PASSWORD to bootstrap the first admin."
            )
        _validate_admin_credentials(username, password)

        c.execute(
            "INSERT INTO users(username,password_hash,role) VALUES(?,?, 'admin')",
            (username, hash_password(password)),
        )
    return True


def reset_admin_password_from_env() -> bool:
    username = os.getenv("AGRIVISION_ADMIN_RESET_USERNAME", "").strip()
    password = os.getenv("AGRIVISION_ADMIN_RESET_PASSWORD", "")
    token = os.getenv("AGRIVISION_ADMIN_RESET_TOKEN", "")
    if not username and not password and not token:
        return False
    if not username or not password or not token:
        raise RuntimeError(
            "Set AGRIVISION_ADMIN_RESET_USERNAME, "
            "AGRIVISION_ADMIN_RESET_PASSWORD, and AGRIVISION_ADMIN_RESET_TOKEN together."
        )
    _validate_admin_credentials(username, password)
    if len(token) < 32:
        raise RuntimeError("The one-time administrator reset token must be at least 32 characters.")

    marker = "admin_password_reset:" + hashlib.sha256(token.encode("utf-8")).hexdigest()
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM app_settings WHERE key=?", (marker,)).fetchone():
            return False
        admin = c.execute(
            "SELECT id FROM users WHERE username=? AND role='admin' AND is_active=1",
            (username,),
        ).fetchone()
        if admin is None:
            raise RuntimeError("No active administrator matches the reset username.")
        c.execute(
            "UPDATE users SET password_hash=?,token_version=token_version+1 WHERE id=?",
            (hash_password(password), admin["id"]),
        )
        c.execute(
            "INSERT INTO app_settings(key,value) VALUES(?,CURRENT_TIMESTAMP)",
            (marker,),
        )
    return True


def main() -> None:
    load_dotenv(ENV_FILE)
    secret = os.getenv("AGRIVISION_SECRET_KEY", "").strip()
    if len(secret.encode("utf-8")) < 32:
        secret = secrets.token_urlsafe(48)
        set_key(str(ENV_FILE), "AGRIVISION_SECRET_KEY", secret)
        os.environ["AGRIVISION_SECRET_KEY"] = secret
        print("تم إنشاء مفتاح المصادقة المحلي وحفظه في .env.")

    init_db()
    with connect() as c:
        if c.execute("SELECT 1 FROM users WHERE role='admin' AND is_active=1").fetchone():
            raise SystemExit("يوجد مسؤول نشط بالفعل. أنشئ الحسابات الإضافية من API إدارة المستخدمين.")

    username = input("اسم المستخدم للمسؤول (أحرف وأرقام و . _ -): ").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,80}", username):
        raise SystemExit("اسم المستخدم غير صالح؛ الحد 3-80 محرفاً مسموحاً.")
    password = getpass.getpass("كلمة المرور (12 محرفاً على الأقل): ")
    if len(password) < 12 or len(password) > 256:
        raise SystemExit("يجب أن تكون كلمة المرور بين 12 و256 محرفاً.")
    if password != getpass.getpass("أعد كتابة كلمة المرور: "):
        raise SystemExit("كلمتا المرور غير متطابقتين.")

    with connect() as c:
        try:
            c.execute(
                "INSERT INTO users(username,password_hash,role) VALUES(?,?, 'admin')",
                (username, hash_password(password)),
            )
        except sqlite3.IntegrityError as exc:
            raise SystemExit("تعذر إنشاء حساب المسؤول. تحقق من قاعدة البيانات واسم المستخدم.") from exc
    print("تم إنشاء حساب المسؤول. احتفظ بملف .env ولا تشاركه.")


if __name__ == "__main__":
    main()
