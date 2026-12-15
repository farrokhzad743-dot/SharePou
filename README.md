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

## Build and automatic updates
Push to GitHub. `windows.yml` and `android.yml` build the exe/apk, stamp the version `1.0.<run number>`, and publish the file plus `windows.json` / `android.json` (version, sha256, size, notes) to the `latest` release. `site.yml` then copies all of them onto the site.

Users never open GitHub: the apps read `<site>/windows.json` / `android.json` (GitHub release as a fallback mirror). When a newer version exists a green bar appears with an **Update** button; after confirming, the app downloads the file, checks size + SHA-256, and installs it itself (Windows: swaps the exe and restarts; Android: system installer, signature must match, so keep `sharepou.jks` unchanged).
Download URLs are hard-coded in the apps; the JSON only supplies version/sha256/size/notes.

Enable once: Settings -> Pages -> Source: **GitHub Actions** (+ DNS CNAME `sharepou` -> `farrokhzad743-dot.github.io`, custom domain `sharepou.pouone.ir`).
Android: the first time, the phone asks to "allow installing unknown apps" for SharePou.

Run locally: `pip install qrcode pystray Pillow` then `python sharepou.py` (`--headless` for server only).

## Security
- Pairing: 6-digit PIN (in the QR), lockout after 5 wrong tries/min. Each phone then gets its own random token (stored hashed on the PC); remove a phone in the Windows app, or "New PIN" for a fresh code.
- Only the PC itself can manage files/settings/updates; phones can only upload to the inbox, send text and download shared files.
- Path traversal, DNS-rebinding (Host check) and CSRF (custom header) guarded; uploads are written to a temp part file and renamed only when complete.
- Updates: HTTPS source, hard-coded URLs, size + SHA-256 verified before install; Android also enforces same-signature.
