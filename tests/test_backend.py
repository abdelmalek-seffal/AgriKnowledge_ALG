from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import auth, create_admin, db, main, training


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(main, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setenv("AGRIVISION_SECRET_KEY", "test-secret-key-for-agrivision-tests-32-bytes")
    monkeypatch.setenv("AGRIVISION_DEVICE_TOKEN", "test-device-token-for-agrivision-tests-32")
    main.UPLOADS.mkdir(parents=True, exist_ok=True)
    db.init_db()
    with db.connect() as c:
        c.execute(
            "INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
            ("admin", auth.hash_password("correct-horse-battery"), "admin"),
        )
    with TestClient(main.app) as test_client:
        response = test_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "correct-horse-battery"},
        )
        assert response.status_code == 200
        test_client.headers.update({"Authorization": f"Bearer {response.json()['access_token']}"})
        yield test_client


def make_png():
    stream = BytesIO()
    Image.new("RGB", (16, 16), "green").save(stream, format="PNG")
    return stream.getvalue()


def test_health_and_default_categories(client):
    assert client.get("/api/health").json()["ok"] is True
    names = {item["name"] for item in client.get("/api/categories").json()}
    assert "نباتات" in names
    duplicate = client.post("/api/categories", json={"name": "نباتات"})
    assert duplicate.status_code == 409


