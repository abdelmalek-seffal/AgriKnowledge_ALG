from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import logging
from pathlib import Path
from typing import Literal
import sqlite3
import uuid
from contextlib import asynccontextmanager
from io import BytesIO
import zipfile
import yaml
from PIL import Image, UnidentifiedImageError
from dotenv import load_dotenv

from .db import init_db, connect, event
from .ai_engine import predict
from . import training
from .create_admin import bootstrap_admin_from_env, reset_admin_password_from_env
from .auth import (
    ACCESS_TOKEN_TTL,
    CurrentUser,
    create_access_token,
    get_current_user,
    hash_password,
    require_device_token,
    require_roles,
    verify_password,
)

BASE = Path(__file__).resolve().parents[1]
load_dotenv(BASE / ".env")
UPLOADS = BASE / "uploads"
UPLOADS.mkdir(exist_ok=True)
WEB = BASE / "web"
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_UPLOAD_TOTAL_BYTES = 48 * 1024 * 1024
MAX_IMAGE_PIXELS = 30_000_000
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if bootstrap_admin_from_env():
        logging.getLogger(__name__).info("Created initial admin from bootstrap environment variables.")
    if reset_admin_password_from_env():
        logging.getLogger(__name__).info("Reset password for the configured administrator.")
    yield

app = FastAPI(title="AgriVision AI API", version="1.0.0", lifespan=lifespan)
api = APIRouter(prefix="/api", dependencies=[Depends(get_current_user)])
app.mount("/static", StaticFiles(directory=WEB), name="static")

@app.get("/")
def home():
    return FileResponse(WEB / "index.html")

@app.get("/api/health")
def health():
    return {"ok": True, "service": "AgriVision AI"}

class LoginIn(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=1, max_length=256)

class RegisterIn(BaseModel):
    username: str = Field(
        min_length=3,
        max_length=80,
        pattern=r"^(?:[A-Za-z0-9._-]+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})$",
    )
    password: str = Field(min_length=12, max_length=256)

@app.post("/api/auth/login")
def login(body: LoginIn):
    with connect() as c:
        user = c.execute(
            "SELECT id,username,password_hash,role,token_version,is_active FROM users WHERE username=?",
            (body.username.strip(),),
        ).fetchone()
    if user is None or not user["is_active"] or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(
            status_code=401,
            detail="اسم المستخدم أو كلمة المرور غير صحيحة.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token(user["id"], user["token_version"])
    return {"access_token": token, "token_type": "bearer", "expires_in": ACCESS_TOKEN_TTL}

@app.post("/api/auth/register", status_code=201)
def register(body: RegisterIn):
    username = body.username.strip()
    try:
        with connect() as c:
            cur = c.execute(
                "INSERT INTO users(username,password_hash,role) VALUES(?,?,'viewer')",
                (username, hash_password(body.password)),
            )
            user = c.execute(
                "SELECT id,username,role,is_active,created_at FROM users WHERE id=?",
                (cur.lastrowid,),
            ).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="اسم المستخدم أو البريد الإلكتروني مستخدم بالفعل.") from None
    event("إنشاء حساب", username)
    return _public_user(user)

@app.get("/api/auth/me")
def auth_me(user: CurrentUser = Depends(get_current_user)):
    return {"id": user.id, "username": user.username, "role": user.role}

@api.get("/stats")
def stats():
    with connect() as c:
        total = c.execute("SELECT COUNT(*) n FROM images").fetchone()["n"]
        labeled = c.execute("SELECT COUNT(*) n FROM images WHERE labeled=1").fetchone()["n"]
        cats = c.execute("SELECT COUNT(*) n FROM categories").fetchone()["n"]
        telemetry = c.execute("SELECT COUNT(*) n FROM telemetry").fetchone()["n"]
    return {"images": total, "labeled": labeled, "categories": cats, "telemetry": telemetry,
            "training": training.status()}

@api.get("/categories")
def get_categories():
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM categories ORDER BY name")]

class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)

