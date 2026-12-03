import logging
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
MODEL_PATH = BASE / "models" / "best.pt"
MODEL_NOTICE = (
    "هذا النموذج مدرّب على PlantDoc لاكتشاف فئات أوراق وأمراض مرئية فقط؛ "
    "لا يشخّص نقص العناصر الغذائية ولا يؤكد سلامة النبات."
)
_model = None
_model_mtime_ns = None
_model_lock = threading.Lock()
_logger = logging.getLogger(__name__)


def _get_model():
    global _model, _model_mtime_ns
    modified = MODEL_PATH.stat().st_mtime_ns
    if _model is None or modified != _model_mtime_ns:
        from ultralytics import YOLO

        _model = YOLO(str(MODEL_PATH))
        _model_mtime_ns = modified
    return _model


def predict(image_path: str):
    if not MODEL_PATH.is_file():
        return {
            "available": False,
            "message": "لا يوجد نموذج best.pt. أضف نموذجاً مدرباً إلى مجلد models.",
        }

    image = Path(image_path)
    if not image.is_file():
        return {"available": False, "message": "ملف الصورة غير موجود."}

    try:
        with _model_lock:
            model = _get_model()
            results = model(str(image), verbose=False)
            output = []
            for result in results:
                names = result.names
                for box in result.boxes:
                    class_id = int(box.cls[0])
                    output.append(
                        {
                            "class_id": class_id,
                            "class_name": names.get(class_id, str(class_id)),
                            "confidence": round(float(box.conf[0]), 4),
                            "xyxy": [round(float(value), 2) for value in box.xyxy[0].tolist()],
                        }
                    )
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        _logger.exception("YOLO inference failed for %s", image)
        return {"available": False, "message": f"تعذر تشغيل النموذج: {exc}"}

    return {"available": True, "detections": output, "notice": MODEL_NOTICE}
