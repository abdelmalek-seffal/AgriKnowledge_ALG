# توثيق API — AgriVision AI

## المصادقة

- `GET /api/health` و`POST /api/auth/login` و`POST /api/auth/register` متاحة دون رمز.
- أرسل `Authorization: Bearer <access_token>` إلى مسارات `/api` المحمية؛ استثناءً من ذلك، يستخدم `POST /api/telemetry` مفتاح الجهاز الموضح أدناه.
- الرمز صالح 12 ساعة، ويُلغى عند تعطيل الحساب أو تغيير دوره/كلمة مروره.
- أول حساب مسؤول يُنشأ تفاعلياً باستخدام `python -m backend.create_admin`.
- الأدوار: `viewer` للقراءة، `annotator` لإدارة الصور والوسوم والتصنيفات والتصدير، و`admin` لإدارة المستخدمين والتدريب والحذف وسجل العمليات.
- استقبال الجهاز `POST /api/telemetry` يستخدم `X-Device-Token: <AGRIVISION_DEVICE_TOKEN>` بدلاً من رمز المستخدم. عيّن مفتاحاً عشوائياً لا يقل عن 32 محرفاً في `.env`.

## المصادقة وإدارة الحسابات

| الطريقة | المسار | الصلاحية |
|---|---|---|
| `POST` | `/api/auth/login` | عام |
| `POST` | `/api/auth/register` | عام؛ ينشئ حساب viewer |
| `GET` | `/api/auth/me` | مستخدم مسجل |
| `GET` | `/api/users` | مسؤول |
| `POST` | `/api/users` | مسؤول |
| `PATCH` | `/api/users/{id}` | مسؤول |

تسجيل الدخول:
```json
{"username":"admin","password":"كلمة المرور"}
```

إنشاء حساب عام (اسم مستخدم أو بريد إلكتروني، دور `viewer`، كلمة المرور 12 محرفاً على الأقل؛ لا يوجد تحقق بالبريد):
```json
{"username":"new_user","password":"كلمة مرور طويلة"}
```

إنشاء مستخدم:
```json
{"username":"annotator1","password":"كلمة مرور من 12 محرفاً على الأقل","role":"annotator"}
```

الأدوار المدعومة: `admin`, `annotator`, `viewer`. لا يمكن تعطيل آخر مسؤول نشط. لا تُعاد تجزئات كلمات المرور في API.

## الصور والتصنيفات والوسوم

| الطريقة | المسار | الصلاحية |
|---|---|---|
| `GET` | `/api/stats` | مستخدم مسجل |
| `GET` | `/api/categories` | مستخدم مسجل |
| `POST` | `/api/categories` | annotator أو admin |
| `DELETE` | `/api/categories/{id}` | مسؤول |
| `GET` | `/api/images` | مستخدم مسجل |
| `POST` | `/api/images` | annotator أو admin |
| `GET` | `/api/images/{id}/file` | مستخدم مسجل |
| `PATCH` | `/api/images/{id}/annotation` | annotator أو admin |
| `DELETE` | `/api/images/{id}` | مسؤول |
| `GET` | `/api/images/{id}/boxes` | مستخدم مسجل |
| `PUT` | `/api/images/{id}/boxes` | annotator أو admin |
| `GET` | `/api/dataset/export` | annotator أو admin |

رفع الصور عبر `multipart/form-data` باستخدام الحقل المتكرر `files`. الحد 20 صورة، و12 MiB لكل صورة، و48 MiB لإجمالي الطلب، مع التحقق من محتوى الصورة والأبعاد. ملفات الصور تُقرأ عبر API مصادق عليه ولا تُعرض من مسار ثابت عام.

صيغة صندوق YOLO:
```json
{"boxes":[{"category":"نباتات","x_center":0.5,"y_center":0.5,"width":0.4,"height":0.3}]}
```

## الذكاء الاصطناعي ومجموعات البيانات

| الطريقة | المسار | الصلاحية |
|---|---|---|
| `POST` | `/api/predict/{id}` | annotator أو admin |
| `GET` | `/api/models` | مستخدم مسجل |
| `POST` | `/api/training/start` | مسؤول |
| `GET` | `/api/training/status` | مستخدم مسجل |

`/api/models` يعرض أسماء وأحجام ملفات `.pt` المحلية فقط؛ لا يعني وجود الملف وحده أنه نموذج صالح أو مدرب، ولا يسجل إصداراً نشطاً. يلزم نموذج `models/best.pt` صالح للاستدلال. نموذج الكشف الحالي مدرّب على 30 حقبة PlantDoc؛ أفضل وزن للتدريب المستأنف محفوظ في `runs/detect/plantdoc-30-continuation/weights/best.pt` ولم يُفعّل افتراضياً لأن تقييمه على الاختبار كان أقل قليلاً من النموذج الحالي. نتيجة الكشف هي درجة النموذج وليست احتمال تشخيص طبي أو زراعي موثوق. النموذج لا يشخّص نقص المغذيات ولا يؤكد خلو النبات من المرض. القالب المحلي `datasets/plant-disease/` منفصل ولا يتضمن صوراً أو Labels فعلية.

استجابة الكشف الناجحة تتضمن `detections` و`notice`؛ لكل كشف معرّف الفئة واسمها ودرجة الكشف وإحداثيات الصندوق بالبكسل. عند عدم وجود كشف، لا يعني ذلك أن النبات سليم.

بدء التدريب:
```json
{"data_yaml":"datasets/plant_disease_plantdoc/data.yaml","epochs":30,"model":"yolov8n.pt"}
```

## الحساسات وسجل العمليات

| الطريقة | المسار | الصلاحية |
|---|---|---|
| `POST` | `/api/telemetry` | مفتاح الجهاز في `X-Device-Token` |
| `POST` | `/api/telemetry/simulate` | مسؤول |
| `GET` | `/api/telemetry/latest` | مستخدم مسجل |
| `GET` | `/api/events` | مسؤول |

مثال قراءة:
```json
{
  "device_id":"esp32-node-01",
  "temperature":27.4,
  "humidity":61.2,
  "soil_moisture":48.0,
  "light_level":620
}
```

## الأخطاء والتوثيق التفاعلي

تستخدم الاستجابات رموز HTTP المناسبة؛ منها `401` لغياب/عدم صلاحية الرمز، و`403` لعدم كفاية الدور، و`409` للتعارض، و`422` لمدخل غير صالح، و`503` عند غياب إعداد مفتاح المصادقة أو الجهاز. تعرض FastAPI مواصفات OpenAPI وواجهة Swagger على `/docs` محلياً.

## مخطط قاعدة البيانات والترحيلات

تُطبق ترحيلات SQLite تلقائياً عند بدء Backend، وتُسجل الإصدارات في `schema_migrations`. الترحيل الأول يحافظ على الجداول الأساسية الحالية، والثاني يضيف أساس سجل إصدارات Dataset والنماذج ومهام التدريب والتنبؤات والعناصر المعرفية والأجهزة والإعدادات. لا تُحذف بيانات الصور أو الحسابات أو القراءات الموجودة. خذ نسخة احتياطية من `data/agrivision.db` قبل ترقية نسخة المشروع.
