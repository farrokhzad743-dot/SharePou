<div align="center">

<img src="readme-banner.svg" alt="SharePou" width="100%">

<a href="https://sharepou.pouone.ir/SharePou-windows-x64.exe"><img src="readme-windows.svg" alt="Download for Windows" width="92%"></a>
<a href="https://sharepou.pouone.ir/SharePou-android.apk"><img src="readme-android.svg" alt="Download for Android" width="92%"></a>
<a href="README.md"><img src="readme-persian.svg" alt="راهنمای فارسی" width="92%"></a>

Website: [sharepou.pouone.ir](https://sharepou.pouone.ir)

[![release](https://img.shields.io/github/v/release/farrokhzad743-dot/SharePou?color=0019b1&label=release)](https://github.com/farrokhzad743-dot/SharePou/releases/latest)
[![downloads](https://img.shields.io/github/downloads/farrokhzad743-dot/SharePou/total?color=12a461&label=downloads)](https://github.com/farrokhzad743-dot/SharePou/releases)

</div>

## What is SharePou?

Send files and text between an Android phone and a Windows PC over your own network. No internet, no account, no server.

## Features

- **Fast and direct:** over Wi-Fi (or the PC's hotspot), at your network's speed.
- **Pair once:** scan the QR one time; afterwards the phone finds the PC by itself, even if its IP changes.
- **Files and text:** send links and notes too; "Share -> SharePou" works from any Android app.
- Image previews, progress with speed and cancel, custom receive folder, start with Windows.
- **One-tap updates:** when a new version is out, a green "Update" bar appears; confirm and it installs itself.
- **Safe:** 6-digit PIN to pair, a private key per phone (revocable), checksum-verified updates.

## Install

1. Download and run the Windows file (SmartScreen: *More info -> Run anyway*; allow "Private networks" in the firewall).
2. Install the APK on your phone (allow installs from unknown sources).
3. Windows shows a QR code; tap "Scan" in the phone app, or "Find my PC automatically".

## Automatic releases

Every push to the main branch builds Windows and Android, stamps version `1.0.<commit count>`, publishes a Release (`v1.0.N`, changelog generated from commits), updates the website, and makes installed apps show the Update button. The `latest` tag is a rolling release used by the apps themselves.
One-time setup: Settings -> Pages -> Source: **GitHub Actions**.

## Run from source

`pip install qrcode pystray Pillow`, then `python sharepou.py` (`--headless` for the server only).

## Security

- Pairing PIN with lockout (5 wrong tries/min); each phone gets its own token (stored hashed on the PC).
- Only the PC manages files, settings and updates; phones can only upload, download and send text.
- Guards against path traversal, DNS rebinding and CSRF; uploads are written to a temp file and renamed when complete.
- Updates: hard-coded URLs, size and SHA-256 verified, and Android enforces the same signature.

## License

Free for personal and work use; renaming or reselling without permission is not allowed. Provided "as is".
