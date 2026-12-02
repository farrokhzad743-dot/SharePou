#!/usr/bin/env python3
"""SharePou - Windows side. One file: transfer server + web UI + tray icon.

Run it, a browser page opens on this PC. Scan the QR code with the SharePou
Android app (or any phone camera/browser) and send files both ways.
Files received from the phone land in  Downloads/SharePou/Received
Files you share to the phone are copied to  Downloads/SharePou/Sharing
"""
import hmac
import http.client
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
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "1.0.0"
PORT = 8765

BASE = Path(os.environ.get("SHAREPOU_DIR") or (Path.home() / "Downloads" / "SharePou"))
INBOX = BASE / "Received"
SHARE = BASE / "Sharing"

for _n in ("stdout", "stderr"):  # --windowed exe: no console, so streams are None
    if getattr(sys, _n) is None:
        setattr(sys, _n, open(os.devnull, "w"))

LOCK = threading.Lock()
PIN = {"v": ""}
SESS = set()
FAILS = []
RUN = {"port": PORT, "tray": None}
RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7",
            "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}

LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1536 1536"><rect width="1536" '
            'height="1536" rx="160" fill="#0019b1"/><g fill="#fff"><path d="M550 1350V586A354 354 0 0 1 '
            '1258 586A354 354 0 0 1 858 939V735A156 156 0 1 0 748 586V1350Z"/><path d="M283 888A466 466 '
            '0 0 1 550 972H562V1350H550A267 267 0 0 0 283 1085Z"/></g></svg>')


# ---------------------------------------------------------------- helpers
def res(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


def is_loopback(addr):
    try:
        return ipaddress.ip_address(addr.split("%")[0]).is_loopback
    except ValueError:
        return False


def new_pin():
    with LOCK:
        PIN["v"] = "%06d" % secrets.randbelow(10 ** 6)
        SESS.clear()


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
    if not name or name in (".", "..") or any(c in name for c in '/\\:\x00'):
        return None
    return folder / name


def list_dir(folder, limit=200):
    items = []
    try:
        for e in os.scandir(folder):
            if e.is_file() and not e.name.startswith(".sp-"):
                st = e.stat()
                items.append({"name": e.name, "size": st.st_size, "time": int(st.st_mtime)})
    except OSError:
        pass
    items.sort(key=lambda i: i["time"], reverse=True)
    return items[:limit]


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


def open_path(folder=None, reveal=None):
    try:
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


def alert(msg):
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "SharePou", 0x10)
        else:
            print(msg, file=sys.stderr)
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


