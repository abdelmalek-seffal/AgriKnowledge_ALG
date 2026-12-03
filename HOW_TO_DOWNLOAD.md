# كيفية تنزيل وتشغيل AgriKnowledge

## تنزيل نسخة ZIP

1. افتح مستودع المشروع: <https://github.com/abdelmalek-seffal/AgriKnowledge_ALG>
2. اضغط **Code** ثم **Download ZIP**.
3. فك ضغط الملف في مجلد تملكه، مثل `C:\Projects\AgriKnowledge_ALG`.
4. ثبّت Python 3.10 أو أحدث على Windows.
5. افتح مجلد المشروع وانقر مرتين على `run.bat`.

ينشئ `run.bat` بيئة Python افتراضية ويثبت الاعتماديات عند أول تشغيل، ثم يفتح التطبيق في المتصفح على <http://127.0.0.1:5000>. يلزم اتصال بالإنترنت عند التثبيت الأول.

## تنزيل باستخدام Git

ثبّت Git، ثم افتح PowerShell واكتب:

```powershell
git clone https://github.com/abdelmalek-seffal/AgriKnowledge_ALG.git
cd AgriKnowledge_ALG
.\run.bat
```

## استخدام النسخة المنشورة

يمكن فتح التطبيق مباشرةً دون تنزيله من <https://agriknowledge-alg.onrender.com>. قد يستغرق أول تحميل بعد فترة خمول بعض الوقت لأن الخدمة على الخطة المجانية.

## ملاحظات

- لتشغيل النسخة المحلية، استخدم `run.bat` ولا تفتح `templates/index.html` مباشرة.
- قاعدة البيانات المحلية محفوظة داخل مجلد `data`.
- قاعدة البيانات في الاستضافة المجانية مؤقتة؛ قد تضيع النباتات التي أُضيفت عند إعادة تشغيل الخدمة أو نشر تحديث.
- يتيح التطبيق إنشاء حسابات مستخدمين من صفحة التسجيل، بينما يُنشأ حساب الإدارة من الطرفية بأمر `.\.venv\Scripts\flask.exe --app app create-admin` كما هو موضح في `README_AR.md`. لا توجد كلمة مرور افتراضية داخل المشروع.
