# SharePou

انتقال فایل بین موبایل و ویندوز، روی شبکهٔ خودتان؛ بدون اینترنت و بدون حساب کاربری.
Send files between phone and Windows over your own network. No internet, no account.

**Download / دانلود:** https://sharepou.pouone.ir

## ساختار (مسطح)

| فایل | کار |
|---|---|
| `sharepou.py` | برنامهٔ ویندوز + سرور انتقال + صفحهٔ وب (همه در یک فایل) |
| `MainActivity.java` | برنامهٔ اندروید (یک فایل) |
| `AndroidManifest.xml`, `build.gradle`, `settings.gradle`, `gradle.properties`, `sharepou.jks` | بیلد اندروید |
| `index.html`, `logo.svg`, `logo.png`, `CNAME` | سایت |
| `.github/workflows/` | `windows.yml`، `android.yml`، `site.yml` (جدا از هم) |

## Build
Push to GitHub. `windows.yml` builds `SharePou-windows-x64.exe`, `android.yml` builds `SharePou-android.apk`; both go to the `latest` release, and `site.yml` publishes them on the site.
Enable once: Settings → Pages → Source: **GitHub Actions**.

Run locally: `pip install qrcode pystray Pillow` then `python sharepou.py` (`--headless` for server only).

## Security
- Per-session 6-digit PIN (in the QR), lockout after 5 wrong tries/min, "New PIN" revokes all sessions.
- Only the PC itself can manage files/PIN; phones can only upload to the inbox and download shared files.
- Path traversal, DNS-rebinding (Host check) and CSRF (custom header) guarded; uploads are written to a temp part file and renamed only when complete.
