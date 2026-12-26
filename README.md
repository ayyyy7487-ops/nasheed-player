# مشغل الأناشيد والصوتيات المحلي (Nasheed Player)

مشروع متكامل لتشغيل وتنظيم الأناشيد والصوتيات **محلياً بالكامل بدون إنترنت** (بدون Flutter)، يتضمن نسختين:
1. **نسخة ويندوز (`windows_app`)**: Python + PySide6 + yt-dlp + mutagen.
2. **نسخة أندرويد (`android_app`)**: Capacitor + HTML/CSS/JS + Android Native (مع دعم `Share Intent` و `MediaSession API` لشاشة القفل).

## تحميل ملف APK الجاهز (تلقائياً عبر GitHub Actions)
عند رفع هذا المستودع إلى GitHub، يعمل ملف [.github/workflows/build-apk.yml](.github/workflows/build-apk.yml) تلقائياً في السحابة باستخدام **JDK 17 (Temurin)** و **Android SDK** لبناء ملف `app-debug.apk` ونشره في مكانين:
- تبويب **Releases** ← اختر الإصدار `latest-apk` وحمّل `app-debug.apk`.
- تبويب **Actions** ← اختر آخر تشغيل ← قِسم **Artifacts** (`NasheedPlayer-debug-apk`).

## تشغيل نسخة ويندوز محلياً
```powershell
cd windows_app
.\venv\Scripts\python.exe main.py
```

## ملاحظة الخصوصية
جميع الملفات الصوتية، صور الأغلفة، الكلمات (`TXT`/`LRC`)، وقوائم التشغيل تُحفظ محلياً على جهاز المستخدم فقط.
