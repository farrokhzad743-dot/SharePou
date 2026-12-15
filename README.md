<div align="center">

<img src="readme-banner.svg" alt="SharePou" width="100%">

<a href="https://sharepou.pouone.ir/SharePou-windows-x64.exe"><img src="readme-windows.svg" alt="دانلود برای ویندوز" width="92%"></a>
<a href="https://sharepou.pouone.ir/SharePou-android.apk"><img src="readme-android.svg" alt="دانلود برای اندروید" width="92%"></a>
<a href="README.en.md"><img src="readme-english.svg" alt="English guide" width="92%"></a>

سایت: [sharepou.pouone.ir](https://sharepou.pouone.ir)

[![release](https://img.shields.io/github/v/release/farrokhzad743-dot/SharePou?color=0019b1&label=release)](https://github.com/farrokhzad743-dot/SharePou/releases/latest)
[![downloads](https://img.shields.io/github/downloads/farrokhzad743-dot/SharePou/total?color=12a461&label=downloads)](https://github.com/farrokhzad743-dot/SharePou/releases)
[![build](https://img.shields.io/github/actions/workflow/status/farrokhzad743-dot/SharePou/windows.yml?label=windows)](https://github.com/farrokhzad743-dot/SharePou/actions)
[![build](https://img.shields.io/github/actions/workflow/status/farrokhzad743-dot/SharePou/android.yml?label=android)](https://github.com/farrokhzad743-dot/SharePou/actions)

</div>

<div dir="rtl">

## SharePou چیست؟

فایل و متن را بین موبایل اندروید و ویندوز، روی شبکهٔ خودتان بفرستید؛ بدون اینترنت، بدون حساب کاربری، بدون سرور.

## ویژگی‌ها

- **سریع و مستقیم:** روی Wi-Fi (یا هات‌اسپات کامپیوتر) و با سرعت شبکهٔ خودتان.
- **یک‌بار جفت‌سازی:** QR را یک بار اسکن کنید؛ بعد از آن موبایل خودش کامپیوتر را پیدا می‌کند، حتی اگر IP عوض شود.
- **فایل و متن:** لینک و یادداشت هم می‌فرستید؛ از هر برنامهٔ اندروید «اشتراک‌گذاری ← SharePou» کار می‌کند.
- **پیش‌نمایش عکس، نوار پیشرفت، سرعت و لغو**، پوشهٔ دریافت قابل تغییر، اجرا همراه ویندوز.
- **بروزرسانی با یک دکمه:** نسخهٔ جدید که بیاید، نوار سبز «بروزرسانی» می‌بینید؛ تأیید کنید تا خودش نصب شود.
- **امن:** رمز ۶ رقمی برای جفت‌سازی، کلید اختصاصی برای هر گوشی (قابل حذف)، تأیید checksum در بروزرسانی.

## نصب

1. فایل ویندوز را دانلود و اجرا کنید (اگر SmartScreen هشدار داد: *More info ← Run anyway*؛ در فایروال «Private networks» را مجاز کنید).
2. APK را روی گوشی نصب کنید (اجازهٔ نصب از منبع ناشناس).
3. در ویندوز QR نمایش داده می‌شود؛ در برنامهٔ موبایل «اسکن» را بزنید یا «پیدا کردن خودکار».

## ساختار ریپو (مسطح)

| فایل | کار |
|---|---|
| `sharepou.py` | برنامهٔ ویندوز + سرور + رابط وب |
| `MainActivity.java` | برنامهٔ اندروید |
| `AndroidManifest.xml`، `build.gradle`، `settings.gradle`، `gradle.properties`، `sharepou.jks` | بیلد اندروید |
| `index.html`، `logo.*`، `CNAME`، `readme-*.svg` | سایت و ظاهر README |
| `.github/workflows/` | بیلد و انتشار خودکار |

## انتشار خودکار

با هر push روی شاخهٔ اصلی: بیلد ویندوز و اندروید ← شمارهٔ نسخه `1.0.<تعداد کامیت>` ← انتشار در Releases (`v1.0.N` با changelog خودکار از کامیت‌ها) ← انتشار روی سایت ← نمایش دکمهٔ بروزرسانی در برنامه‌های نصب‌شده. شاخهٔ `latest` یک انتشار «غلتان» برای خود برنامه‌هاست.
فعال‌سازی یک‌باره: Settings ← Pages ← Source: **GitHub Actions**.

## اجرا از سورس

`pip install qrcode pystray Pillow` سپس `python sharepou.py` (با `--headless` فقط سرور).

## امنیت

- جفت‌سازی با رمز ۶ رقمی (قفل بعد از ۵ تلاش اشتباه در دقیقه)؛ هر گوشی توکن اختصاصی دارد (روی کامپیوتر هش ذخیره می‌شود).
- فقط خود کامپیوتر فایل‌ها/تنظیمات/بروزرسانی را مدیریت می‌کند؛ گوشی فقط ارسال، دریافت و متن.
- محافظت در برابر path traversal، DNS rebinding و CSRF؛ آپلود به‌صورت موقت و بعد rename.
- بروزرسانی: آدرس‌های ثابت داخل برنامه، تأیید اندازه و SHA-256، و در اندروید تطابق امضا.

## مجوز

رایگان برای استفادهٔ شخصی و کاری؛ تغییر نام یا فروش مجدد بدون اجازه مجاز نیست. «همان‌طور که هست» ارائه می‌شود.

</div>
