#!/usr/bin/env python3
"""SharePou - Windows side. One file: transfer server + web UI + tray icon + self-update.

Run it: a window opens with a QR code. Scan it with the SharePou Android app (or any phone
browser) and send files and text both ways, on your own network.
Received files:  Downloads/SharePou/Received   (changeable in Settings)
"""
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1.0.0"  # CI rewrites this line for every build
PORT = 8765
SITE = "https://sharepou.pouone.ir"
MIRROR = "https://github.com/farrokhzad743-dot/SharePou/releases/download/latest"
WIN_FILE = "SharePou-windows-x64.exe"
FROZEN = bool(getattr(sys, "frozen", False))

for _n in ("stdout", "stderr"):  # --windowed exe: no console, so streams are None
    if getattr(sys, _n) is None:
        setattr(sys, _n, open(os.devnull, "w"))

BASE = Path(os.environ.get("SHAREPOU_DIR") or (Path.home() / "Downloads" / "SharePou"))
SHARE = BASE / "Sharing"
INBOX = BASE / "Received"
CONF_DIR = Path(os.environ.get("SHAREPOU_CONF") or
                (Path(os.environ.get("APPDATA") or (Path.home() / ".config")) / "SharePou"))
CONF = CONF_DIR / "config.json"
CONF_DATA = {}

LOCK = threading.Lock()
PIN = {"v": ""}
FAILS = []
SEEN = {}      # device hash -> last request time (online detection)
TEXTS = []     # shared text snippets, memory only
RUN = {"port": PORT, "tray": None}
UPD = {"state": "idle", "latest": "", "notes": "", "size": 0, "sha": "", "pct": 0, "msg": "", "checked": 0}
THUMBS = {}
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
EXEC_EXT = {".exe", ".bat", ".cmd", ".msi", ".scr", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".jar", ".lnk",
            ".com", ".pif", ".hta", ".reg", ".wsf", ".apk"}
KINDS = {
    "image": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".3gp", ".wmv"},
    "audio": {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".opus"},
    "doc": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv", ".rtf", ".odt"},
    "zip": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "app": {".apk", ".exe", ".msi"},
}
THUMB_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}

LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1536 1536"><rect width="1536" '
            'height="1536" rx="160" fill="#0019b1"/><g fill="#fff"><path d="M550 1350V586A354 354 0 0 1 '
            '1258 586A354 354 0 0 1 858 939V735A156 156 0 1 0 748 586V1350Z"/><path d="M283 888A466 466 '
            '0 0 1 550 972H562V1350H550A267 267 0 0 0 283 1085Z"/></g></svg>')


# ---------------------------------------------------------------- config / devices
def res(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


def init():
    """Load settings and make sure the folders exist."""
    global INBOX
    try:
        d = json.loads(CONF.read_text("utf-8"))
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    if not isinstance(d.get("devices"), dict):
        d["devices"] = {}
    if not re.fullmatch(r"[0-9a-f]{16}", str(d.get("id", ""))):
        d["id"] = secrets.token_hex(8)
    CONF_DATA.clear()
    CONF_DATA.update(d)
    custom = CONF_DATA.get("inbox")
    INBOX = Path(custom) if custom else BASE / "Received"
    try:
        INBOX.mkdir(parents=True, exist_ok=True)
    except OSError:
        INBOX = BASE / "Received"
        CONF_DATA.pop("inbox", None)
        INBOX.mkdir(parents=True, exist_ok=True)
    SHARE.mkdir(parents=True, exist_ok=True)
    save_conf()


def save_conf():
    try:
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONF.with_name(CONF.name + ".tmp")
        tmp.write_text(json.dumps(CONF_DATA, ensure_ascii=False), "utf-8")
        os.replace(tmp, CONF)
    except OSError:
        pass


def hash_tok(t):
    return hashlib.sha256(t.encode()).hexdigest()


def dev_name(n):
    n = re.sub(r"[\x00-\x1f<>]", "", str(n or "")).strip()[:40]
    return n or "Device"


def ua_name(ua):
    ua = ua or ""
    m = re.search(r"Android[^;)]*;\s*([^;)]+)", ua)
    if m:
        return m.group(1).strip()
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows PC"),
                      ("Macintosh", "Mac"), ("Linux", "Linux")):
        if key in ua:
            return name
    return "Browser"


def add_device(name, ip):
    tok = secrets.token_urlsafe(24)
    with LOCK:
        devs = CONF_DATA["devices"]
        while len(devs) >= 30:  # forget the least recently used
            devs.pop(min(devs, key=lambda k: devs[k].get("last", 0)))
        now = time.time()
        devs[hash_tok(tok)] = {"name": dev_name(name), "ip": ip, "added": now, "last": now}
        save_conf()
    return tok


def device_for(tok):
    if not tok or len(tok) > 100:
        return None
    h = hash_tok(tok)
    d = CONF_DATA.get("devices", {}).get(h)
    return (h, d) if d else None


def touch_device(h, ip):
    now = time.time()
    SEEN[h] = now
    d = CONF_DATA["devices"].get(h)
    if d and (now - d.get("last", 0) > 120 or d.get("ip") != ip):
        with LOCK:
            d["last"], d["ip"] = now, ip
            save_conf()


def new_pin():
    with LOCK:
        PIN["v"] = "%06d" % secrets.randbelow(10 ** 6)


def check_pin(p):
    """True = right, False = wrong, None = locked (5 wrong tries per minute)."""
    now = time.time()
    with LOCK:
        FAILS[:] = [t for t in FAILS if now - t < 60]
        if len(FAILS) >= 5:
            return None
        if p and hmac.compare_digest(str(p), PIN["v"]):
            return True
        FAILS.append(now)
        return False


def is_loopback(addr):
    try:
        return ipaddress.ip_address(addr.split("%")[0]).is_loopback
    except ValueError:
        return False


# ---------------------------------------------------------------- files
def local_ips():
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the main interface
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for ai in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(ai[4][0])
    except OSError:
        pass
    out = []
    for ip in ips:
        if ip not in out and not ip.startswith(("127.", "169.254.", "0.")):
            out.append(ip)
    private = [i for i in out if ipaddress.ip_address(i).is_private]
    return private + [i for i in out if i not in private]


def clean_name(n):
    n = n.replace("\\", "/").split("/")[-1]
    n = re.sub(r'[<>:"|?*\x00-\x1f]', "_", n).strip().rstrip(". ")
    if not n:
        n = "file"
    if n.split(".")[0].upper() in RESERVED or n.startswith(".sp-"):
        n = "_" + n
    if len(n) > 150:
        root, ext = os.path.splitext(n)
        n = root[:150 - len(ext)] + ext
    return n


def unique(folder, name):
    p = folder / name
    if not p.exists():
        return p
    root, ext = os.path.splitext(name)
    i = 1
    while (folder / f"{root} ({i}){ext}").exists():
        i += 1
    return folder / f"{root} ({i}){ext}"


def safe_join(folder, name):
    if not name or name in (".", "..") or any(c in name for c in '/\\:\x00') or name.startswith(".sp-"):
        return None
    return folder / name


def kind_of(name):
    ext = os.path.splitext(name)[1].lower()
    for k, exts in KINDS.items():
        if ext in exts:
            return k
    return "file"


def list_dir(folder, limit=200):
    items = []
    try:
        for e in os.scandir(folder):
            if e.is_file() and not e.name.startswith(".sp-"):
                st = e.stat()
                items.append({"name": e.name, "size": st.st_size, "time": int(st.st_mtime),
                              "kind": kind_of(e.name), "thumb": os.path.splitext(e.name)[1].lower() in THUMB_EXT})
    except OSError:
        pass
    items.sort(key=lambda i: i["time"], reverse=True)
    return items[:limit]


def make_thumb(path):
    try:
        st = path.stat()
        if st.st_size > 40_000_000:
            return None
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key in THUMBS:
            return THUMBS[key]
        from PIL import Image, ImageOps
        im = Image.open(path)
        im = ImageOps.exif_transpose(im)
        im.thumbnail((200, 200))
        if im.mode != "RGB":
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=72)
        data = buf.getvalue()
        if len(THUMBS) > 300:
            THUMBS.clear()
        THUMBS[key] = data
        return data
    except Exception:
        return None


def qr_data(text):
    try:
        import qrcode
        q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0, box_size=1)
        q.add_data(text)
        q.make(fit=True)
        m = q.get_matrix()
    except Exception:
        return None
    d = []
    for y, row in enumerate(m):
        x = 0
        while x < len(row):
            if row[x]:
                s = x
                while x < len(row) and row[x]:
                    x += 1
                d.append(f"M{s} {y}h{x - s}v1h-{x - s}z")
            else:
                x += 1
    return {"n": len(m), "d": "".join(d)}


def open_path(folder=None, reveal=None, file=None):
    try:
        if file is not None:
            if os.name == "nt":
                os.startfile(str(file))  # noqa
            else:
                subprocess.Popen(["xdg-open", str(file)])
            return
        if reveal is not None:
            if os.name == "nt":
                subprocess.Popen(f'explorer /select,"{reveal}"')
                return
            folder = reveal.parent
        if os.name == "nt":
            os.startfile(str(folder))  # noqa
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass


def open_ui(url):
    """Open the page as an app-like window (Edge/Chrome --app), else the default browser."""
    if os.name == "nt":
        bases = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
        for b in filter(None, bases):
            for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                exe = Path(b) / rel
                if exe.exists():
                    try:
                        subprocess.Popen([str(exe), "--app=" + url, "--window-size=1100,780"])
                        return
                    except OSError:
                        pass
    webbrowser.open(url)


