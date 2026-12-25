# MAX AI 2.0 — Render Edition

نسخة سحابية مطوّرة من MAX، مبنية على **FastAPI + PostgreSQL + NVIDIA API** ومهيأة للنشر على Render عبر GitHub.

## ما الذي تغير عن نسخة PHP؟
- Backend Python/FastAPI بدلاً من PHP المشترك.
- نشر تلقائي من GitHub باستخدام `render.yaml`.
- تخزين المحادثات وملفات المشاريع في PostgreSQL خارجي، وليس على قرص Render المؤقت.
- استيراد ZIP وفكّه بأمان، مع رفض المسارات الخطرة والملفات الحساسة والامتدادات غير المدعومة.
- Agents متسلسلة: Planner → Coder → Reviewer.
- Coder يعيد اقتراحات ملفات كاملة، ثم يختار المستخدم ما يطبقه.
- حفظ النسخ السابقة عند تطبيق التعديلات مع زر تراجع للملفات التي لها نسخة محفوظة.
- تصدير المشروع كاملاً ZIP بعد التعديل.
- مفتاح NVIDIA وسر الجلسة وقاعدة البيانات عبر Environment Variables.
- Health endpoint على `/health`.

## متطلبات النشر
1. حساب Render مجاني.
2. مستودع GitHub للمشروع.
3. قاعدة PostgreSQL خارجية مجانية مثل Neon.
4. مفتاح NVIDIA API.

## نشر Render
1. أنشئ قاعدة PostgreSQL في Neon من https://neon.com/ ثم انسخ **Connection string** الذي يبدأ بـ `postgresql://` ويحتوي `sslmode=require`.
2. ارفع محتويات هذا المجلد إلى مستودع GitHub جديد.
3. في Render اختر **New → Blueprint** ثم اربط مستودع GitHub.
4. سيقرأ Render ملف `render.yaml` ويطلب منك القيم السرية.
5. أدخل `DATABASE_URL` من Neon و`NVIDIA_API_KEY`.
6. أدخل `MAX_ACCESS_PASSWORD` لتعيين كلمة مرور دخول خاصة بموقعك.
7. دع `SESSION_SECRET` يتولد تلقائياً، ولا تضع مفاتيحك في GitHub.
8. اضغط Apply وانتظر اكتمال النشر. سيعطيك Render رابطاً على `onrender.com`.

## المتغيرات
- `DATABASE_URL`: رابط PostgreSQL خارجي مع SSL.
- `NVIDIA_API_KEY`: مفتاح NVIDIA API.
- `NVIDIA_BASE_URL`: افتراضياً `https://integrate.api.nvidia.com/v1`.
- `NVIDIA_MODEL`: افتراضياً `nvidia/nemotron-3.5-super-vl-120b-a12b`.
- `MAX_ACCESS_PASSWORD`: كلمة مرور الدخول الخاصة بالموقع؛ لا تتركها فارغة.
- `SESSION_SECRET`: يولده Render تلقائياً في Blueprint.
- `COOKIE_HTTPS_ONLY`: `true` على Render.

## التخزين والاستمرارية
Render Free يستخدم نظام ملفات مؤقتاً ويوقف الخدمة بعد 15 دقيقة من عدم وجود حركة، لذلك لا نخزن ملفات المستخدمين على القرص المحلي. يتم حفظ نصوص الملفات المستوردة داخل PostgreSQL الخارجي. Neon Free حالياً يوفر 1GB PostgreSQL لكل مشروع و100 CU-hour شهرياً و5GB نقل بيانات، مع إيقاف compute بعد 5 دقائق خمول؛ عند تجاوز الحدود قد تتوقف قاعدة البيانات حتى التجديد الشهري أو ترقية الخطة. راجع حدود Neon الحالية قبل الاعتماد.

## حدود واقعية
- Render Free: 512MB RAM، 750 ساعة خدمة شهرياً، توقف بعد 15 دقيقة خمول، وعودة التشغيل قد تستغرق نحو دقيقة. قد يعيد Render تشغيل الخدمة، ولا يوجد قرص دائم مجاني.
- لا يوجد تشغيل دائم أو موارد غير محدودة في الخطة المجانية.
- Agents تعمل داخل طلب ويب واحد وبالتتابع، وليست Workers مستقلة تعمل في الخلفية. المهام الطويلة قد تصطدم بمهلة HTTP أو حدود ذاكرة Render Free.
- قراءة المشاريع نصية فقط؛ الملفات الثنائية والمجلدات الثقيلة والأسرار تُستبعد. الحد الافتراضي 15MB للـ ZIP، 150 ملفاً، و2MB لكل ملف.
- نموذج NVIDIA لا يضمن توافر كل الخصائص أو نفس الحدود لكل الحسابات؛ يجب التحقق من صلاحية النموذج لمفتاحك.
- لم يتم تنفيذ نشر مباشر إلى حساب Render أو GitHub الخاص بك؛ تحتاج ربط حساباتك بنفسك.

## تشغيل محلي للتجربة
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL='postgresql://...'
export NVIDIA_API_KEY='...'
export SESSION_SECRET='replace-with-a-long-random-secret'
uvicorn main:app --reload --port 8000
```
افتح `http://127.0.0.1:8000`.

## الأمان
- لا ترفع `.env` أو مفاتيح API أو ملفات إعدادات حقيقية.
- ملفات المشاريع معزولة بحسب جلسة المتصفح.
- يتم التحقق من CSRF، وتنظيف مسارات ZIP، ومنع path traversal، وتقييد الامتدادات والأحجام.
- لا يوجد تنفيذ shell أو تشغيل للكود المرفوع. تطبيق التعديلات يتم فقط بعد اختيار المستخدم.
- الموجود حالياً كلمة مرور مشتركة للموقع؛ أضف حسابات مستخدمين وصلاحيات مستقلة ومراجعة أمنية قبل فتح الخدمة للعامة أو تخزين مشاريع حساسة.