@api.post("/categories", dependencies=[Depends(require_roles("annotator"))])
def add_category(body: CategoryIn):
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "اسم التصنيف لا يمكن أن يكون فارغاً.")
    try:
        with connect() as c:
            cur = c.execute("INSERT INTO categories(name) VALUES(?)", (name,))
            result = cur.lastrowid
        event("إضافة تصنيف", name)
        return {"id": result, "name": name}
    except sqlite3.IntegrityError:
        raise HTTPException(409, "التصنيف موجود أو غير صالح.")

@api.delete("/categories/{category_id}", dependencies=[Depends(require_roles("admin"))])
def delete_category(category_id: int):
    with connect() as c:
        row = c.execute("SELECT name FROM categories WHERE id=?", (category_id,)).fetchone()
        if not row:
            raise HTTPException(404, "التصنيف غير موجود.")
        used = c.execute("SELECT COUNT(*) FROM annotations WHERE category=?", (row["name"],)).fetchone()[0]
        if used:
            raise HTTPException(409, "لا يمكن حذف تصنيف مستخدم في مربعات الوسم. غيّر تصنيف المربعات أولاً.")
        c.execute("DELETE FROM categories WHERE id=?", (category_id,))
    event("حذف تصنيف", str(category_id))
    return {"ok": True}

@api.get("/images")
def get_images():
    with connect() as c:
        rows = c.execute("SELECT * FROM images ORDER BY id DESC").fetchall()
    return [{**dict(r), "url": f"/api/images/{r['id']}/file"} for r in rows]