def test_database_migrations_preserve_legacy_records_and_are_idempotent(tmp_path, monkeypatch):
    import sqlite3

    database = tmp_path / "legacy.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE images(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          filename TEXT NOT NULL, stored_name TEXT NOT NULL,
          category TEXT DEFAULT '', condition TEXT DEFAULT 'غير معروف',
          notes TEXT DEFAULT '', labeled INTEGER DEFAULT 0,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE categories(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE);
        CREATE TABLE events(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          action TEXT NOT NULL, detail TEXT DEFAULT '',
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE telemetry(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id TEXT, temperature REAL, humidity REAL,
          soil_moisture REAL, light_level REAL,
          payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE annotations(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
          category TEXT NOT NULL,
          x_center REAL NOT NULL CHECK(x_center >= 0 AND x_center <= 1),
          y_center REAL NOT NULL CHECK(y_center >= 0 AND y_center <= 1),
          width REAL NOT NULL CHECK(width > 0 AND width <= 1),
          height REAL NOT NULL CHECK(height > 0 AND height <= 1),
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE users(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          username TEXT NOT NULL UNIQUE COLLATE NOCASE,
          password_hash TEXT NOT NULL,
          role TEXT NOT NULL CHECK(role IN ('admin','annotator','viewer')),
          is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
          token_version INTEGER NOT NULL DEFAULT 0,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO images(filename,stored_name) VALUES('legacy.jpg','legacy.jpg');
        INSERT INTO events(action,detail) VALUES('legacy event','preserve me');
        """
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(db, "DB_PATH", database)

    db.init_db()
    db.init_db()

    with db.connect() as migrated:
        image = migrated.execute("SELECT filename FROM images WHERE id=1").fetchone()
        event_row = migrated.execute("SELECT detail FROM events WHERE id=1").fetchone()
        migration_versions = [
            row["version"]
            for row in migrated.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
        new_tables = {
            row["name"]
            for row in migrated.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }

    assert image["filename"] == "legacy.jpg"
    assert event_row["detail"] == "preserve me"
    assert migration_versions == [1, 2]
    assert {"datasets", "model_versions", "training_jobs", "predictions", "app_settings"} <= new_tables


def test_upload_valid_image_and_reject_fake_image(client):
    good = client.post("/api/images", files={"files": ("leaf.png", make_png(), "image/png")})
    assert good.status_code == 200
    assert good.json()["count"] == 1

    bad = client.post("/api/images", files={"files": ("fake.png", b"not an image", "image/png")})
    assert bad.status_code == 415


def test_invalid_batch_upload_does_not_store_valid_prefix(client):
    response = client.post(
        "/api/images",
        files=[
            ("files", ("leaf.png", make_png(), "image/png")),
            ("files", ("notes.txt", b"not an image", "text/plain")),
        ],
    )
    assert response.status_code == 415
    assert client.get("/api/images").json() == []


def test_annotation_requires_existing_category(client):
    uploaded = client.post("/api/images", files={"files": ("leaf.png", make_png(), "image/png")}).json()
    image_id = uploaded["uploaded"][0]["id"]
    invalid = client.patch(f"/api/images/{image_id}/annotation", json={"category": "غير موجود"})
    assert invalid.status_code == 422
    valid = client.patch(f"/api/images/{image_id}/annotation", json={"category": "نباتات", "condition": "سليم"})
    assert valid.status_code == 200


def test_telemetry_rejects_out_of_range_values(client):
    headers = {"X-Device-Token": "test-device-token-for-agrivision-tests-32"}
    response = client.post("/api/telemetry", json={"humidity": 140}, headers=headers)
    assert response.status_code == 422
    valid = client.post(
        "/api/telemetry",
        json={"temperature": 25, "humidity": 60},
        headers=headers,
    )
    assert valid.status_code == 200


def test_training_path_cannot_escape_project(client):
    response = client.post("/api/training/start", json={"data_yaml": "../../outside.yaml", "epochs": 1})
    assert response.status_code == 400
    missing_dataset = client.post(
        "/api/training/start",
        json={"data_yaml": "datasets/missing.yaml", "epochs": 1},
    )
    assert missing_dataset.status_code == 422


@pytest.mark.parametrize("empty_split", ["train", "val"])
def test_training_rejects_dataset_split_without_images(tmp_path, monkeypatch, empty_split):
    dataset = tmp_path / "dataset"
    for split in ("train", "val"):
        image_dir = dataset / "images" / split
        image_dir.mkdir(parents=True)
        if split != empty_split:
            (image_dir / "leaf.jpg").write_bytes(b"placeholder")
    (dataset / "data.yaml").write_text(
        "train: images/train\nval: images/val\nnames:\n  0: leaf\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(training, "BASE", tmp_path)

    started, message = training.start(str(dataset / "data.yaml"), epochs=1)

    assert not started
    assert f"مجلد {empty_split} لا يحتوي ملفات صور" in message


def test_bounding_boxes_are_saved_and_validated(client):
    uploaded = client.post("/api/images", files={"files": ("leaf.png", make_png(), "image/png")}).json()
    image_id = uploaded["uploaded"][0]["id"]
    valid = {"boxes": [{"category": "نباتات", "x_center": 0.5, "y_center": 0.5, "width": 0.4, "height": 0.3}]}
    saved = client.put(f"/api/images/{image_id}/boxes", json=valid)
    assert saved.status_code == 200 and saved.json()["count"] == 1
    loaded = client.get(f"/api/images/{image_id}/boxes")
    assert loaded.status_code == 200
    assert loaded.json()[0]["category"] == "نباتات"
    invalid = {"boxes": [{"category": "نباتات", "x_center": 0.95, "y_center": 0.5, "width": 0.4, "height": 0.2}]}
    assert client.put(f"/api/images/{image_id}/boxes", json=invalid).status_code == 422


def test_yolo_export_contains_images_labels_and_yaml(client):
    ids = []
    for name in ("leaf-a.png", "leaf-b.png"):
        result = client.post("/api/images", files={"files": (name, make_png(), "image/png")}).json()
        ids.append(result["uploaded"][0]["id"])
    payload = {"boxes": [{"category": "نباتات", "x_center": 0.5, "y_center": 0.5, "width": 0.5, "height": 0.5}]}
    for image_id in ids:
        assert client.put(f"/api/images/{image_id}/boxes", json=payload).status_code == 200
    exported = client.get("/api/dataset/export")
    assert exported.status_code == 200
    from zipfile import ZipFile
    from io import BytesIO as IO
    import yaml
    with ZipFile(IO(exported.content)) as archive:
        names = archive.namelist()
        assert "agrivision_dataset/data.yaml" in names
        assert len([n for n in names if n.endswith(".txt") and "/labels/" in n]) == 2
        config = yaml.safe_load(archive.read("agrivision_dataset/data.yaml"))
        assert "path" not in config
        assert config["names"][0] == "نباتات"
        assert len([n for n in names if "/images/" in n and n.endswith(".png")]) == 2


def test_cannot_delete_category_used_by_bounding_boxes(client):
    uploaded = client.post("/api/images", files={"files": ("leaf.png", make_png(), "image/png")}).json()
    image_id = uploaded["uploaded"][0]["id"]
    client.put(f"/api/images/{image_id}/boxes", json={"boxes": [{"category": "نباتات", "x_center": 0.5, "y_center": 0.5, "width": 0.2, "height": 0.2}]})
    category_id = next(c["id"] for c in client.get('/api/categories').json() if c['name'] == 'نباتات')
    assert client.delete(f"/api/categories/{category_id}").status_code == 409


def test_api_requires_authentication_and_health_is_public(client):
    assert client.get("/api/health").status_code == 200
    response = client.get("/api/categories", headers={"Authorization": ""})
    assert response.status_code == 401


def test_login_rejects_invalid_password(client):
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "wrong-password"},
    )
    assert response.status_code == 401


def test_public_registration_creates_viewer_with_hashed_password(client):
    response = client.post(
        "/api/auth/register",
        json={
            "username": "new_member",
            "password": "secure-registration-password",
            "role": "admin",
        },
    )
    assert response.status_code == 201
    assert response.json()["username"] == "new_member"
    assert response.json()["role"] == "viewer"
    assert "password_hash" not in response.json()

    with db.connect() as c:
        user = c.execute(
            "SELECT password_hash,role FROM users WHERE username='new_member'"
        ).fetchone()
    assert user["role"] == "viewer"
    assert auth.verify_password("secure-registration-password", user["password_hash"])

    login = client.post(
        "/api/auth/login",
        json={"username": "new_member", "password": "secure-registration-password"},
    )
    assert login.status_code == 200
    duplicate = client.post(
        "/api/auth/register",
        json={"username": "new_member", "password": "another-secure-password"},
    )
    assert duplicate.status_code == 409


def test_public_registration_enforces_password_minimum(client):
    response = client.post(
        "/api/auth/register",
        json={"username": "short_pass", "password": "too-short"},
    )
    assert response.status_code == 422


def test_public_registration_accepts_email_as_login_name(client):
    response = client.post(
        "/api/auth/register",
        json={"username": "new.member@example.com", "password": "secure-registration-password"},
    )
    assert response.status_code == 201
    assert response.json()["username"] == "new.member@example.com"
    login = client.post(
        "/api/auth/login",
        json={"username": "new.member@example.com", "password": "secure-registration-password"},
    )
    assert login.status_code == 200


def test_role_permissions_and_user_password_hashing(client):
    created = client.post(
        "/api/users",
        json={"username": "read_only", "password": "long-enough-password", "role": "viewer"},
    )
    assert created.status_code == 201
    assert "password_hash" not in created.json()

    viewer_login = client.post(
        "/api/auth/login",
        json={"username": "read_only", "password": "long-enough-password"},
    )
    with TestClient(main.app) as viewer:
        viewer.headers.update({"Authorization": f"Bearer {viewer_login.json()['access_token']}"})
        assert viewer.get("/api/categories").status_code == 200
        assert viewer.post("/api/categories", json={"name": "new-category"}).status_code == 403
        assert viewer.get("/api/users").status_code == 403

    with db.connect() as c:
        password_hash = c.execute(
            "SELECT password_hash FROM users WHERE username='read_only'"
        ).fetchone()["password_hash"]
    assert password_hash != "long-enough-password"
    assert auth.verify_password("long-enough-password", password_hash)


def test_user_updates_revoke_tokens_and_preserve_last_admin(client):
    response = client.get("/api/auth/me")
    admin_id = response.json()["id"]
    last_admin = client.patch(f"/api/users/{admin_id}", json={"is_active": False})
    assert last_admin.status_code == 409

    user = client.post(
        "/api/users",
        json={"username": "temporary", "password": "another-long-password", "role": "viewer"},
    ).json()
    login = client.post(
        "/api/auth/login",
        json={"username": "temporary", "password": "another-long-password"},
    )
    token = login.json()["access_token"]
    updated = client.patch(f"/api/users/{user['id']}", json={"role": "annotator"})
    assert updated.status_code == 200
    assert client.get("/api/categories", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_image_file_is_not_available_without_authentication(client):
    uploaded = client.post("/api/images", files={"files": ("leaf.png", make_png(), "image/png")}).json()
    item = uploaded["uploaded"][0]
    image = client.get(f"/api/images/{item['id']}/file")
    assert image.status_code == 200
    denied = client.get(
        f"/api/images/{item['id']}/file",
        headers={"Authorization": ""},
    )
    assert denied.status_code == 401
    assert client.get(f"/uploads/{item['stored_name']}").status_code == 404


def test_prediction_returns_detection_notice_and_reuses_loaded_model(tmp_path, monkeypatch):
    from backend import ai_engine

    image = tmp_path / "leaf.png"
    image.write_bytes(b"test")
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"test")
    load_count = 0

    class Coordinate:
        def tolist(self):
            return [1.0, 2.0, 10.0, 12.0]

    class FakeBox:
        cls = [2]
        conf = [0.87654]
        xyxy = [Coordinate()]

    class FakeResult:
        names = {2: "tomato_leaf_late_blight"}
        boxes = [FakeBox()]

    class FakeModel:
        def __call__(self, _image, verbose=False):
            assert verbose is False
            return [FakeResult()]

    def fake_yolo(_path):
        nonlocal load_count
        load_count += 1
        return FakeModel()

    monkeypatch.setattr(ai_engine, "MODEL_PATH", weights)
    monkeypatch.setattr(ai_engine, "_model", None)
    monkeypatch.setattr(ai_engine, "_model_mtime_ns", None)
    monkeypatch.setitem(__import__("sys").modules, "ultralytics", type("Module", (), {"YOLO": fake_yolo}))

    first = ai_engine.predict(str(image))
    second = ai_engine.predict(str(image))

    assert first["available"] is True
    assert first["detections"] == [
        {
            "class_id": 2,
            "class_name": "tomato_leaf_late_blight",
            "confidence": 0.8765,
            "xyxy": [1.0, 2.0, 10.0, 12.0],
        }
    ]
    assert "لا يشخّص نقص العناصر الغذائية" in first["notice"]
    assert second["available"] is True
    assert load_count == 1


def test_prediction_reports_missing_model_and_image(tmp_path, monkeypatch):
    from backend import ai_engine

    monkeypatch.setattr(ai_engine, "MODEL_PATH", tmp_path / "missing.pt")
    assert ai_engine.predict(str(tmp_path / "leaf.png"))["available"] is False

    weights = tmp_path / "best.pt"
    weights.write_bytes(b"test")
    monkeypatch.setattr(ai_engine, "MODEL_PATH", weights)
    result = ai_engine.predict(str(tmp_path / "missing.png"))
    assert result == {"available": False, "message": "ملف الصورة غير موجود."}


def test_device_telemetry_requires_valid_device_token(client):
    payload = {"temperature": 25, "humidity": 60}
    missing = client.post("/api/telemetry", json=payload, headers={"X-Device-Token": ""})
    assert missing.status_code == 401
    invalid = client.post("/api/telemetry", json=payload, headers={"X-Device-Token": "wrong"})
    assert invalid.status_code == 401


def test_missing_auth_secret_fails_closed(client, monkeypatch, tmp_path):
    monkeypatch.delenv("AGRIVISION_SECRET_KEY")
    monkeypatch.setattr(auth, "_env_file", tmp_path / "missing.env")
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "correct-horse-battery"},
    )
    assert response.status_code == 503


def test_missing_device_secret_fails_closed(client, monkeypatch, tmp_path):
    monkeypatch.delenv("AGRIVISION_DEVICE_TOKEN")
    monkeypatch.setattr(auth, "_env_file", tmp_path / "missing.env")
    response = client.post(
        "/api/telemetry",
        json={"temperature": 25},
        headers={"X-Device-Token": "test-device-token-for-agrivision-tests-32"},
    )
    assert response.status_code == 503


def test_admin_bootstrap_creates_secret_and_hashed_user(monkeypatch, tmp_path):
    monkeypatch.delenv("AGRIVISION_SECRET_KEY", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "bootstrap.db")
    monkeypatch.setattr(create_admin, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr("builtins.input", lambda _prompt: "first-admin")
    passwords = iter(("bootstrap-password", "bootstrap-password"))
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda _prompt: next(passwords))

    create_admin.main()

    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "AGRIVISION_SECRET_KEY=" in env_text
    with db.connect() as c:
        user = c.execute(
            "SELECT username,password_hash,role FROM users WHERE username='first-admin'"
        ).fetchone()
    assert user["role"] == "admin"
    assert auth.verify_password("bootstrap-password", user["password_hash"])


def test_env_admin_bootstrap_creates_first_admin_only_once(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "env-bootstrap.db")
    monkeypatch.setenv("AGRIVISION_BOOTSTRAP_ADMIN_USERNAME", "render-admin")
    monkeypatch.setenv("AGRIVISION_BOOTSTRAP_ADMIN_PASSWORD", "long-render-password")
    db.init_db()

    assert create_admin.bootstrap_admin_from_env() is True
    assert create_admin.bootstrap_admin_from_env() is False

    with db.connect() as c:
        users = c.execute(
            "SELECT username,password_hash,role FROM users"
        ).fetchall()
    assert len(users) == 1
    assert users[0]["username"] == "render-admin"
    assert users[0]["role"] == "admin"
    assert auth.verify_password("long-render-password", users[0]["password_hash"])


def test_env_admin_bootstrap_rejects_partial_credentials(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "partial-bootstrap.db")
    monkeypatch.setenv("AGRIVISION_BOOTSTRAP_ADMIN_USERNAME", "render-admin")
    monkeypatch.delenv("AGRIVISION_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    db.init_db()

    with pytest.raises(RuntimeError, match="Set both"):
        create_admin.bootstrap_admin_from_env()


def test_env_admin_password_reset_is_one_time_and_revokes_tokens(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "admin-reset.db")
    monkeypatch.setenv("AGRIVISION_ADMIN_RESET_USERNAME", "admin")
    monkeypatch.setenv("AGRIVISION_ADMIN_RESET_PASSWORD", "new-secure-password")
    monkeypatch.setenv("AGRIVISION_ADMIN_RESET_TOKEN", "unique-reset-token-" * 3)
    db.init_db()
    with db.connect() as c:
        c.execute(
            "INSERT INTO users(username,password_hash,role) VALUES(?,?, 'admin')",
            ("admin", auth.hash_password("old-secure-password")),
        )

    assert create_admin.reset_admin_password_from_env() is True
    assert create_admin.reset_admin_password_from_env() is False

    with db.connect() as c:
        user = c.execute(
            "SELECT password_hash,token_version FROM users WHERE username='admin'"
        ).fetchone()
    assert auth.verify_password("new-secure-password", user["password_hash"])
    assert not auth.verify_password("old-secure-password", user["password_hash"])
    assert user["token_version"] == 1
