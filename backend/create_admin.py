import getpass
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