@api.get("/images/{image_id}/file")
def get_image_file(image_id: int):
    with connect() as c:
        row = c.execute("SELECT filename,stored_name FROM images WHERE id=?", (image_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="الصورة غير موجودة.")
    path = UPLOADS / row["stored_name"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="ملف الصورة غير موجود على الخادم.")
    return FileResponse(path)

@api.post("/images", dependencies=[Depends(require_roles("annotator"))])
async def upload_images(files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "اختر صورة واحدة على الأقل.")
    if len(files) > 20:
        raise HTTPException(413, "الحد الأقصى 20 صورة في الطلب الواحد.")
    validated = []
    total_bytes = 0
    for file in files:
        original_name = Path(file.filename or "image").name[:255]
        ext = Path(original_name).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise HTTPException(415, f"امتداد الصورة غير مدعوم: {original_name}")
        content = await file.read(MAX_IMAGE_BYTES + 1)
        if not content:
            raise HTTPException(400, f"الملف فارغ: {original_name}")
        if len(content) > MAX_IMAGE_BYTES:
            raise HTTPException(413, f"حجم الصورة يتجاوز 12 ميغابايت: {original_name}")
        total_bytes += len(content)
        if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
            raise HTTPException(413, "إجمالي حجم الصور في الطلب يتجاوز 48 ميغابايت.")
        try:
            with Image.open(BytesIO(content)) as img:
                img.verify()
            with Image.open(BytesIO(content)) as img:
                width, height = img.size
                if width < 1 or height < 1 or width * height > MAX_IMAGE_PIXELS:
                    raise HTTPException(413, f"أبعاد الصورة كبيرة أو غير صالحة: {original_name}")
        except (UnidentifiedImageError, OSError, ValueError):
            raise HTTPException(415, f"محتوى الملف ليس صورة سليمة: {original_name}")
        validated.append((original_name, ext, content))

    created = []
    written_paths = []
    try:
        with connect() as c:
            for original_name, ext, content in validated:
                stored = f"{uuid.uuid4().hex}{ext}"
                dest = UPLOADS / stored
                dest.write_bytes(content)
                written_paths.append(dest)
                cur = c.execute("INSERT INTO images(filename,stored_name) VALUES(?,?)",
                                (original_name, stored))
                created.append({"id": cur.lastrowid, "filename": original_name, "stored_name": stored})
    except Exception:
        for path in written_paths:
            path.unlink(missing_ok=True)
        raise
    if created:
        event("رفع صور", f"{len(created)} صورة")
    return {"uploaded": created, "count": len(created)}

class Annotation(BaseModel):
    category: str = Field(min_length=1, max_length=80)
    condition: str = Field(default="غير معروف", max_length=40)
    notes: str = Field(default="", max_length=1000)

@api.patch("/images/{image_id}/annotation", dependencies=[Depends(require_roles("annotator"))])
def annotate(image_id: int, body: Annotation):
    category = body.category.strip()
    if not category:
        raise HTTPException(422, "اختر تصنيفاً صالحاً.")
    with connect() as c:
        exists = c.execute("SELECT 1 FROM categories WHERE name=?", (category,)).fetchone()
        if not exists:
            raise HTTPException(422, "التصنيف المحدد غير موجود. أضفه أولاً.")
        cur = c.execute("UPDATE images SET category=?,condition=?,notes=?,labeled=1 WHERE id=?",
                        (category, body.condition.strip(), body.notes.strip(), image_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "الصورة غير موجودة.")
    event("وسم صورة", f"#{image_id} → {body.category}")
    return {"ok": True}

@api.delete("/images/{image_id}", dependencies=[Depends(require_roles("admin"))])
def delete_image(image_id: int):
    with connect() as c:
        row = c.execute("SELECT stored_name FROM images WHERE id=?", (image_id,)).fetchone()
        if not row:
            raise HTTPException(404, "الصورة غير موجودة.")
        (UPLOADS / row["stored_name"]).unlink(missing_ok=True)
        c.execute("DELETE FROM images WHERE id=?", (image_id,))
    event("حذف صورة", str(image_id))
    return {"ok": True}

@api.post("/predict/{image_id}", dependencies=[Depends(require_roles("annotator"))])
def predict_image(image_id: int):
    with connect() as c:
        row = c.execute("SELECT stored_name FROM images WHERE id=?", (image_id,)).fetchone()
    if not row:
        raise HTTPException(404, "الصورة غير موجودة.")
    return predict(str(UPLOADS / row["stored_name"]))


class BoundingBoxIn(BaseModel):
    category: str = Field(min_length=1, max_length=80)
    x_center: float = Field(ge=0, le=1)
    y_center: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

class AnnotationSetIn(BaseModel):
    boxes: list[BoundingBoxIn] = Field(max_length=300)

@api.get("/images/{image_id}/boxes")
def get_boxes(image_id: int):
    with connect() as c:
        if not c.execute("SELECT 1 FROM images WHERE id=?", (image_id,)).fetchone():
            raise HTTPException(404, "الصورة غير موجودة.")
        rows = c.execute("SELECT id,category,x_center,y_center,width,height FROM annotations WHERE image_id=? ORDER BY id", (image_id,)).fetchall()
    return [dict(r) for r in rows]

@api.put("/images/{image_id}/boxes", dependencies=[Depends(require_roles("annotator"))])
def save_boxes(image_id: int, body: AnnotationSetIn):
    with connect() as c:
        if not c.execute("SELECT 1 FROM images WHERE id=?", (image_id,)).fetchone():
            raise HTTPException(404, "الصورة غير موجودة.")
        valid = {r[0] for r in c.execute("SELECT name FROM categories")}
        for box in body.boxes:
            if box.category.strip() not in valid:
                raise HTTPException(422, f"التصنيف غير موجود: {box.category}")
            if box.x_center - box.width / 2 < -1e-6 or box.x_center + box.width / 2 > 1.000001 or box.y_center - box.height / 2 < -1e-6 or box.y_center + box.height / 2 > 1.000001:
                raise HTTPException(422, "يجب أن تبقى حدود كل مربع داخل الصورة.")
        c.execute("DELETE FROM annotations WHERE image_id=?", (image_id,))
        c.executemany("INSERT INTO annotations(image_id,category,x_center,y_center,width,height) VALUES(?,?,?,?,?,?)",
                      [(image_id,b.category.strip(),b.x_center,b.y_center,b.width,b.height) for b in body.boxes])
        count = len(body.boxes)
        c.execute("UPDATE images SET labeled=? WHERE id=?", (1 if count else 0, image_id))
    event("حفظ مربعات الوسم", f"الصورة #{image_id} — {count} مربع")
    return {"ok": True, "count": count}

@api.get("/dataset/export", dependencies=[Depends(require_roles("annotator"))])
def export_dataset():
    """Export annotated images and normalized boxes as a YOLO detection dataset."""
    with connect() as c:
        rows = c.execute("""SELECT i.id,i.filename,i.stored_name,a.category,a.x_center,a.y_center,a.width,a.height
                            FROM images i JOIN annotations a ON a.image_id=i.id
                            ORDER BY i.id,a.id""").fetchall()
    if not rows:
        raise HTTPException(400, "لا توجد صور موسومة بمربعات. أضف مربعات لصورة واحدة على الأقل.")
    image_map = {}
    for row in rows:
        image_map.setdefault(row["id"], {"stored_name": row["stored_name"], "boxes": []})["boxes"].append(row)
    if len(image_map) < 2:
        raise HTTPException(400, "يلزم صورتان موسومتان على الأقل لإنشاء مجموعتي train وval دون تكرار الصورة نفسها.")
    names = sorted({r["category"] for r in rows})
    class_ids = {name: idx for idx, name in enumerate(names)}
    image_ids = sorted(image_map)
    # Deterministic split: approximately 20% validation, with at least one image in each split.
    val_count = max(1, round(len(image_ids) * 0.2))
    val_ids = set(image_ids[-val_count:])
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for image_id in image_ids:
            item = image_map[image_id]
            split = "val" if image_id in val_ids else "train"
            source = UPLOADS / item["stored_name"]
            if not source.is_file():
                raise HTTPException(500, f"ملف الصورة مفقود: {item['stored_name']}")
            ext = source.suffix.lower()
            stem = f"image_{image_id}"
            archive.write(source, f"agrivision_dataset/images/{split}/{stem}{ext}")
            label_lines = []
            for box in item["boxes"]:
                label_lines.append(f"{class_ids[box['category']]} {box['x_center']:.6f} {box['y_center']:.6f} {box['width']:.6f} {box['height']:.6f}")
            archive.writestr(f"agrivision_dataset/labels/{split}/{stem}.txt", "\n".join(label_lines) + "\n")
        config = {"train": "images/train", "val": "images/val", "names": {idx: name for name, idx in class_ids.items()}}
        archive.writestr("agrivision_dataset/data.yaml", yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
        archive.writestr("agrivision_dataset/README_AR.txt", "مجموعة YOLO منشأة من AgriVision AI. تحقق من توازن الفئات وصحة المربعات قبل التدريب.\n")
    buffer.seek(0)
    event("تصدير Dataset YOLO", f"{len(image_ids)} صورة، {len(names)} فئة")
    return StreamingResponse(buffer, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="AgriVision_YOLO_Dataset.zip"'})

class TrainingIn(BaseModel):
    data_yaml: str = Field(min_length=1, max_length=1024)
    epochs: int = Field(default=30, ge=1, le=500)
    model: str = Field(default="yolov8n.pt", min_length=1, max_length=255)

@api.post("/training/start", dependencies=[Depends(require_roles("admin"))])
def start_training(body: TrainingIn):
    data_path = Path(body.data_yaml)
    if not data_path.is_absolute():
        data_path = (BASE / data_path).resolve()
    else:
        data_path = data_path.resolve()
    try:
        data_path.relative_to(BASE.resolve())
    except ValueError:
        raise HTTPException(400, "يجب أن يكون ملف Dataset داخل مجلد المشروع.")
    ok, message = training.start(str(data_path), body.epochs, body.model)
    if not ok:
        status_code = 409 if training.status()["running"] else 422
        raise HTTPException(status_code=status_code, detail=message)
    event("بدء تدريب YOLO", str(data_path))
    return {"ok": ok, "message": message}

@api.get("/training/status")
def training_status():
    return training.status()

class Telemetry(BaseModel):
    device_id: str = Field(default="esp32-node-01", min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    temperature: float | None = Field(default=None, ge=-50, le=100)
    humidity: float | None = Field(default=None, ge=0, le=100)
    soil_moisture: float | None = Field(default=None, ge=0, le=100)
    light_level: float | None = Field(default=None, ge=0, le=200000)

def _store_telemetry(body: Telemetry) -> dict[str, int | bool | None]:
    with connect() as c:
        cur = c.execute("""INSERT INTO telemetry(device_id,temperature,humidity,soil_moisture,light_level,payload)
                           VALUES(?,?,?,?,?,?)""",
                        (body.device_id, body.temperature, body.humidity, body.soil_moisture,
                         body.light_level, body.model_dump_json()))
    return {"ok": True, "id": cur.lastrowid}

@app.post("/api/telemetry", dependencies=[Depends(require_device_token)])
def receive_telemetry(body: Telemetry):
    return _store_telemetry(body)

@api.post("/telemetry/simulate", dependencies=[Depends(require_roles("admin"))])
def simulate_telemetry():
    import random
    body = Telemetry(temperature=round(random.uniform(19,34),1),
                     humidity=round(random.uniform(35,85),1),
                     soil_moisture=round(random.uniform(15,90),1),
                     light_level=round(random.uniform(100,950),1))
    return _store_telemetry(body)

@api.get("/telemetry/latest")
def latest_telemetry():
    with connect() as c:
        rows = c.execute("SELECT * FROM telemetry ORDER BY id DESC LIMIT 20").fetchall()
    return [dict(r) for r in rows]

@api.get("/events", dependencies=[Depends(require_roles("admin"))])
def get_events():
    with connect() as c:
        rows = c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100").fetchall()
    return [dict(r) for r in rows]

class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=12, max_length=256)
    role: Literal["admin", "annotator", "viewer"] = "viewer"

class UserUpdate(BaseModel):
    role: Literal["admin", "annotator", "viewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)

def _public_user(row: sqlite3.Row) -> dict[str, int | str | bool]:
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }

@api.get("/users", dependencies=[Depends(require_roles("admin"))])
def list_users():
    with connect() as c:
        rows = c.execute(
            "SELECT id,username,role,is_active,created_at FROM users ORDER BY username"
        ).fetchall()
    return [_public_user(row) for row in rows]

@api.post("/users", status_code=201, dependencies=[Depends(require_roles("admin"))])
def create_user(body: UserCreate):
    username = body.username.strip()
    try:
        with connect() as c:
            cur = c.execute(
                "INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                (username, hash_password(body.password), body.role),
            )
            row = c.execute(
                "SELECT id,username,role,is_active,created_at FROM users WHERE id=?",
                (cur.lastrowid,),
            ).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="اسم المستخدم مستخدم بالفعل.") from None
    event("إضافة مستخدم", username)
    return _public_user(row)

@api.patch("/users/{user_id}", dependencies=[Depends(require_roles("admin"))])
def update_user(user_id: int, body: UserUpdate, current_user: CurrentUser = Depends(get_current_user)):
    if not any(getattr(body, field) is not None for field in body.model_fields_set):
        raise HTTPException(status_code=422, detail="أرسل حقلاً واحداً على الأقل للتعديل.")
    with connect() as c:
        row = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="المستخدم غير موجود.")
        role = body.role if body.role is not None else row["role"]
        is_active = body.is_active if body.is_active is not None else bool(row["is_active"])
        if user_id == current_user.id and not is_active:
            raise HTTPException(status_code=409, detail="لا يمكنك تعطيل حسابك الحالي.")
        if row["role"] == "admin" and row["is_active"] and (role != "admin" or not is_active):
            admins = c.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1"
            ).fetchone()[0]
            if admins <= 1:
                raise HTTPException(status_code=409, detail="يجب الاحتفاظ بمسؤول نشط واحد على الأقل.")
        password_hash = hash_password(body.password) if body.password is not None else row["password_hash"]
        c.execute(
            "UPDATE users SET role=?,is_active=?,password_hash=?,token_version=token_version+1 WHERE id=?",
            (role, int(is_active), password_hash, user_id),
        )
        updated = c.execute(
            "SELECT id,username,role,is_active,created_at FROM users WHERE id=?",
            (user_id,),
        ).fetchone()
    event("تعديل مستخدم", f"#{user_id}")
    return _public_user(updated)

@api.get("/models")
def list_models():
    models_dir = BASE / "models"
    available = [
        {"name": path.name, "size_bytes": path.stat().st_size}
        for path in sorted(models_dir.glob("*.pt"))
        if path.is_file()
    ]
    return {"models": available}

app.include_router(api)
