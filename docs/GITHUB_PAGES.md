# النسخة الثابتة المجانية على GitHub Pages

لوحة عربية + خريطة مسارات تُنشر مجاناً (مستودع عام، بلا بطاقة وبلا
أسرار) على `https://fahad0samara.github.io/Syrian-Airport-Data-Engine/`.

## كيف تعمل

- `scripts/export_static_site.py` يشغّل التطبيق داخلياً (TestClient)
  ويصدّر كل استجابة تطلبها اللوحة إلى JSON ثابت تحت `site/api/`
  (98 استجابة: كل تركيبات المطارات/التصنيفات/الاتجاهات التي تعرضها
  عناصر التحكم)، وقائمة الرحلات كاملة في `api/flights-all.json`
  لتُفلتر في المتصفح (فلاتر الشركة/التاريخ الحرة).
- `static/static-mode.js` خامل على الخادم الحي؛ في النسخة المصدّرة
  فقط يُفعَّل `STATIC_MODE` فيترجم كل `fetch('/api/...')` إلى ملف JSON
  نسبي (يعمل تحت مسار المشروع الفرعي) مع `?v=<بصمة التصدير>` ضد
  خلط كاش CDN بين HTML اليوم وJSON أمس.
- شارة أعلى اللوحة: «نسخة ثابتة تُحدَّث يومياً — البيانات حتى
  <تاريخ من manifest حالة data/daily>»، لا من وقت البناء.
- مخرجات الموقع allowlist صارمة: HTML + JS + JSON مُصدَّر فقط.
  لا قاعدة SQLite ولا `data/raw` تُنشر أبداً (حارس في الـ workflow).

## النشر اليومي

وظيفتا `build-site` و`deploy-pages` داخل workflow الاستيعاب اليومي
(`docs/workflows/daily-refresh.yml`): البناء من نفس bundle الحالة
المُتحقق منه الذي دفعه `push-state` للتو، وبشرط اكتمال publish
ونجاح الدفع — انهيار publish يبقي موقع أمس. صلاحيات مقسومة:
البناء `contents: read` بلا أسرار، والنشر `pages: write` +
`id-token: write` فقط ولا يشغّل كود مشروع. لا فرع `gh-pages`
(لا تلوث تاريخ، لا `contents: write` للنشر).
`docs/workflows/pages.yml` إعادة بناء يدوية بعد تغيير الواجهة.

## التفعيل (مرة واحدة)

1. انسخ `docs/workflows/daily-refresh.yml` فوق
   `.github/workflows/daily-refresh.yml` و`docs/workflows/pages.yml`
   إلى `.github/workflows/pages.yml` عبر محرر GitHub في المتصفح
   (تطبيق Muse بلا صلاحية workflows).
2. Settings ← Pages ← Build and deployment ← Source:
   **GitHub Actions** (ليس Deploy from a branch).
3. شغّل «Publish static site (manual rebuild)» يدوياً أو انتظر
   الاستيعاب اليومي 03:17 UTC. الرابط يظهر في Settings ← Pages.
4. تحقق: اللوحة، تبويب الخريطة، شارة «البيانات حتى».

الرجوع: إعادة تشغيل آخر تشغيل ناجح، أو تعطيل Pages من Settings.

## ما يضيع مقارنة بالخادم الحي (Docker)

| القدرة | الحي | الثابت |
|---|---|---|
| API تفاعلي /docs | كامل | غير متاح — لقطة يومية فقط |
| تصدير CSV/JSON عند الطلب | متاح | غير متاح؛ ملفات الوصف المرافق وGeoJSON للمسارات/المطارات مُصدَّرة للتنزيل من نفس اللقطة (`downloads/`) |
| فلاتر FIDS الحرة (تاريخ/شركة) | متاحة | النطاق الافتراضي × الاتجاه فقط، مدخلات مقفلة |
| Headers أمنية مخصصة (CSP…) | مضبوطة | لا يمكن ضبطها على Pages؛ HTTPS من GitHub |
| الحداثة | لحظية | يومية، معلنة بالشارة |

تشغيل محلي للتصدير: `python scripts/export_static_site.py --out site`
ثم `python -m http.server -d site`.