def alert(msg):
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "SharePou", 0x10)
        else:
            print(msg, file=sys.stderr)
    except Exception:
        pass


def notify(msg, title="SharePou"):
    try:
        if RUN.get("tray"):
            RUN["tray"].notify(msg, title)
    except Exception:
        pass


def quit_app():
    t = RUN.get("tray")
    try:
        if t:
            t.stop()
    except Exception:
        pass
    os._exit(0)


# ---------------------------------------------------------------- start with Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def get_autostart():
    if os.name != "nt" or not FROZEN:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "SharePou")
        return True
    except FileNotFoundError:
        return False
    except Exception:
        return None


def set_autostart(on):
    if os.name != "nt" or not FROZEN:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "SharePou", 0, winreg.REG_SZ, '"%s" --tray' % sys.executable)
            else:
                try:
                    winreg.DeleteValue(k, "SharePou")
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- self-update
def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


def http_get(url, timeout=8, maxbytes=65536):
    req = urllib.request.Request(url, headers={"User-Agent": "SharePou/" + VERSION, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(maxbytes)


def check_update():
    """Ask the site (then the GitHub mirror) for windows.json. Never applies anything."""
    with LOCK:
        if UPD["state"] in ("downloading", "restarting"):
            return
    err = "offline"
    for base in (SITE, MIRROR):
        try:
            j = json.loads(http_get(base + "/windows.json").decode("utf-8"))
            ver, sha, size = str(j["version"]), str(j["sha256"]).lower(), int(j["size"])
            if not re.fullmatch(r"[0-9a-f]{64}", sha) or not (0 < size < 400_000_000):
                raise ValueError("bad manifest")
            newer = vtuple(ver) > vtuple(VERSION)
            with LOCK:
                UPD.update(state="available" if newer else "idle", latest=ver, sha=sha, size=size,
                           notes=str(j.get("notes", ""))[:600], checked=int(time.time()),
                           msg="" if newer else "latest")
            return
        except Exception as e:
            err = str(e)[:120] or "offline"
    with LOCK:
        UPD.update(checked=int(time.time()), msg="error:" + err if UPD["state"] == "idle" else UPD["msg"])


def update_loop():
    time.sleep(6)
    while True:
        try:
            check_update()
        except Exception:
            pass
        time.sleep(6 * 3600)


def download_to(url, dest, sha, size):
    h = hashlib.sha256()
    got = 0
    req = urllib.request.Request(url, headers={"User-Agent": "SharePou/" + VERSION})
    with urllib.request.urlopen(req, timeout=20) as r, open(dest, "wb") as f:
        while True:
            b = r.read(256 * 1024)
            if not b:
                break
            f.write(b)
            h.update(b)
            got += len(b)
            if got > size + 1024:
                raise ValueError("file is larger than announced")
            UPD["pct"] = min(99, int(got * 100 / size))
    if got != size or h.hexdigest() != sha:
        raise ValueError("downloaded file is damaged")


def restart_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def update_worker():
    exe = Path(sys.executable)
    new = exe.with_name(exe.name + ".new")
    old = exe.with_name(exe.name + ".old")
    try:
        if not FROZEN:
            raise RuntimeError("only the installed app can update itself")
        with LOCK:
            UPD.update(state="downloading", pct=0, msg="")
        last = "offline"
        for base in (SITE, MIRROR):
            try:
                download_to(f"{base}/{WIN_FILE}", new, UPD["sha"], UPD["size"])
                last = ""
                break
            except Exception as e:
                last = str(e)[:150] or "offline"
                try:
                    new.unlink()
                except OSError:
                    pass
        if last:
            raise RuntimeError(last)
        # A running exe can be renamed but not overwritten: move it aside, drop the new one in its place.
        try:
            old.unlink()
        except OSError:
            pass
        os.replace(exe, old)
        try:
            os.replace(new, exe)
        except OSError:
            os.replace(old, exe)
            raise
        with LOCK:
            UPD.update(state="restarting", pct=100)
        subprocess.Popen([str(exe), "--updated", "--tray"], env=restart_env(), close_fds=True,
                         creationflags=(0x00000008 | 0x00000200) if os.name == "nt" else 0)
        time.sleep(1.2)  # let the page see "restarting"
        quit_app()
    except Exception as e:
        try:
            new.unlink()
        except OSError:
            pass
        with LOCK:
            UPD.update(state="error", msg=str(e)[:200] or "failed", pct=0)


def update_view():
    with LOCK:
        d = {k: UPD[k] for k in ("state", "latest", "notes", "size", "pct", "msg", "checked")}
    d["canApply"] = FROZEN
    d["current"] = VERSION
    return d


PAGE = r'''<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<title>SharePou</title><link rel="icon" href="/logo.svg">
<style>
:root{--bg:#f2f4ff;--bg2:#dfe5ff;--card:#fff;--ink:#0b1030;--mut:#626b96;--line:#e2e7fb;--soft:#f5f7ff;--pri:#0019b1;--pri2:#3a56ff;--on:#fff;--ok:#12a461;--warn:#d98200;--bad:#d9363e;--sh:0 10px 30px rgba(0,25,177,.08)}
:root[data-theme=dark]{--bg:#050820;--bg2:#0b1342;--card:#0d1338;--ink:#edf0ff;--mut:#9aa4da;--line:#1b2559;--soft:#111946;--pri:#5b75ff;--pri2:#7b8fff;--sh:0 10px 30px rgba(0,0,0,.4)}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html{scroll-behavior:smooth}
body{margin:0;min-height:100vh;color:var(--ink);background:radial-gradient(1100px 520px at 85% -10%,var(--bg2),transparent 70%),var(--bg);
 font:15px/1.65 "Segoe UI","Vazirmatn",Tahoma,system-ui,sans-serif;padding-bottom:84px}
.w{max-width:1120px;margin:0 auto;padding:14px 16px}
.i{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
.i.s{width:16px;height:16px}.i.l{width:30px;height:30px}
button{font:inherit;color:inherit;cursor:pointer;border:0;background:none}
button:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid var(--pri2);outline-offset:2px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:10px 18px;border-radius:12px;font-weight:600;
 background:linear-gradient(135deg,var(--pri),var(--pri2));color:var(--on);transition:transform .12s,box-shadow .2s;box-shadow:0 6px 16px rgba(0,25,177,.25)}
.btn:hover{transform:translateY(-1px)}.btn:active{transform:none}
.btn.g{background:var(--soft);color:var(--ink);box-shadow:none;border:1px solid var(--line)}
.btn.danger{background:var(--bad);box-shadow:none}
.btn.sm{padding:6px 12px;font-size:13px;border-radius:10px}
.btn[disabled]{opacity:.5;pointer-events:none}
.ib{width:38px;height:38px;border-radius:12px;display:inline-flex;align-items:center;justify-content:center;color:var(--mut);transition:background .15s,color .15s}
.ib:hover{background:var(--soft);color:var(--ink)}.ib.sm{width:32px;height:32px;border-radius:10px}.ib.bad:hover{color:var(--bad)}
.mut{color:var(--mut)}small,.small{font-size:13px;color:var(--mut)}
header.top{display:flex;align-items:center;gap:10px;padding:6px 0 14px}
.brand{display:flex;align-items:center;gap:10px;font-size:20px;font-weight:800;letter-spacing:.2px}
.brand img{width:38px;height:38px;border-radius:11px;box-shadow:0 4px 12px rgba(0,25,177,.3)}
.sp{flex:1}
.pill{white-space:nowrap;max-width:46vw;overflow:hidden;text-overflow:ellipsis;display:inline-flex;align-items:center;gap:8px;padding:5px 12px;border-radius:99px;background:var(--card);border:1px solid var(--line);font-size:13px;box-shadow:var(--sh)}
.dot{width:9px;height:9px;border-radius:50%;background:var(--mut)}
.pill.ok .dot{background:var(--ok);box-shadow:0 0 0 4px rgba(18,164,97,.18)}.pill.warn .dot{background:var(--warn)}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:18px;box-shadow:var(--sh);margin-bottom:16px}
.card h2,.card h3{margin:0 0 12px;font-size:16px;display:flex;align-items:center;gap:8px}
.grid{display:grid;gap:0 18px;grid-template-columns:1fr;align-items:start}
@media(min-width:900px){.grid{grid-template-columns:370px 1fr}}
.hero{background:linear-gradient(150deg,#0019b1 0%,#2a45f5 62%,#5b75ff 100%);color:#fff;border:0;position:relative;overflow:hidden}
.hero::after{content:"";position:absolute;inset:auto -60px -80px auto;width:220px;height:220px;border-radius:50%;background:rgba(255,255,255,.09)}
.hero h2{color:#fff}
.qrbox{width:212px;height:212px;margin:6px auto 12px;background:#fff;border-radius:18px;padding:10px;box-shadow:0 12px 30px rgba(0,0,0,.25);position:relative;z-index:1}
.qrbox svg{width:100%;height:100%;display:block}
.pinrow{display:flex;align-items:center;justify-content:center;gap:10px;position:relative;z-index:1}
.pinrow b{font-size:30px;letter-spacing:7px;direction:ltr;font-variant-numeric:tabular-nums}
.pinrow button{color:#fff;opacity:.85}.pinrow button:hover{background:rgba(255,255,255,.15)}
.chip{display:inline-block;margin:3px 3px 0;padding:2px 11px;border-radius:99px;border:1px solid rgba(255,255,255,.4);cursor:pointer;direction:ltr;font-size:12.5px}
.chip.on{background:#fff;color:#0019b1;border-color:#fff}
.hero .small,.hero small{color:rgba(255,255,255,.82)}
.steps{margin:14px 0 6px;padding:0;list-style:none;display:grid;gap:7px;position:relative;z-index:1}
.steps li{display:flex;gap:10px;align-items:center;font-size:14px}
.steps b{width:24px;height:24px;border-radius:50%;background:rgba(255,255,255,.2);display:inline-flex;align-items:center;justify-content:center;font-size:12px;flex:none}
.center{text-align:center}
.dev{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid var(--line)}
.dev:first-of-type{border-top:0}
.dev .ic{width:38px;height:38px;border-radius:12px;background:var(--soft);display:flex;align-items:center;justify-content:center;color:var(--pri)}
.dev .t{flex:1;min-width:0}.dev .t b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dev .on{color:var(--ok)}
.drop{border:2px dashed var(--line);border-radius:18px;padding:26px 16px;text-align:center;background:var(--soft);transition:border-color .2s,background .2s}
.drop.on{border-color:var(--pri2);background:var(--bg2)}
.drop .big{width:58px;height:58px;border-radius:18px;margin:0 auto 10px;display:flex;align-items:center;justify-content:center;color:#fff;background:linear-gradient(135deg,var(--pri),var(--pri2));box-shadow:0 8px 20px rgba(0,25,177,.3)}
.up{padding:10px 0;border-top:1px solid var(--line)}
.up:first-child{margin-top:12px}
.upt{display:flex;align-items:center;gap:8px}.upt .n{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar{height:7px;background:var(--line);border-radius:6px;overflow:hidden;margin:5px 0}
.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--pri),var(--pri2));border-radius:6px;transition:width .25s}
.up.ok .bar i{background:var(--ok)}.up.bad .bar i{background:var(--bad)}
.up .s{font-size:12.5px;color:var(--mut)}
.seg{display:inline-flex;background:var(--soft);border:1px solid var(--line);border-radius:12px;padding:3px;margin-bottom:10px}
.seg button{padding:5px 14px;border-radius:9px;font-size:13.5px;color:var(--mut)}
.seg button.on{background:var(--card);color:var(--ink);font-weight:600;box-shadow:0 2px 8px rgba(0,25,177,.1)}
.row{display:flex;align-items:center;gap:8px}.row.wrap{flex-wrap:wrap}
.file{display:flex;align-items:center;gap:12px;padding:9px 0;border-top:1px solid var(--line)}
.file:first-child{border-top:0}
.fi{width:46px;height:46px;border-radius:13px;flex:none;position:relative;overflow:hidden;display:flex;align-items:center;justify-content:center;
 color:#fff;font-weight:800;font-size:11px;letter-spacing:.3px}
.fi img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.k-image{background:#7c3aed}.k-video{background:#db2777}.k-audio{background:#ea580c}.k-doc{background:#2563eb}.k-zip{background:#ca8a04}.k-app{background:#16a34a}.k-file{background:#64748b}
.file .t{flex:1;min-width:0}.file .t b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.empty{text-align:center;padding:26px 8px;color:var(--mut)}
.empty .i{width:38px;height:38px;opacity:.45;margin-bottom:6px}
textarea.tx{width:100%;min-height:74px;resize:vertical;border-radius:14px;border:1px solid var(--line);background:var(--soft);color:var(--ink);padding:10px 12px;font:inherit}
.txt{padding:10px 12px;border-radius:14px;background:var(--soft);border:1px solid var(--line);margin-top:9px}
.txt p{margin:0 0 6px;white-space:pre-wrap;overflow-wrap:anywhere}
input.t{width:100%;font:inherit;padding:10px 12px;border-radius:12px;border:1px solid var(--line);background:var(--soft);color:var(--ink)}
input.pin{max-width:230px;text-align:center;letter-spacing:6px;font-size:22px;direction:ltr}
.updbar{display:flex;align-items:center;gap:12px;padding:11px 14px;border-radius:16px;margin-bottom:14px;color:#fff;
 background:linear-gradient(120deg,#0b8f55,#12a461 60%,#35c98a);box-shadow:var(--sh)}
.updbar .t{flex:1;min-width:0}.updbar .bar{background:rgba(255,255,255,.3);margin:6px 0 0}.updbar .bar i{background:#fff}
.updbar .btn{background:#fff;color:#0b7a49;box-shadow:none}
.lostbar{display:flex;align-items:center;gap:10px;padding:10px 14px;border-radius:14px;margin-bottom:14px;background:var(--warn);color:#fff}
.lostbar .t{flex:1}
.tabs{display:none;position:fixed;inset:auto 0 0 0;padding:8px 12px calc(8px + env(safe-area-inset-bottom));background:var(--card);border-top:1px solid var(--line);z-index:20;gap:6px}
.tabs button{flex:1;display:flex;flex-direction:column;align-items:center;gap:2px;padding:6px 0;border-radius:12px;font-size:12px;color:var(--mut)}
.tabs button.on{color:var(--pri);background:var(--soft);font-weight:700}
@media(max-width:899px){
 .tabs{display:flex}
 section[data-tab]{display:none}
 body[data-tab=send] section[data-tab=send],body[data-tab=files] section[data-tab=files],body[data-tab=text] section[data-tab=text]{display:block}
}
@media(min-width:900px){body{padding-bottom:20px}}
#toasts{position:fixed;inset:auto 0 90px 0;display:flex;flex-direction:column;align-items:center;gap:8px;z-index:60;pointer-events:none}
.toast{pointer-events:auto;max-width:90vw;padding:10px 16px;border-radius:14px;background:var(--ink);color:var(--bg);box-shadow:0 10px 30px rgba(0,0,0,.3);animation:up .25s}
.toast.bad{background:var(--bad);color:#fff}
@keyframes up{from{transform:translateY(10px);opacity:0}}
dialog{border:1px solid var(--line);border-radius:22px;background:var(--card);color:var(--ink);padding:20px;width:min(480px,calc(100% - 28px));font:inherit;box-shadow:0 30px 80px rgba(0,0,0,.4)}
dialog::backdrop{background:rgba(5,8,30,.6);backdrop-filter:blur(3px)}
dialog h3{margin:0 0 8px;font-size:18px}
dialog .acts{display:flex;gap:8px;justify-content:flex-end;margin-top:16px}
.sec{padding:12px 0;border-top:1px solid var(--line)}.sec:first-of-type{border-top:0}
.sec h4{margin:0 0 8px;font-size:14px;color:var(--mut);font-weight:600}
.sw{position:relative;width:44px;height:26px;border-radius:99px;background:var(--line);transition:background .2s;flex:none}
.sw::after{content:"";position:absolute;top:3px;inset-inline-start:3px;width:20px;height:20px;border-radius:50%;background:#fff;transition:inset-inline-start .2s;box-shadow:0 2px 6px rgba(0,0,0,.3)}
.sw.on{background:var(--ok)}.sw.on::after{inset-inline-start:21px}
#dropov{position:fixed;inset:0;z-index:70;display:none;align-items:center;justify-content:center;background:rgba(0,25,177,.82);color:#fff;font-size:24px;font-weight:700}
#restart{position:fixed;inset:0;z-index:80;display:none;flex-direction:column;gap:14px;align-items:center;justify-content:center;background:var(--bg);font-size:18px}
.spin{width:44px;height:44px;border-radius:50%;border:4px solid var(--line);border-top-color:var(--pri);animation:sp 1s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
a{color:var(--pri)}[hidden]{display:none!important}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body data-tab="send">
<svg width="0" height="0" style="position:absolute"><defs>
<symbol id="i-upload" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M17 8l-5-5-5 5"/><path d="M12 3v12"/></symbol>
<symbol id="i-download" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/></symbol>
<symbol id="i-trash" viewBox="0 0 24 24"><path d="M3 6h18"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></symbol>
<symbol id="i-folder" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></symbol>
<symbol id="i-copy" viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></symbol>
<symbol id="i-x" viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></symbol>
<symbol id="i-check" viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></symbol>
<symbol id="i-phone" viewBox="0 0 24 24"><rect x="6" y="2" width="12" height="20" rx="3"/><path d="M12 18h.01"/></symbol>
<symbol id="i-pc" viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/></symbol>
<symbol id="i-sliders" viewBox="0 0 24 24"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/></symbol>
<symbol id="i-moon" viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></symbol>
<symbol id="i-send" viewBox="0 0 24 24"><path d="M22 2L11 13"/><path d="M22 2l-7 20-4-9-9-4z"/></symbol>
<symbol id="i-ext" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6M10 14L21 3"/></symbol>
<symbol id="i-refresh" viewBox="0 0 24 24"><path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.5 9a9 9 0 0 1 14.9-3.4L23 10M1 14l4.6 4.4A9 9 0 0 0 20.5 15"/></symbol>
<symbol id="i-power" viewBox="0 0 24 24"><path d="M18.4 6.6a9 9 0 1 1-12.8 0"/><path d="M12 2v10"/></symbol>
<symbol id="i-msg" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></symbol>
<symbol id="i-up" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M16 12l-4-4-4 4M12 16V8"/></symbol>
<symbol id="i-file" viewBox="0 0 24 24"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M13 2v7h7"/></symbol>
</defs></svg>

<div id="toasts"></div>
<div id="dropov"></div>
<div id="restart"><div class="spin"></div><div id="restxt"></div></div>

<div class="w">
<header class="top">
 <div class="brand"><img src="/logo.svg" alt=""><span>SharePou</span></div>
 <span class="pill" id="pill"><i class="dot"></i><span id="pilltxt"></span></span>
 <span class="sp"></span>
 <button class="ib" id="lang" aria-label="language"></button>
 <button class="ib" id="theme" aria-label="theme"><svg class="i"><use href="#i-moon"/></svg></button>
 <button class="ib" id="gear" aria-label="settings"><svg class="i"><use href="#i-sliders"/></svg></button>
</header>

<div id="updbar" class="updbar" hidden>
 <svg class="i l"><use href="#i-up"/></svg>
 <div class="t"><b id="updtxt"></b><div class="bar" id="updbarw" hidden><i id="updprog"></i></div></div>
 <button class="btn sm" id="updbtn"></button>
</div>
<div id="lostbar" class="lostbar" hidden><span class="t" id="losttxt"></span><button class="btn sm g" id="lostbtn"></button></div>

<section id="pinv" class="card center" hidden style="max-width:420px;margin:30px auto">
 <h2 style="justify-content:center" data-i="pinTitle"></h2><p class="mut" data-i="pinHint"></p>
 <p><input id="pin" class="t pin" inputmode="numeric" maxlength="6" autocomplete="off"></p>
 <p><button class="btn" id="pinb" data-i="connect"></button></p><p style="color:var(--bad)" id="pine"></p>
</section>

<main id="main" class="grid" hidden>
 <div>
  <section id="connect" class="card hero" hidden>
   <h2><svg class="i"><use href="#i-phone"/></svg><span data-i="scanTitle"></span></h2>
   <div class="qrbox"><svg id="qrs" viewBox="0 0 10 10" shape-rendering="crispEdges"></svg></div>
   <div class="pinrow"><span data-i="pin"></span><b id="pinv2"></b><button class="ib sm" id="rst"><svg class="i s"><use href="#i-refresh"/></svg></button></div>
   <div class="center" id="chips"></div><div class="center"><small id="url"></small></div>
   <ol class="steps"><li><b>1</b><span data-i="step1"></span></li><li><b>2</b><span data-i="step2"></span></li><li><b>3</b><span data-i="step3"></span></li></ol>
   <p class="small" data-i="scanHint" style="margin:8px 0 0"></p>
   <p class="small" style="margin:6px 0 0"><span data-i="getApp"></span>: <a style="color:#fff" href="https://sharepou.pouone.ir" target="_blank" rel="noopener">sharepou.pouone.ir</a></p>
  </section>
  <section id="devcard" class="card" hidden><h3><svg class="i"><use href="#i-phone"/></svg><span data-i="devices"></span></h3><div id="devs"></div></section>
  <section id="panel-text" class="card" data-tab="text">
   <h3><svg class="i"><use href="#i-msg"/></svg><span data-i="text"></span></h3>
   <textarea id="tx" class="tx" data-ph="textHint"></textarea>
   <div class="row" style="justify-content:flex-end;margin-top:8px"><button class="btn sm" id="txsend"><svg class="i s"><use href="#i-send"/></svg><span data-i="send"></span></button></div>
   <div id="texts"></div>
  </section>
 </div>
 <div>
  <section id="panel-send" class="card" data-tab="send">
   <h3><svg class="i"><use href="#i-upload"/></svg><span id="sendT"></span></h3>
   <div class="drop" id="drop"><div class="big"><svg class="i l"><use href="#i-upload"/></svg></div>
    <button class="btn" id="pick"><span data-i="choose"></span></button>
    <p class="small" id="dh" data-i="dropHint" style="margin:10px 0 0"></p></div>
   <input type="file" id="fi" multiple hidden>
   <div id="ups"></div>
  </section>
  <section id="panel-files" class="card" data-tab="files">
   <h3><svg class="i"><use href="#i-file"/></svg><span data-i="files"></span></h3>
   <div class="row wrap" style="justify-content:space-between"><div class="seg" id="seg" hidden>
     <button data-v="inbox" data-i="received"></button><button data-v="share" data-i="shared"></button></div>
    <span id="fileacts" class="row"></span></div>
   <div id="list"></div>
  </section>
 </div>
</main>
</div>

<nav class="tabs" id="tabs">
 <button data-t="send"><svg class="i"><use href="#i-upload"/></svg><span data-i="tabSend"></span></button>
 <button data-t="files"><svg class="i"><use href="#i-file"/></svg><span data-i="tabFiles"></span></button>
 <button data-t="text"><svg class="i"><use href="#i-msg"/></svg><span data-i="tabText"></span></button>
</nav>

<dialog id="dlg"><h3 id="dlgT"></h3><div id="dlgP" class="mut" style="white-space:pre-wrap"></div>
 <div class="acts"><button class="btn g" id="dlgNo"></button><button class="btn" id="dlgYes"></button></div></dialog>

<dialog id="settings">
 <h3><svg class="i"><use href="#i-sliders"/></svg> <span data-i="settings"></span></h3>
 <div class="sec" id="s-folder" hidden><h4 data-i="recvFolder"></h4>
  <input class="t" id="folder" dir="ltr" spellcheck="false">
  <div class="row" style="margin-top:8px"><button class="btn sm" id="folderSave" data-i="save"></button>
   <button class="btn sm g" id="folderOpen"><svg class="i s"><use href="#i-folder"/></svg><span data-i="openFolder"></span></button></div></div>
 <div class="sec" id="s-auto" hidden><div class="row"><span style="flex:1" data-i="autostart"></span><button class="sw" id="autosw" role="switch"></button></div></div>
 <div class="sec"><h4 data-i="about"></h4>
  <div class="row wrap"><span style="flex:1"><b>SharePou</b> <span class="mut" id="verTxt"></span><br><small id="updState"></small></span>
   <button class="btn sm g" id="chk"><svg class="i s"><use href="#i-refresh"/></svg><span data-i="checkUpd"></span></button></div></div>
 <div class="sec" id="s-app" hidden><button class="btn sm g" id="disc"><span data-i="disconnect"></span></button></div>
 <div class="sec" id="s-quit" hidden><button class="btn sm danger" id="quit"><svg class="i s"><use href="#i-power"/></svg><span data-i="quit"></span></button></div>
 <div class="acts"><button class="btn g" id="setClose" data-i="close"></button></div>
</dialog>

<script>
const T={en:{waiting:"Waiting for a device",devN:"{n} connected",connectedTo:"Connected to {name}",reconnecting:"Reconnecting…",
pinTitle:"Enter the PIN",pinHint:"Shown on the PC screen",connect:"Connect",wrong:"Wrong PIN",locked:"Too many tries. Wait a minute.",
scanTitle:"Connect your phone",step1:"Open SharePou on your phone",step2:"Scan this code",step3:"Send files and text both ways",
scanHint:"Phone and PC must be on the same Wi-Fi, or the phone on this PC's hotspot. If it can't connect, allow SharePou in Windows Firewall (private networks).",
getApp:"Get the Android app",pin:"PIN",devices:"Devices",online:"online",lastSeen:"last seen",removeDev:"Remove",
toPhone:"Send to phone",toPC:"Send to PC",choose:"Choose files",dropHint:"or drop files here",dropNow:"Drop files to send",
files:"Files",shared:"Shared with phone",fromPC:"From PC",received:"Received",none:"Nothing here yet",download:"Download",downloadAll:"Download all",
open:"Open",show:"Show in folder",remove:"Remove",clear:"Remove all",confirmDel:"Delete this file from the PC?",
text:"Text and links",textHint:"Paste a link or a note to send…",send:"Send",copy:"Copy",copied:"Copied",openLink:"Open",noTexts:"No texts yet",
done:"Done",failed:"Failed",cancel:"Cancel",retry:"Retry",cancelled:"Cancelled",eta:"{s} left",rx:"Received: {name}",justNow:"just now",
settings:"Settings",recvFolder:"Receive folder",save:"Save",folderBad:"This folder can't be used",saved:"Saved",openFolder:"Open folder",autostart:"Start with Windows",
about:"About",checkUpd:"Check for updates",checking:"Checking…",upToDate:"You have the latest version",updErr:"Couldn't check (offline?)",
updAvail:"Version {v} is ready",updBtn:"Update",updTitle:"Update SharePou",updText:"Version {v} ({size}) will be downloaded and installed. SharePou closes for a few seconds and opens again.",
updNotes:"What's new",later:"Later",updating:"Downloading the update…",restarting:"Restarting SharePou…",updFail:"Update failed: {m}",updManual:"Download",
quit:"Quit SharePou",quitAsk:"Quit SharePou? Phones can't connect while it is closed.",close:"Close",disconnect:"Disconnect from this PC",
tabSend:"Send",tabFiles:"Files",tabText:"Text",lost:"Connection to the PC lost",findPc:"Find my PC",yes:"Yes",unpairAsk:"Remove this device?"},
fa:{waiting:"در انتظار دستگاه",devN:"{n} دستگاه متصل",connectedTo:"متصل به {name}",reconnecting:"در حال اتصال مجدد…",
pinTitle:"رمز را وارد کنید",pinHint:"روی صفحهٔ کامپیوتر نمایش داده شده است",connect:"اتصال",wrong:"رمز اشتباه است",locked:"تلاش زیاد؛ یک دقیقه صبر کنید.",
scanTitle:"اتصال موبایل",step1:"برنامهٔ SharePou را روی موبایل باز کنید",step2:"این کد را اسکن کنید",step3:"فایل و متن را در دو جهت بفرستید",
scanHint:"موبایل و کامپیوتر باید به یک Wi-Fi وصل باشند، یا موبایل به هات‌اسپات همین کامپیوتر. اگر وصل نشد، در فایروال ویندوز اجازهٔ SharePou را بدهید (شبکه‌های خصوصی).",
getApp:"دریافت برنامهٔ اندروید",pin:"رمز",devices:"دستگاه‌ها",online:"آنلاین",lastSeen:"آخرین اتصال",removeDev:"حذف",
toPhone:"ارسال به موبایل",toPC:"ارسال به کامپیوتر",choose:"انتخاب فایل",dropHint:"یا فایل‌ها را اینجا رها کنید",dropNow:"برای ارسال، فایل‌ها را رها کنید",
files:"فایل‌ها",shared:"اشتراکی برای موبایل",fromPC:"از کامپیوتر",received:"دریافتی‌ها",none:"هنوز چیزی نیست",download:"دانلود",downloadAll:"دانلود همه",
open:"باز کردن",show:"نمایش در پوشه",remove:"حذف",clear:"حذف همه",confirmDel:"این فایل از کامپیوتر پاک شود؟",
text:"متن و لینک",textHint:"یک لینک یا یادداشت بنویسید یا بچسبانید…",send:"ارسال",copy:"کپی",copied:"کپی شد",openLink:"باز کردن",noTexts:"هنوز متنی نیست",
done:"انجام شد",failed:"ناموفق",cancel:"لغو",retry:"تلاش دوباره",cancelled:"لغو شد",eta:"{s} مانده",rx:"دریافت شد: {name}",justNow:"همین الان",
settings:"تنظیمات",recvFolder:"پوشهٔ دریافت",save:"ذخیره",folderBad:"این پوشه قابل استفاده نیست",saved:"ذخیره شد",openFolder:"باز کردن پوشه",autostart:"اجرا همراه ویندوز",
about:"دربارهٔ برنامه",checkUpd:"بررسی بروزرسانی",checking:"در حال بررسی…",upToDate:"آخرین نسخه را دارید",updErr:"بررسی نشد (آفلاین؟)",
updAvail:"نسخهٔ {v} آماده است",updBtn:"بروزرسانی",updTitle:"بروزرسانی SharePou",updText:"نسخهٔ {v} ({size}) دانلود و نصب می‌شود. SharePou چند ثانیه بسته می‌شود و دوباره باز می‌شود.",
updNotes:"چه چیزی جدید است",later:"بعداً",updating:"در حال دانلود بروزرسانی…",restarting:"SharePou در حال راه‌اندازی مجدد است…",updFail:"بروزرسانی ناموفق بود: {m}",updManual:"دانلود",
quit:"خروج از SharePou",quitAsk:"از SharePou خارج شوید؟ تا زمانی که بسته است، موبایل‌ها نمی‌توانند وصل شوند.",close:"بستن",disconnect:"قطع اتصال از این کامپیوتر",
tabSend:"ارسال",tabFiles:"فایل‌ها",tabText:"متن",lost:"ارتباط با کامپیوتر قطع شد",findPc:"پیدا کردن کامپیوتر",yes:"بله",unpairAsk:"این دستگاه حذف شود؟"}};
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const UA=navigator.userAgent,APP=/SharePouApp/.test(UA);
let L="fa",Th="",S=null,last="",fails=0,fview="",offline=false,updating=false,oldV="",dlgRes=null;
try{L=localStorage.getItem("sp-lang")||"fa";Th=localStorage.getItem("sp-theme")||""}catch(e){}
if(!Th)Th=/SharePouDark/.test(UA)?"dark":(matchMedia("(prefers-color-scheme:dark)").matches?"dark":"light");
const loc=()=>L==="fa"?"fa-IR":"en";
const t=(k,v)=>{let s=(T[L]&&T[L][k])||T.en[k]||k;if(v)for(const x in v)s=s.replace("{"+x+"}",v[x]);return s};
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const nf=(n,d)=>new Intl.NumberFormat(loc(),{maximumFractionDigits:d==null?1:d}).format(n);
const fmt=n=>n<1024?nf(n,0)+" B":n<1048576?nf(n/1024,0)+" KB":n<1073741824?nf(n/1048576)+" MB":nf(n/1073741824,2)+" GB";
function rel(ts){const d=Math.max(0,Date.now()/1000-ts);if(d<45)return t("justNow");
 const r=new Intl.RelativeTimeFormat(loc(),{numeric:"auto"});
 if(d<3600)return r.format(-Math.round(d/60),"minute");if(d<86400)return r.format(-Math.round(d/3600),"hour");return r.format(-Math.round(d/86400),"day")}
const ic=(n,c)=>`<svg class="i ${c||""}"><use href="#i-${n}"/></svg>`;
const post=(p,b)=>fetch(p,{method:"POST",headers:{"X-SP":"1","Content-Type":"application/json"},body:JSON.stringify(b||{})});
function toast(m,bad){const e=document.createElement("div");e.className="toast"+(bad?" bad":"");e.textContent=m;$("#toasts").appendChild(e);setTimeout(()=>e.remove(),3200)}
function ask(title,text,yes,no){return new Promise(res=>{$("#dlgT").textContent=title;$("#dlgP").textContent=text;$("#dlgYes").textContent=yes||t("yes");
 $("#dlgNo").textContent=no||t("later");dlgRes=res;$("#dlg").showModal()})}
function closeAsk(v){const r=dlgRes;dlgRes=null;if($("#dlg").open)$("#dlg").close();if(r)r(v)}
$("#dlgYes").onclick=()=>closeAsk(true);$("#dlgNo").onclick=()=>closeAsk(false);$("#dlg").addEventListener("cancel",()=>closeAsk(false));
async function copyText(s){try{if(navigator.clipboard&&window.isSecureContext){await navigator.clipboard.writeText(s);return true}}catch(e){}
 const a=document.createElement("textarea");a.value=s;a.style.cssText="position:fixed;opacity:0";document.body.appendChild(a);a.select();let ok=false;try{ok=document.execCommand("copy")}catch(e){}a.remove();return ok}

function applyTheme(){document.documentElement.dataset.theme=Th}
function lang(){
 document.documentElement.lang=L;document.documentElement.dir=L==="fa"?"rtl":"ltr";
 $("#lang").textContent=L==="fa"?"EN":"فا";$("#lang").style.fontWeight="700";
 $$("[data-i]").forEach(e=>e.textContent=t(e.dataset.i));
 $$("[data-ph]").forEach(e=>e.placeholder=t(e.dataset.ph));
 if(S)render();else pill();
}
$("#lang").onclick=()=>{L=L==="fa"?"en":"fa";try{localStorage.setItem("sp-lang",L)}catch(e){}lang()};
$("#theme").onclick=()=>{Th=Th==="dark"?"light":"dark";try{localStorage.setItem("sp-theme",Th)}catch(e){}applyTheme()};
$$("#tabs button").forEach(b=>b.onclick=()=>setTab(b.dataset.t));
function setTab(x){document.body.dataset.tab=x;$$("#tabs button").forEach(b=>b.classList.toggle("on",b.dataset.t===x))}
setTab("send");applyTheme();

function pill(){
 const p=$("#pill");let cls="",txt=t("waiting");
 if(offline){cls="warn";txt=t("reconnecting")}
 else if(S&&S.pc){const n=(S.devices||[]).filter(d=>d.online).length;if(n){cls="ok";txt=t("devN",{n:nf(n,0)})}}
 else if(S){cls="ok";txt=t("connectedTo",{name:S.name})}
 p.className="pill "+cls;$("#pilltxt").textContent=txt;
}

function badge(f){const e=(f.name.split(".").pop()||"").slice(0,4).toUpperCase();return f.name.includes(".")?e:"FILE"}
function frow(f,i,where){
 const th=f.thumb?`<img loading="lazy" alt="" src="/thumb/${where}/${encodeURIComponent(f.name)}?m=${f.time}">`:"";
 let acts="";
 if(S.pc){
  if(where==="inbox")acts=`<button class="ib sm" data-a="open" data-i="${i}" title="${t("open")}">${ic("ext","s")}</button><button class="ib sm" data-a="show" data-i="${i}" title="${t("show")}">${ic("folder","s")}</button>`;
  acts+=`<button class="ib sm bad" data-a="del" data-w="${where}" data-i="${i}" title="${t("remove")}">${ic("trash","s")}</button>`;
 }else acts=`<a class="btn sm" href="/dl/${encodeURIComponent(f.name)}" download>${ic("download","s")}<span>${t("download")}</span></a>`;
 return `<div class="file"><div class="fi k-${f.kind}"><span>${esc(badge(f))}</span>${th}</div>
  <div class="t"><b dir="auto">${esc(f.name)}</b><small>${fmt(f.size)} · ${rel(f.time)}</small></div><div class="row">${acts}</div></div>`;
}
function renderFiles(){
 const pc=S.pc;if(!fview)fview=pc?"inbox":"share";if(!pc)fview="share";
 $("#seg").hidden=!pc;$$("#seg button").forEach(b=>b.classList.toggle("on",b.dataset.v===fview));
 const list=fview==="inbox"?S.inbox:S.shared,where=fview;
 $("#list").innerHTML=list.length?list.map((f,i)=>frow(f,i,where)).join(""):`<div class="empty">${ic("file")}<div>${t("none")}</div></div>`;
 $$("#list .fi img").forEach(im=>im.addEventListener("error",()=>im.remove()));
 let a="";
 if(!pc&&S.shared.length>1)a=`<button class="btn sm" id="dlall">${ic("download","s")}<span>${t("downloadAll")}</span></button>`;
 if(pc&&fview==="share"&&S.shared.length)a=`<button class="btn sm g" id="clrall">${t("clear")}</button>`;
 if(pc&&fview==="inbox")a=`<button class="btn sm g" id="openinbox">${ic("folder","s")}<span>${t("openFolder")}</span></button>`;
 $("#fileacts").innerHTML=a;
}
function renderTexts(){
 $("#texts").innerHTML=S.texts.length?S.texts.map((x,i)=>`<div class="txt"><p dir="auto">${esc(x.text)}</p>
  <div class="row"><small style="flex:1">${esc(x.who)} · ${rel(x.time)}</small>
  ${/^https?:\/\/\S+$/.test(x.text)?`<a class="btn sm g" href="${esc(x.text)}" target="_blank" rel="noopener">${ic("ext","s")}<span>${t("openLink")}</span></a>`:""}
  <button class="btn sm g" data-a="copy" data-i="${i}">${ic("copy","s")}<span>${t("copy")}</span></button>
  <button class="ib sm bad" data-a="deltxt" data-i="${i}">${ic("x","s")}</button></div></div>`).join(""):`<div class="empty">${ic("msg")}<div>${t("noTexts")}</div></div>`;
}
function renderDevs(){
 const d=S.devices||[];$("#devcard").hidden=!S.pc||!d.length;
 $("#devs").innerHTML=d.map(x=>`<div class="dev"><div class="ic">${ic("phone")}</div><div class="t"><b>${esc(x.name)}</b>
  <small class="${x.online?"on":""}">${x.online?"● "+t("online"):t("lastSeen")+" "+rel(x.last)} · <span dir="ltr">${esc(x.ip)}</span></small></div>
  <button class="ib sm bad" data-a="unpair" data-id="${x.id}" title="${t("removeDev")}">${ic("x","s")}</button></div>`).join("");
}
function renderUpdate(){
 const u=S.pc?S.update:null,bar=$("#updbar");
 if(!u||!(u.state==="available"||u.state==="downloading"||u.state==="restarting"||(u.state==="error"&&u.latest&&u.msg))){bar.hidden=true;return}
 bar.hidden=false;const dl=u.state==="downloading",rs=u.state==="restarting";
 $("#updtxt").textContent=rs?t("restarting"):dl?t("updating")+" "+nf(u.pct,0)+"%":u.state==="error"?t("updFail",{m:u.msg}):t("updAvail",{v:u.latest});
 $("#updbarw").hidden=!(dl||rs);$("#updprog").style.width=(rs?100:u.pct)+"%";
 const b=$("#updbtn");b.hidden=dl||rs;b.textContent=u.canApply?t("updBtn"):t("updManual");
 if(rs&&!updating)startRestartWatch();
}
function renderSettings(){
 if(!S)return;
 $("#s-folder").hidden=!S.pc;$("#s-quit").hidden=!S.pc;$("#s-app").hidden=!APP;
 $("#s-auto").hidden=!(S.pc&&S.autostart!==null&&S.autostart!==undefined);
 if(S.pc){if(document.activeElement!==$("#folder"))$("#folder").value=S.inboxDir;$("#autosw").classList.toggle("on",!!S.autostart);$("#autosw").setAttribute("aria-checked",!!S.autostart)}
 $("#verTxt").textContent="v"+S.v;
 const u=S.pc&&S.update;let m="";
 if(u){if(u.state==="available")m=t("updAvail",{v:u.latest});else if(u.msg==="latest")m=t("upToDate");else if(u.msg&&u.msg.startsWith("error"))m=t("updErr")}
 $("#updState").textContent=m;
 $("#chk").hidden=!S.pc;
}
function render(){
 pill();
 $("#sendT").textContent=t(S.pc?"toPhone":"toPC");
 $("#dh").hidden=!!navigator.maxTouchPoints&&!S.pc;
 $("#connect").hidden=!S.pc;
 if(S.pc){$("#pinv2").textContent=S.pin;chips()}
 renderDevs();renderFiles();renderTexts();renderUpdate();renderSettings();
}
function chips(){
 const a=S.addrs||[];if(!a.includes(ip))ip=a[0]||"";
 $("#chips").innerHTML=a.map(x=>`<span class="chip${x===ip?" on":""}" data-ip="${x}">${x}</span>`).join("");
 $("#url").textContent=ip?"http://"+ip+":"+S.port:"";
 if(S.pin!==lastPin||ip!==lastIp||!$("#qrs").innerHTML){lastPin=S.pin;lastIp=ip;loadQR()}
}
let ip="",lastPin="",lastIp="";
async function loadQR(){
 if(!ip)return;
 try{const r=await fetch("/api/qr?ip="+encodeURIComponent(ip));if(!r.ok)throw 0;const q=await r.json();
  $("#qrs").setAttribute("viewBox",`0 0 ${q.n} ${q.n}`);$("#qrs").innerHTML=`<path d="${q.d}" fill="#000"/>`}catch(e){$("#qrs").innerHTML="";$("#qrs").parentNode.innerHTML='<div style="color:#000;font-size:13px;padding:34px 8px;text-align:center;direction:ltr">QR unavailable<br>'+ip+':'+S.port+'<br>PIN '+S.pin+'</div>'}
}
$("#chips").onclick=e=>{const x=e.target.dataset.ip;if(x){ip=x;chips()}};
$("#rst").onclick=()=>post("/api/reset").then(refresh);

/* ---- events (delegated) ---- */
document.addEventListener("click",async e=>{
 const b=e.target.closest("[data-a]");
 if(b&&S){
  const a=b.dataset.a,i=+b.dataset.i;
  if(a==="open")post("/api/open",{file:S.inbox[i].name});
  else if(a==="show")post("/api/open",{reveal:S.inbox[i].name});
  else if(a==="del"){const w=b.dataset.w,f=(w==="inbox"?S.inbox:S.shared)[i];
   if(w==="inbox"&&!await ask(t("remove"),t("confirmDel")+"\n"+f.name,t("remove"),t("cancel")))return;
   await post("/api/remove",{name:f.name,where:w});refresh()}
  else if(a==="copy"){toast(await copyText(S.texts[i].text)?t("copied"):t("failed"))}
  else if(a==="deltxt"){await post("/api/text/remove",{id:S.texts[i].id});refresh()}
  else if(a==="unpair"){if(await ask(t("removeDev"),t("unpairAsk"),t("removeDev"),t("cancel"))){await post("/api/unpair",{id:b.dataset.id});refresh()}}
 }
 const id=e.target.closest("button,a")&&e.target.closest("button,a").id;
 if(id==="dlall"){for(const f of S.shared){const a=document.createElement("a");a.href="/dl/"+encodeURIComponent(f.name);a.download="";document.body.appendChild(a);a.click();a.remove();await new Promise(r=>setTimeout(r,500))}}
 if(id==="clrall"){await post("/api/clear");refresh()}
 if(id==="openinbox")post("/api/open",{what:"inbox"});
});
$("#seg").onclick=e=>{if(e.target.dataset.v){fview=e.target.dataset.v;renderFiles()}};
$("#txsend").onclick=async()=>{const v=$("#tx").value.trim();if(!v)return;await post("/api/text",{text:v});$("#tx").value="";refresh()};
$("#tx").onkeydown=e=>{if(e.key==="Enter"&&(e.ctrlKey||e.metaKey))$("#txsend").click()};

/* ---- settings ---- */
$("#gear").onclick=()=>{renderSettings();$("#settings").showModal()};
$("#setClose").onclick=()=>$("#settings").close();
$("#folderOpen").onclick=()=>post("/api/open",{what:"inbox"});
$("#folderSave").onclick=async()=>{const r=await post("/api/settings",{inbox:$("#folder").value});toast(r.ok?t("saved"):t("folderBad"),!r.ok);refresh()};
$("#autosw").onclick=async()=>{const on=!$("#autosw").classList.contains("on");const r=await post("/api/settings",{autostart:on});if(r.ok)$("#autosw").classList.toggle("on",on);refresh()};
$("#chk").onclick=async()=>{$("#updState").textContent=t("checking");await post("/api/update/check");setTimeout(refresh,1500);setTimeout(refresh,4000)};
$("#quit").onclick=async()=>{if(await ask(t("quit"),t("quitAsk"),t("quit"),t("cancel"))){post("/api/quit");document.body.innerHTML='<p style="text-align:center;margin-top:30vh">SharePou closed</p>'}};
$("#disc").onclick=()=>{location.href="sharepou://disconnect"};

/* ---- update ---- */
$("#updbtn").onclick=async()=>{
 const u=S.update;if(!u.canApply){window.open(S.site,"_blank");return}
 const txt=t("updText",{v:u.latest,size:fmt(u.size)})+(u.notes?"\n\n"+t("updNotes")+":\n"+u.notes:"");
 if(await ask(t("updTitle"),txt,t("updBtn"),t("later")))await post("/api/update/apply");
 refresh();
};
function startRestartWatch(){
 updating=true;oldV=S.v;$("#restart").style.display="flex";$("#restxt").textContent=t("restarting");
 let n=0;const iv=setInterval(async()=>{n++;
  try{const r=await fetch("/api/ping",{cache:"no-store"});const j=await r.json();if(j.v!==oldV||n>40){clearInterval(iv);location.reload()}}catch(e){}
  if(n>90){clearInterval(iv);location.reload()}},1000);
}
$("#lostbtn").onclick=()=>{location.href="sharepou://rediscover"};

/* ---- pairing by PIN (browsers) ---- */
async function auth(){
 const r=await post("/api/pair",{pin:$("#pin").value.trim()});
 if(r.ok){$("#pine").textContent="";refresh()}else $("#pine").textContent=t(r.status===429?"locked":"wrong");
}
$("#pinb").onclick=auth;$("#pin").onkeydown=e=>{if(e.key==="Enter")auth()};

/* ---- polling ---- */
async function refresh(){
 try{
  const r=await fetch("/api/state",{cache:"no-store"});
  if(r.status===401){if(APP){location.href="sharepou://unpaired";return}S=null;$("#pinv").hidden=false;$("#main").hidden=true;return}
  const j=await r.json();
  const prev=S;fails=0;if(offline){offline=false;$("#lostbar").hidden=true}
  const s=JSON.stringify(j);
  if(s!==last){S=j;last=s;$("#pinv").hidden=true;$("#main").hidden=false;render();
   if(prev&&S.pc&&S.inbox.length){const seen=new Set(prev.inbox.map(f=>f.name+f.time));
    S.inbox.filter(f=>!seen.has(f.name+f.time)).slice(0,3).forEach(f=>toast(t("rx",{name:f.name})))}
   if(prev&&S.texts.length&&(!prev.texts.length||prev.texts[0].id!==S.texts[0].id)&&S.texts[0].who!==(S.pc?S.name:"")&&!S.pc)toast(S.texts[0].text.slice(0,80))}
 }catch(e){
  if(!updating){fails++;if(fails>=2&&!offline){offline=true;pill()}
   if(fails>=5&&APP){$("#lostbar").hidden=false;$("#losttxt").textContent=t("lost");$("#lostbtn").textContent=t("findPc")}}
 }
}
function loop(){refresh().finally(()=>setTimeout(loop,S&&S.pc&&S.update&&S.update.state==="downloading"?700:2500))}

/* ---- sending files ---- */
const Q=[];let busy=false;
function add(files){for(const f of files)Q.push({f,id:Math.random()});run()}
async function run(){if(busy)return;busy=true;while(Q.length)await up(Q.shift());busy=false}
function up(job){return new Promise(done=>{
 const f=job.f,row=document.createElement("div");row.className="up";
 row.innerHTML=`<div class="upt"><span class="n" dir="auto"></span><button class="ib sm" title="${t("cancel")}">${ic("x","s")}</button></div><div class="bar"><i></i></div><div class="s"></div>`;
 row.querySelector(".n").textContent=f.name;$("#ups").prepend(row);
 const bar=row.querySelector("i"),st=row.querySelector(".s"),cb=row.querySelector("button"),t0=Date.now(),x=new XMLHttpRequest();
 let over=false;
 const fin=(cls,msg)=>{if(over)return;over=true;row.classList.add(cls);st.textContent=msg;cb.innerHTML=cls==="bad"?ic("refresh","s"):ic("check","s");
  cb.title=cls==="bad"?t("retry"):"";cb.onclick=cls==="bad"?()=>{row.remove();add([f])}:()=>row.remove();done()};
 cb.onclick=()=>{if(!over){x.abort()}};
 x.open("POST","/upload"+(S&&S.pc?"?to=share":""));
 x.setRequestHeader("X-Name",encodeURIComponent(f.name));x.setRequestHeader("X-SP","1");
 x.upload.onprogress=e=>{if(e.lengthComputable){const p=e.loaded/e.total*100,sp=e.loaded/((Date.now()-t0)/1000||1);
  bar.style.width=p+"%";st.textContent=nf(p,0)+"%  ·  "+fmt(sp)+"/s  ·  "+t("eta",{s:nf(Math.ceil((e.total-e.loaded)/(sp||1)),0)+"s"})}};
 x.onload=()=>{if(x.status===200){bar.style.width="100%";fin("ok",t("done"))}else{fin("bad",t("failed")+" ("+x.status+")");if(x.status===401)refresh()}refresh()};
 x.onerror=()=>fin("bad",t("failed"));
 x.onabort=()=>{if(over)return;over=true;row.remove();done()};
 x.send(f)})}
$("#pick").onclick=()=>$("#fi").click();
$("#fi").onchange=e=>{add(e.target.files);e.target.value=""};
let dn=0;
addEventListener("dragenter",e=>{if(e.dataTransfer&&[...e.dataTransfer.types].includes("Files")){dn++;$("#dropov").textContent=t("dropNow");$("#dropov").style.display="flex"}});
addEventListener("dragleave",()=>{dn=Math.max(0,dn-1);if(!dn)$("#dropov").style.display="none"});
addEventListener("dragover",e=>e.preventDefault());
addEventListener("drop",e=>{e.preventDefault();dn=0;$("#dropov").style.display="none";if(e.dataTransfer&&e.dataTransfer.files.length)add(e.dataTransfer.files)});

lang();loop();
</script></body></html>
'''.encode("utf-8")

# ---------------------------------------------------------------- server
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SharePou"
    timeout = 120

    def log_message(self, *a):
        pass

    @property
    def ip(self):
        return self.client_address[0]

    @property
    def pc(self):
        return is_loopback(self.ip)

    def reply(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None, cache=False):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def fail(self, code, msg):
        self.close_connection = True  # request body may be unread
        self.reply(code, {"error": msg}, extra=[("Connection", "close")])

    def host_ok(self):
        h = self.headers.get("Host", "")
        host = h.split("]")[0] + "]" if h.startswith("[") else h.rsplit(":", 1)[0]
        host = host.strip("[]")
        me = socket.gethostname().lower()
        if host.lower() in ("localhost", me, me + ".local"):
            return True
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return False

    def cookie(self, name="sp"):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def authed(self):
        """PC itself, or a paired device (cookie from the browser / X-Token from the app)."""
        self.dev = None
        if self.pc:
            return True
        r = device_for(self.cookie() or self.headers.get("X-Token", ""))
        if r:
            self.dev = r
            touch_device(r[0], self.ip)
            return True
        return False

    def who(self):
        return socket.gethostname() if self.pc else (self.dev[1]["name"] if self.dev else "Device")

    def set_cookie(self, tok):
        return ("Set-Cookie", f"sp={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000")

    def json_body(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
            d = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            return d if isinstance(d, dict) else {}
        except (ValueError, OSError):
            return {}

    # --- GET
    def do_GET(self):
        if not self.host_ok():
            return self.fail(400, "bad host")
        u = urllib.parse.urlsplit(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        if p == "/":
            if not self.pc:
                t, k = q.get("t", [""])[0], q.get("k", [""])[0]
                if t and device_for(t):
                    return self.reply(302, b"", extra=[("Location", "/"), self.set_cookie(t)])
                if k and check_pin(k):
                    name = q.get("n", [""])[0] or ua_name(self.headers.get("User-Agent"))
                    return self.reply(302, b"", extra=[("Location", "/"), self.set_cookie(add_device(name, self.ip))])
            return self.reply(200, PAGE, "text/html; charset=utf-8", [(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:")])
        if p == "/logo.svg":
            return self.reply(200, LOGO_SVG, "image/svg+xml", cache=True)
        if p == "/api/ping":
            return self.reply(200, {"app": "SharePou", "v": VERSION, "name": socket.gethostname(), "id": CONF_DATA["id"]})
        if not self.authed():
            return self.reply(401, {"error": "auth"})
        if p == "/api/state":
            return self.reply(200, self.state())
        if p == "/api/qr" and self.pc:
            ip = q.get("ip", [""])[0]
            if ip not in local_ips():
                return self.reply(404, {"error": "ip"})
            data = qr_data(f"http://{ip}:{RUN['port']}/?k={PIN['v']}")
            return self.reply(200 if data else 501, data or {"error": "qrcode module missing"})
        if p.startswith("/dl/"):
            return self.download(urllib.parse.unquote(p[4:]))
        if p.startswith("/thumb/"):
            where, _, name = p[7:].partition("/")
            folder = SHARE if where == "share" else INBOX if (where == "inbox" and self.pc) else None
            path = safe_join(folder, urllib.parse.unquote(name)) if folder else None
            if path and path.is_file() and path.suffix.lower() in THUMB_EXT:
                data = make_thumb(path)
                if data:
                    return self.reply(200, data, "image/jpeg", cache=True)
            return self.reply(404, {"error": "no thumb"})
        self.reply(404, {"error": "not found"})

    def state(self):
        now = time.time()
        d = {"v": VERSION, "id": CONF_DATA["id"], "name": socket.gethostname(), "pc": self.pc,
             "shared": list_dir(SHARE), "texts": TEXTS[-50:][::-1], "now": int(now)}
        if self.pc:
            devs = [{"id": h[:12], "name": r["name"], "ip": r.get("ip", ""), "last": int(r.get("last", 0)),
                     "online": now - SEEN.get(h, 0) < 8} for h, r in CONF_DATA["devices"].items()]
            devs.sort(key=lambda x: (not x["online"], -x["last"]))
            d.update(pin=PIN["v"], port=RUN["port"], addrs=local_ips(), inbox=list_dir(INBOX, 100),
                     inboxDir=str(INBOX), shareDir=str(SHARE), devices=devs, update=update_view(),
                     autostart=get_autostart(), site=SITE)
        return d

    def download(self, name):
        path = safe_join(SHARE, name)
        if not path or not path.is_file():
            return self.reply(404, {"error": "not found"})
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            try:
                a, b = rng[6:].split(",")[0].strip().split("-")
                if a == "":
                    start = max(0, size - int(b))
                else:
                    start = int(a)
                    end = min(int(b), size - 1) if b else size - 1
                if start > end or start >= size:
                    raise ValueError
                code = 206
            except ValueError:
                return self.reply(416, b"", extra=[("Content-Range", f"bytes */{size}")])
        ascii_name = re.sub(r'[^\x20-\x7e]|["\\]', "_", name)
        self.send_response(code)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}")
        self.send_header("X-Content-Type-Options", "nosniff")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    b = f.read(min(1 << 20, left))
                    if not b:
                        break
                    self.wfile.write(b)
                    left -= len(b)
        except OSError:
            self.close_connection = True

    # --- POST
    def do_POST(self):
        if not self.host_ok():
            return self.fail(400, "bad host")
        if "X-SP" not in self.headers and "X-Name" not in self.headers:
            return self.fail(403, "forbidden")  # forces a CORS preflight, which we never answer
        u = urllib.parse.urlsplit(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        if p == "/api/pair":  # PIN -> long-lived device token
            b = self.json_body()
            ok = check_pin(str(b.get("pin", "")))
            if ok is None:
                return self.reply(429, {"error": "locked"})
            if not ok:
                return self.reply(401, {"error": "pin"})
            name = b.get("name") or ua_name(self.headers.get("User-Agent"))
            tok = add_device(name, self.ip)
            return self.reply(200, {"token": tok, "id": CONF_DATA["id"], "name": socket.gethostname()},
                              extra=[self.set_cookie(tok)])
        if not self.authed():
            return self.fail(401, "auth")
        if p == "/upload":
            return self.upload(q)
        if p == "/api/text":
            t = str(self.json_body().get("text", ""))[:20000].strip()
            if t:
                with LOCK:
                    TEXTS.append({"id": secrets.token_hex(4), "text": t, "who": self.who(), "time": int(time.time())})
                    del TEXTS[:-50]
                if not self.pc:
                    notify(t[:100], self.who())
            return self.reply(200, {"ok": True})
        if p == "/api/text/remove":
            i = self.json_body().get("id")
            with LOCK:
                TEXTS[:] = [t for t in TEXTS if t["id"] != i]
            return self.reply(200, {"ok": True})
        if not self.pc:
            return self.fail(403, "pc only")
        b = self.json_body()
        if p == "/api/open":
            folder = SHARE if b.get("where") == "share" else INBOX
            if b.get("file"):
                f = safe_join(folder, str(b["file"]))
                if f and f.is_file() and f.suffix.lower() not in EXEC_EXT:
                    open_path(file=f)
                    return self.reply(200, {"ok": True})
                return self.reply(400, {"error": "blocked"})
            if b.get("reveal"):
                f = safe_join(folder, str(b["reveal"]))
                if f and f.exists():
                    open_path(reveal=f)
            else:
                open_path(folder)
            return self.reply(200, {"ok": True})
        if p == "/api/remove":
            f = safe_join(SHARE if b.get("where") != "inbox" else INBOX, str(b.get("name", "")))
            if f and f.is_file():
                try:
                    f.unlink()
                except OSError:
                    pass
            return self.reply(200, {"ok": True})
        if p == "/api/clear":
            for i in list_dir(SHARE, 100000):
                try:
                    (SHARE / i["name"]).unlink()
                except OSError:
                    pass
            return self.reply(200, {"ok": True})
        if p == "/api/reset":
            new_pin()
            return self.reply(200, {"ok": True})
        if p == "/api/unpair":
            with LOCK:
                if b.get("all"):
                    CONF_DATA["devices"].clear()
                else:
                    for h in [h for h in CONF_DATA["devices"] if h.startswith(str(b.get("id", "?")))]:
                        CONF_DATA["devices"].pop(h, None)
                save_conf()
            return self.reply(200, {"ok": True})
        if p == "/api/settings":
            return self.settings(b)
        if p == "/api/update/check":
            threading.Thread(target=check_update, daemon=True).start()
            return self.reply(200, {"ok": True})
        if p == "/api/update/apply":
            with LOCK:
                ok = UPD["state"] in ("available", "error") and FROZEN and UPD["sha"]
            if not ok:
                return self.reply(409, {"error": "nothing to apply"})
            threading.Thread(target=update_worker, daemon=True).start()
            return self.reply(200, {"ok": True})
        if p == "/api/quit":
            self.reply(200, {"ok": True})
            threading.Timer(0.3, quit_app).start()
            return
        self.reply(404, {"error": "not found"})

    def settings(self, b):
        global INBOX
        if "autostart" in b:
            if not set_autostart(bool(b["autostart"])):
                return self.reply(400, {"error": "autostart"})
        if "inbox" in b:
            raw = str(b["inbox"]).strip().strip('"')
            try:
                path = Path(raw) if raw else BASE / "Received"
                if raw and not path.is_absolute():
                    raise OSError("not absolute")
                path.mkdir(parents=True, exist_ok=True)
                probe = path / (".sp-" + secrets.token_hex(4) + ".part")
                probe.write_bytes(b"x")
                probe.unlink()
            except OSError:
                return self.reply(400, {"error": "folder"})
            with LOCK:
                INBOX = path
                if raw:
                    CONF_DATA["inbox"] = str(path)
                else:
                    CONF_DATA.pop("inbox", None)
                save_conf()
        return self.reply(200, {"ok": True})

    def upload(self, q):
        try:
            n = int(self.headers.get("Content-Length", ""))
            if n < 0:
                raise ValueError
        except ValueError:
            return self.fail(411, "length required")
        name = clean_name(urllib.parse.unquote_plus(self.headers.get("X-Name", "")))
        folder = SHARE if (self.pc and q.get("to", [""])[0] == "share") else INBOX
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if n > shutil.disk_usage(folder).free - 50_000_000:
                return self.fail(507, "disk full")
        except OSError:
            return self.fail(500, "folder")
        part = folder / (".sp-" + secrets.token_hex(6) + ".part")
        got = 0
        try:
            with open(part, "wb") as f:
                while got < n:
                    b = self.rfile.read(min(1 << 20, n - got))
                    if not b:
                        raise ConnectionError("short body")
                    f.write(b)
                    got += len(b)
            with LOCK:
                final = unique(folder, name)
                os.replace(part, final)
        except Exception:
            self.close_connection = True
            try:
                part.unlink()
            except OSError:
                pass
            try:
                self.reply(500, {"error": "write failed"}, extra=[("Connection", "close")])
            except Exception:
                pass
            return
        if folder is INBOX:
            notify(final.name, self.who())
        self.reply(200, {"ok": True, "name": final.name})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = os.name != "nt"  # on Windows this would let two copies share a port

    def handle_error(self, request, client_address):
        pass  # dropped connections are normal on Wi-Fi; never print or crash


def ping(port):
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        c.request("GET", "/api/ping")
        return json.loads(c.getresponse().read()).get("app") == "SharePou"
    except Exception:
        return False


def main():
    args = sys.argv[1:]
    headless = "--headless" in args
    quiet = "--tray" in args  # autostart / after an update: do not pop a window
    first = PORT
    if "--port" in args:
        first = int(args[args.index("--port") + 1])
    if "--updated" in args:  # the old copy is still shutting down
        for _ in range(60):
            if not any(ping(p) for p in range(first, first + 10)):
                break
            time.sleep(0.5)
    for port in range(first, first + 10):
        if ping(port):  # already running: just show it
            if not headless and not quiet:
                open_ui(f"http://127.0.0.1:{port}/")
            return
    srv = None
    for port in range(first, first + 10):
        try:
            srv = Server(("0.0.0.0", port), Handler)
            RUN["port"] = port
            break
        except OSError:
            continue
    if srv is None:
        alert("SharePou could not start: ports %d-%d are busy." % (first, first + 9))
        return
    try:
        init()
    except OSError as e:
        alert("SharePou cannot create its folder:\n%s\n%s" % (BASE, e))
        return
    if FROZEN:  # leftovers of a finished update
        exe = Path(sys.executable)
        for suf in (".old", ".new"):
            try:
                exe.with_name(exe.name + suf).unlink()
            except OSError:
                pass
    for d in (INBOX, SHARE):  # leftovers of interrupted uploads
        for f in d.glob(".sp-*.part"):
            try:
                f.unlink()
            except OSError:
                pass
    new_pin()
    url = f"http://127.0.0.1:{RUN['port']}/"
    if headless:
        print(f"SharePou {VERSION} on {url}  PIN {PIN['v']}", flush=True)
        srv.serve_forever()
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=update_loop, daemon=True).start()
    if not quiet:
        open_ui(url)
    try:
        import pystray
        from PIL import Image
        menu = pystray.Menu(
            pystray.MenuItem("Open SharePou", lambda icon, item: open_ui(url), default=True),
            pystray.MenuItem("Quit", lambda icon, item: quit_app()))
        try:
            icon = Image.open(res("logo.png"))
        except Exception:
            icon = Image.new("RGB", (64, 64), "#0019b1")
        RUN["tray"] = pystray.Icon("SharePou", icon, "SharePou", menu)
        RUN["tray"].run()
    except Exception:
        while True:  # no tray available: the page's Quit button ends the app
            time.sleep(3600)


if __name__ == "__main__":
    main()
