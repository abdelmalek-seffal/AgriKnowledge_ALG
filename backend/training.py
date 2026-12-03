import threading, re
from pathlib import Path
import yaml

BASE = Path(__file__).resolve().parents[1]
YOLO_IMAGE_EXTENSIONS = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
_state = {"running": False, "status": "idle", "message": "لم يبدأ التدريب", "return_code": None}
_lock = threading.Lock()

def status():
    with _lock:
        return dict(_state)

def _run(data_yaml: str, epochs: int, model_name: str):
    with _lock:
        _state.update(running=True, status="running", message="بدأ تدريب YOLO", return_code=None)
    try:
        from ultralytics import YOLO
        model = YOLO(model_name)
        model.train(data=data_yaml, epochs=epochs, imgsz=640, project=str(BASE/"runs"/"detect"), name="agrivision")
        with _lock:
            _state.update(running=False, status="completed", message="اكتمل التدريب. راجع مجلد runs/detect.", return_code=0)
    except Exception as exc:
        with _lock:
            _state.update(running=False, status="failed", message=str(exc), return_code=1)

def start(data_yaml: str, epochs: int, model_name: str = "yolov8n.pt"):
    yaml_path = Path(data_yaml).resolve()
    try:
        yaml_path.relative_to(BASE.resolve())
    except ValueError:
        return False, "ملف Dataset يجب أن يكون داخل مجلد المشروع."
    if not yaml_path.is_file():
        return False, "ملف data.yaml غير موجود."
    try:
        config = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or not all(k in config for k in ("train", "val", "names")):
            return False, "ملف data.yaml يجب أن يحتوي train وval وnames."
        if not isinstance(config["names"], (dict, list)) or not config["names"]:
            return False, "قائمة أسماء الفئات في data.yaml غير صالحة."
        dataset_root = Path(config.get("path", yaml_path.parent))
        if not dataset_root.is_absolute():
            dataset_root = (yaml_path.parent / dataset_root).resolve()
        for key in ("train", "val"):
            value = config[key]
            paths = value if isinstance(value, list) else [value]
            if not paths or not all(isinstance(v, str) and v.strip() for v in paths):
                return False, f"قيمة {key} في data.yaml غير صالحة."
            for value in paths:
                target = Path(value)
                if not target.is_absolute():
                    target = (dataset_root / target).resolve()
                try:
                    target.relative_to(BASE.resolve())
                except ValueError:
                    return False, "مسارات بيانات التدريب يجب أن تكون داخل مجلد المشروع."
                if not target.exists():
                    return False, f"مسار البيانات غير موجود: {target}"
                if target.is_dir() and not any(
                    image.is_file() and image.suffix.lower() in YOLO_IMAGE_EXTENSIONS
                    for image in target.rglob("*")
                ):
                    return False, (
                        f"مجلد {key} لا يحتوي ملفات صور بامتدادات مدعومة: {target}. "
                        "أضف صوراً ووسوم YOLO أو اختر "
                        "datasets/plant_disease_plantdoc/data.yaml."
                    )
    except (OSError, yaml.YAMLError) as exc:
        return False, f"تعذر قراءة data.yaml: {exc}"

    # Accept common pretrained YOLO weight names or a local weights file under models/ only.
    if not re.fullmatch(r"yolo(?:v\d+)?[nslmx](?:-seg)?\.pt", model_name):
        model_path = Path(model_name)
        if not model_path.is_absolute():
            model_path = (BASE / "models" / model_path).resolve()
        try:
            model_path.relative_to((BASE / "models").resolve())
        except ValueError:
            return False, "ملف النموذج المحلي يجب أن يكون داخل مجلد models."
        if not model_path.is_file() or model_path.suffix.lower() != ".pt":
            return False, "ملف أوزان النموذج غير موجود أو امتداده غير مدعوم."
        model_name = str(model_path)

    try:
        import ultralytics  # noqa: F401
    except ImportError:
        return False, "مكتبة ultralytics غير مثبتة. نفّذ: pip install -r requirements-ai.txt"

    with _lock:
        if _state["running"]:
            return False, "هناك تدريب جارٍ بالفعل."
        _state.update(running=True, status="starting", message="يجري تجهيز مهمة التدريب", return_code=None)
    thread = threading.Thread(target=_run, args=(str(yaml_path), epochs, model_name), daemon=True)
    thread.start()
    return True, "تم إطلاق مهمة التدريب بعد التحقق من ملف البيانات."