# ---------------------------------------------------------------- server
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SharePou"
    timeout = 120

    def log_message(self, *a):
        pass

    # --- basics
    @property
    def pc(self):
        return is_loopback(self.client_address[0])

    def reply(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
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

    def cookie(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sp":
                return v
        return ""

    def authed(self):
        if self.pc:
            return True
        with LOCK:
            if self.cookie() in SESS:
                return True
        pin = self.headers.get("X-Pin")
        return bool(pin) and check_pin(pin) is True

    def session_cookie(self):
        tok = secrets.token_hex(16)
        with LOCK:
            if len(SESS) > 500:
                SESS.clear()
            SESS.add(tok)
        return ("Set-Cookie", f"sp={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age=86400")

    def json_body(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
            return json.loads(self.rfile.read(min(n, 65536)) or b"{}")
        except (ValueError, OSError):
            return {}

    # --- GET
    def do_GET(self):
        if not self.host_ok():
            return self.fail(400, "bad host")
        u = urllib.parse.urlsplit(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        if p == "/":
            k = q.get("k", [""])[0]
            if k and not self.pc and check_pin(k):
                return self.reply(302, b"", extra=[("Location", "/"), self.session_cookie()])
            return self.reply(200, PAGE, "text/html; charset=utf-8", [(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:")])
        if p == "/logo.svg":
            return self.reply(200, LOGO_SVG, "image/svg+xml")
        if p == "/api/ping":
            return self.reply(200, {"app": "SharePou", "v": VERSION, "name": socket.gethostname()})
        if not self.authed():
            return self.reply(401, {"error": "auth"})
        if p == "/api/state":
            d = {"v": VERSION, "name": socket.gethostname(), "pc": self.pc,
                 "shared": list_dir(SHARE), "inbox": list_dir(INBOX, 30)}
            if self.pc:
                d.update(pin=PIN["v"], port=RUN["port"], addrs=local_ips(),
                         inboxDir=str(INBOX), shareDir=str(SHARE))
            return self.reply(200, d)
        if p == "/api/qr" and self.pc:
            ip = q.get("ip", [""])[0]
            if ip not in local_ips():
                return self.reply(404, {"error": "ip"})
            data = qr_data(f"http://{ip}:{RUN['port']}/?k={PIN['v']}")
            return self.reply(200 if data else 501, data or {"error": "qrcode module missing"})
        if p.startswith("/dl/"):
            return self.download(urllib.parse.unquote(p[4:]))
        self.reply(404, {"error": "not found"})

    def download(self, name):
        path = safe_join(SHARE, name)
        if not path or not path.is_file() or name.startswith(".sp-"):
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
            return self.fail(403, "forbidden")
        u = urllib.parse.urlsplit(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        if p == "/api/auth":
            ok = check_pin(str(self.json_body().get("pin", "")))
            if ok is None:
                return self.reply(429, {"error": "locked"})
            if not ok:
                return self.reply(401, {"error": "pin"})
            return self.reply(200, {"ok": True}, extra=[self.session_cookie()])
        if not self.authed():
            return self.fail(401, "auth")
        if p == "/upload":
            return self.upload(q)
        if not self.pc:
            return self.fail(403, "pc only")
        b = self.json_body()
        if p == "/api/open":
            if b.get("reveal"):
                f = safe_join(INBOX, str(b["reveal"]))
                if f and f.exists():
                    open_path(reveal=f)
            else:
                open_path(INBOX if b.get("what") == "inbox" else SHARE)
            return self.reply(200, {"ok": True})
        if p == "/api/remove":
            f = safe_join(SHARE, str(b.get("name", "")))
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
        if p == "/api/quit":
            self.reply(200, {"ok": True})
            threading.Timer(0.3, quit_app).start()
            return
        self.reply(404, {"error": "not found"})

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
    first = PORT
    if "--port" in args:
        first = int(args[args.index("--port") + 1])
    for port in range(first, first + 10):
        if ping(port):  # already running: just show it
            if not headless:
                webbrowser.open(f"http://127.0.0.1:{port}/")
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
        for d in (INBOX, SHARE):
            d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        alert("SharePou cannot create its folder:\n%s\n%s" % (BASE, e))
        return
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
    webbrowser.open(url)
    try:
        import pystray
        from PIL import Image
        menu = pystray.Menu(
            pystray.MenuItem("Open SharePou", lambda icon, item: webbrowser.open(url), default=True),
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


# ---------------------------------------------------------------- web page
PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>SharePou</title><link rel="icon" href="/logo.svg">
<style>
:root{--bg:#f4f6ff;--card:#fff;--ink:#0b1030;--mut:#5d6591;--line:#e1e6fa;--pri:#0019b1;--on:#fff;--ok:#0a8f4e;--bad:#c62828}
@media(prefers-color-scheme:dark){:root{--bg:#070b24;--card:#0d1337;--ink:#eef0ff;--mut:#9aa3d6;--line:#1b2459;--pri:#5068ff;--ok:#38c780;--bad:#ff6b6b}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Segoe UI",Tahoma,system-ui,sans-serif}
.w{max-width:720px;margin:0 auto;padding:16px}
header{display:flex;align-items:center;gap:10px;margin:4px 0 16px}
header img{width:36px;height:36px;border-radius:9px}
header b{font-size:19px}header .sp{flex:1}
.mut{color:var(--mut)}small{color:var(--mut)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:14px}
.card h2{margin:0 0 10px;font-size:16px}
button,.btn{font:inherit;cursor:pointer;border:0;border-radius:10px;padding:8px 14px;background:var(--pri);color:var(--on);text-decoration:none;display:inline-block}
button.g,.btn.g{background:transparent;color:var(--pri);border:1px solid var(--line)}
button.big{padding:12px 22px;font-size:16px}
input.t{font:inherit;padding:10px 12px;border-radius:10px;border:1px solid var(--line);background:transparent;color:var(--ink);width:100%;max-width:220px;text-align:center;letter-spacing:4px;font-size:20px}
.it{display:flex;align-items:center;gap:10px;padding:9px 0;border-top:1px solid var(--line)}
.it:first-of-type{border-top:0}
.it .n{flex:1;min-width:0;overflow-wrap:anywhere}.it .n small{display:block}
.up{padding:8px 0;border-top:1px solid var(--line)}
.up .b{height:6px;background:var(--line);border-radius:4px;overflow:hidden;margin:4px 0}
.up i{display:block;height:100%;width:0;background:var(--pri)}
.up.ok i{background:var(--ok)}.up.bad i{background:var(--bad)}.up .s{font-size:12px;color:var(--mut)}
.drop{border:2px dashed var(--line);border-radius:14px;padding:22px;text-align:center}
.drop.on{border-color:var(--pri)}
.qr{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
.qr svg{width:190px;height:190px;border-radius:10px;background:#fff}
.pin{font-size:34px;letter-spacing:6px;font-weight:700;direction:ltr}
.chip{display:inline-block;margin:2px 4px 2px 0;padding:2px 10px;border-radius:99px;border:1px solid var(--line);cursor:pointer;direction:ltr;font-size:13px}
.chip.on{background:var(--pri);color:var(--on);border-color:var(--pri)}
.err{color:var(--bad)}
footer{text-align:center;padding:8px 0 24px;font-size:13px}
a{color:var(--pri)}
[hidden]{display:none!important}
</style></head><body><div class="w">
<header><img src="/logo.svg" alt=""><b>SharePou</b><small id="host"></small><span class="sp"></span>
<a id="disc" href="sharepou://disconnect" hidden data-i="disconnect"></a>
<button class="g" id="lang">فارسی</button></header>

<section id="pinv" class="card" hidden style="text-align:center">
 <h2 data-i="pinTitle"></h2><p class="mut" data-i="pinHint"></p>
 <p><input id="pin" class="t" inputmode="numeric" maxlength="6" autocomplete="off"></p>
 <p><button id="pinb" data-i="connect"></button></p><p class="err" id="pine"></p>
</section>

<div id="app" hidden>
 <section id="qrc" class="card" hidden>
  <h2 data-i="scanTitle"></h2>
  <div class="qr"><svg id="qrs" viewBox="0 0 10 10" shape-rendering="crispEdges"></svg>
   <div><div class="mut" data-i="pin"></div><div class="pin" id="pinv2"></div>
    <div id="chips"></div><small id="url"></small>
    <p><button class="g" id="rst" data-i="newPin"></button></p></div></div>
  <p class="mut" data-i="scanHint"></p><small data-i="fw"></small>
 </section>

 <section class="card">
  <h2 id="sendT"></h2>
  <div class="drop" id="drop"><button class="big" id="pick" data-i="choose"></button>
   <p class="mut" id="dh" data-i="dropHint" style="margin:10px 0 0"></p></div>
  <input type="file" id="fi" multiple hidden>
  <div id="ups"></div>
 </section>

 <section class="card"><h2 id="listT"></h2><div id="list"></div>
  <p id="clr" hidden><button class="g" data-i="clear" id="clrb"></button></p></section>

 <section id="recv" class="card" hidden><h2 data-i="received"></h2><div id="rlist"></div>
  <p><button class="g" id="openf" data-i="openFolder"></button></p></section>
</div>
<footer class="mut">SharePou <span id="ver"></span> · pouone.ir
 <span id="quitw" hidden> · <a href="#" id="quit" data-i="quit"></a></span></footer>
</div>
<script>
const T={en:{sub:"",pinTitle:"Enter PIN",pinHint:"Shown on the PC screen",connect:"Connect",wrong:"Wrong PIN",locked:"Too many tries. Wait a minute.",
toPC:"Send to PC",toPhone:"Send to phone",choose:"Choose files",dropHint:"or drop files here",fromPC:"From PC",shared:"Shared with phone",
none:"Nothing here yet",download:"Download",received:"Received on this PC",openFolder:"Open folder",show:"Show",remove:"Remove",clear:"Remove all",
scanTitle:"Connect your phone",scanHint:"Open SharePou on your phone and scan this code. Phone and PC must be on the same Wi-Fi, or the phone on this PC's hotspot.",
pin:"PIN",newPin:"New PIN (disconnect all)",fw:"If the phone cannot connect, allow SharePou in Windows Firewall (private networks).",quit:"Quit SharePou",
disconnect:"Disconnect",done:"Done",failed:"Failed",offline:"Connection lost"},
fa:{pinTitle:"رمز را وارد کنید",pinHint:"روی صفحهٔ کامپیوتر نمایش داده شده است",connect:"اتصال",wrong:"رمز اشتباه است",locked:"تلاش زیاد؛ یک دقیقه صبر کنید.",
toPC:"ارسال به کامپیوتر",toPhone:"ارسال به موبایل",choose:"انتخاب فایل",dropHint:"یا فایل‌ها را اینجا رها کنید",fromPC:"از کامپیوتر",shared:"فایل‌های اشتراکی برای موبایل",
none:"هنوز چیزی نیست",download:"دانلود",received:"دریافت‌شده روی این کامپیوتر",openFolder:"باز کردن پوشه",show:"نمایش",remove:"حذف",clear:"حذف همه",
scanTitle:"اتصال موبایل",scanHint:"برنامهٔ SharePou را روی موبایل باز کنید و این کد را اسکن کنید. موبایل و کامپیوتر باید به یک Wi-Fi وصل باشند، یا موبایل به هات‌اسپات همین کامپیوتر.",
pin:"رمز",newPin:"رمز جدید (قطع همهٔ اتصال‌ها)",fw:"اگر موبایل وصل نشد، در فایروال ویندوز اجازهٔ SharePou را بدهید (شبکه‌های خصوصی).",quit:"خروج از SharePou",
disconnect:"قطع اتصال",done:"انجام شد",failed:"ناموفق",offline:"ارتباط قطع شد"}};
const $=s=>document.querySelector(s);
let L="en",S=null,ip="",lastPin="",view="";
try{L=localStorage.getItem("sp-lang")||((navigator.language||"").startsWith("fa")?"fa":"en")}catch(e){L=(navigator.language||"").startsWith("fa")?"fa":"en"}
const t=k=>(T[L]&&T[L][k])||T.en[k]||k;
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=n=>n<1024?n+" B":n<1048576?(n/1024).toFixed(0)+" KB":n<1073741824?(n/1048576).toFixed(1)+" MB":(n/1073741824).toFixed(2)+" GB";
const post=(p,b)=>fetch(p,{method:"POST",headers:{"X-SP":"1","Content-Type":"application/json"},body:JSON.stringify(b||{})});

function lang(){
 document.documentElement.lang=L;document.documentElement.dir=L==="fa"?"rtl":"ltr";
 $("#lang").textContent=L==="fa"?"English":"فارسی";
 document.querySelectorAll("[data-i]").forEach(e=>e.textContent=t(e.dataset.i));
 if(S){$("#sendT").textContent=t(S.pc?"toPhone":"toPC");$("#listT").textContent=t(S.pc?"shared":"fromPC");renderLists()}
}
$("#lang").onclick=()=>{L=L==="fa"?"en":"fa";try{localStorage.setItem("sp-lang",L)}catch(e){}lang()};
if(/SharePouApp/.test(navigator.userAgent))$("#disc").hidden=false;

function show(v){view=v;$("#pinv").hidden=v!=="pin";$("#app").hidden=v!=="app"}

function renderLists(){
 if(!S)return;
 const l=$("#list");
 l.innerHTML=S.shared.length?S.shared.map((f,i)=>`<div class="it"><div class="n">${esc(f.name)}<small>${fmt(f.size)}</small></div>`+
  (S.pc?`<button class="g" data-rm="${i}">${t("remove")}</button>`:`<a class="btn" href="/dl/${encodeURIComponent(f.name)}" download>${t("download")}</a>`)+`</div>`).join(""):`<p class="mut">${t("none")}</p>`;
 $("#clr").hidden=!(S.pc&&S.shared.length);
 if(S.pc){const r=$("#rlist");
  r.innerHTML=S.inbox.length?S.inbox.map((f,i)=>`<div class="it"><div class="n">${esc(f.name)}<small>${fmt(f.size)}</small></div><button class="g" data-sh="${i}">${t("show")}</button></div>`).join(""):`<p class="mut">${t("none")}</p>`}
}
$("#list").onclick=e=>{const i=e.target.dataset.rm;if(i!==undefined){post("/api/remove",{name:S.shared[i].name}).then(refresh)}};
$("#rlist").onclick=e=>{const i=e.target.dataset.sh;if(i!==undefined)post("/api/open",{reveal:S.inbox[i].name})};
$("#clrb").onclick=()=>post("/api/clear").then(refresh);
$("#openf").onclick=()=>post("/api/open",{what:"inbox"});
$("#rst").onclick=()=>post("/api/reset").then(refresh);
$("#quit").onclick=e=>{e.preventDefault();post("/api/quit");document.body.innerHTML='<p style="text-align:center;margin-top:30vh">SharePou closed</p>'};

async function loadQR(){
 if(!S||!S.pc||!ip)return;
 $("#url").textContent="http://"+ip+":"+S.port;
 try{const r=await fetch("/api/qr?ip="+encodeURIComponent(ip));if(!r.ok)throw 0;const q=await r.json();
  $("#qrs").setAttribute("viewBox",`-2 -2 ${q.n+4} ${q.n+4}`);
  $("#qrs").innerHTML=`<rect x="-2" y="-2" width="${q.n+4}" height="${q.n+4}" fill="#fff"/><path d="${q.d}" fill="#000"/>`}catch(e){$("#qrs").innerHTML=""}
}
function chips(){$("#chips").innerHTML=S.addrs.map(a=>`<span class="chip${a===ip?" on":""}" data-ip="${a}">${a}</span>`).join("")}
$("#chips").onclick=e=>{if(e.target.dataset.ip){ip=e.target.dataset.ip;chips();loadQR()}};

async function refresh(){
 try{
  const r=await fetch("/api/state",{cache:"no-store"});
  if(r.status===401){show("pin");return}
  S=await r.json();
  $("#host").textContent=S.name;$("#ver").textContent=S.v;
  $("#qrc").hidden=!S.pc;$("#recv").hidden=!S.pc;$("#quitw").hidden=!S.pc;$("#dh").hidden=!!navigator.maxTouchPoints&&!S.pc;
  if(S.pc){
   $("#pinv2").textContent=S.pin;
   if(!S.addrs.includes(ip))ip=S.addrs[0]||"";
   if(S.pin!==lastPin||!$("#qrs").innerHTML){lastPin=S.pin;loadQR()}
   chips();
  }
  show("app");lang();
 }catch(e){}
}
setInterval(refresh,2500);refresh();

async function auth(){
 const r=await post("/api/auth",{pin:$("#pin").value.trim()});
 if(r.ok){$("#pine").textContent="";refresh()}else $("#pine").textContent=t(r.status===429?"locked":"wrong");
}
$("#pinb").onclick=auth;$("#pin").onkeydown=e=>{if(e.key==="Enter")auth()};

const Q=[];let busy=false;
function add(files){for(const f of files)Q.push(f);run()}
async function run(){if(busy)return;busy=true;while(Q.length)await up(Q.shift());busy=false}
function up(f){return new Promise(done=>{
 const row=document.createElement("div");row.className="up";row.innerHTML='<div class="n"></div><div class="b"><i></i></div><div class="s"></div>';
 row.firstChild.textContent=f.name;$("#ups").prepend(row);
 const bar=row.querySelector("i"),st=row.querySelector(".s"),t0=Date.now(),x=new XMLHttpRequest();
 x.open("POST","/upload"+(S&&S.pc?"?to=share":""));
 x.setRequestHeader("X-Name",encodeURIComponent(f.name));x.setRequestHeader("X-SP","1");
 x.upload.onprogress=e=>{if(e.lengthComputable){const p=e.loaded/e.total*100;bar.style.width=p+"%";st.textContent=Math.round(p)+"%  ·  "+fmt(e.loaded/((Date.now()-t0)/1000||1))+"/s"}};
 x.onload=()=>{if(x.status===200){bar.style.width="100%";row.classList.add("ok");st.textContent=t("done")}else{row.classList.add("bad");st.textContent=t("failed")+" ("+x.status+")";if(x.status===401)refresh()}refresh();done()};
 x.onerror=()=>{row.classList.add("bad");st.textContent=t("failed");done()};
 x.send(f)})}
$("#pick").onclick=()=>$("#fi").click();
$("#fi").onchange=e=>{add(e.target.files);e.target.value=""};
document.addEventListener("dragover",e=>{e.preventDefault();$("#drop").classList.add("on")});
document.addEventListener("dragleave",()=>$("#drop").classList.remove("on"));
document.addEventListener("drop",e=>{e.preventDefault();$("#drop").classList.remove("on");if(e.dataTransfer&&e.dataTransfer.files.length)add(e.dataTransfer.files)});
lang();
</script></body></html>
"""

if __name__ == "__main__":
    main()
