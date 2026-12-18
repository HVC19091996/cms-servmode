"""
server.py - Heartbeat + Admin server cho SERVICE MODE (CMS Diagnostic) - bản ONLINE.

Thiết kế để chạy trên Render.com (hoặc bất kỳ host nào):
- Lắng nghe cổng theo biến môi trường PORT (Render tự cấp).
- Danh sách cấp phép lưu NGAY TRONG GITHUB (clients.json) -> không mất khi server
  ngủ / restart. Server đọc/ghi qua GitHub API bằng token để ở phía server.
- Máy chạy CMS gọi POST /heartbeat (ký HMAC-SHA256 + timestamp) -> tự hiện lên admin.
- Trang admin / cần đăng nhập bằng mật khẩu (ADMIN_PASSWORD) để bật/tắt.

BIẾN MÔI TRƯỜNG (đặt trên Render):
  ADMIN_PASSWORD   mật khẩu đăng nhập trang admin            (bắt buộc)
  SERVMODE_SECRET  secret HMAC, phải khớp CMS ServiceModeGate (mặc định đã có)
  GH_TOKEN         GitHub token (fine-grained, quyền Contents: Read/Write) (bắt buộc để lưu)
  GH_REPO          "owner/repo"  vd  hovancuong/cms-servmode               (bắt buộc để lưu)
  GH_BRANCH        nhánh, mặc định main
  GH_PATH          đường dẫn file, mặc định clients.json
Nếu không đặt GH_* -> lưu tạm trên đĩa (sẽ mất khi restart; chỉ để test local).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

log = logging.getLogger("cms_servmode_online")

PORT = int(os.environ.get("PORT", "8787"))
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin")
SHARED_SECRET = os.environ.get("SERVMODE_SECRET", "CMS_SERVMODE_shared_secret_v1_32b!")
CLOCK_SKEW = 90

GH_TOKEN = os.environ.get("GH_TOKEN", "")
GH_REPO = os.environ.get("GH_REPO", "")
GH_BRANCH = os.environ.get("GH_BRANCH", "main")
GH_PATH = os.environ.get("GH_PATH", "clients.json")

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_PATH = os.path.join(HERE, "clients.json")

_LOCK = threading.Lock()
SEEN: dict[str, dict] = {}       # machine_id -> {hostname,last,granted}
_GH_SHA = None                   # sha file hiện tại trên GitHub (để update)

DEFAULT_DB = {"clients": {}, "default_when_unknown": {"enabled": False}}


# ---------------- Lưu trữ: GitHub hoặc local ----------------
def _gh_api(method, body=None):
    url = f"https://api.github.com/repos/{GH_REPO}/contents/{GH_PATH}"
    if method == "GET":
        url += f"?ref={GH_BRANCH}"
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {GH_TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "cms-servmode")
    data = json.dumps(body).encode() if body is not None else None
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, data=data, timeout=15) as r:
        return json.loads(r.read().decode())


def load_db() -> dict:
    global _GH_SHA
    if GH_TOKEN and GH_REPO:
        try:
            j = _gh_api("GET")
            _GH_SHA = j.get("sha")
            content = base64.b64decode(j.get("content", "")).decode("utf-8")
            return json.loads(content) if content.strip() else dict(DEFAULT_DB)
        except urllib.error.HTTPError as e:
            if e.code == 404:  # file chưa tồn tại -> tạo mới khi save
                _GH_SHA = None
                return dict(DEFAULT_DB)
            log.error("GitHub load loi: %s", e)
            raise
    # local fallback
    if not os.path.exists(LOCAL_PATH):
        with open(LOCAL_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_DB, f, ensure_ascii=False, indent=2)
    with open(LOCAL_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_db(db: dict) -> None:
    global _GH_SHA
    if GH_TOKEN and GH_REPO:
        content = base64.b64encode(json.dumps(db, ensure_ascii=False, indent=2).encode()).decode()
        body = {"message": "update clients.json", "content": content, "branch": GH_BRANCH}
        if _GH_SHA:
            body["sha"] = _GH_SHA
        j = _gh_api("PUT", body)
        _GH_SHA = j.get("content", {}).get("sha", _GH_SHA)
        return
    with open(LOCAL_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)


def set_client(machine_id, enabled, name=None):
    with _LOCK:
        db = load_db()
        clients = db.setdefault("clients", {})
        entry = clients.get(machine_id, {})
        entry["enabled"] = bool(enabled)
        if name is not None:
            entry["name"] = name
        elif "name" not in entry:
            entry["name"] = SEEN.get(machine_id, {}).get("hostname", "")
        clients[machine_id] = entry
        save_db(db)


def sign(body: bytes, ts: str) -> str:
    return hmac.new(SHARED_SECRET.encode(), ts.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()


# ---------------- Trang admin ----------------
ADMIN_HTML = r"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>CMS Service Mode - Admin</title>
<style>
 body{font-family:Segoe UI,Arial,sans-serif;background:#0E1626;color:#E6ECF7;margin:0;padding:24px}
 h1{font-size:20px;margin:0 0 4px}.sub{color:#8793B0;margin:0 0 18px;font-size:13px}
 .card{background:#162238;border:1px solid #273655;border-radius:12px;padding:16px;margin-bottom:18px}
 h2{font-size:15px;margin:0 0 12px;color:#FFCB45}
 table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #243354;font-size:14px}
 th{color:#8793B0;font-weight:600;font-size:12px}code{font-family:Consolas,monospace;color:#FFCB45}
 .on{color:#34D399;font-weight:700}.off{color:#F87171;font-weight:700}
 button{border:0;border-radius:7px;padding:7px 14px;font-weight:600;cursor:pointer;color:#fff}
 .grant{background:#16A34A}.revoke{background:#DC2626}.muted{color:#64748B;font-size:12px}
 input{background:#0E1626;border:1px solid #30406E;color:#E6ECF7;border-radius:6px;padding:8px 10px;font-size:14px}
 .empty{color:#64748B;font-style:italic;padding:8px 10px}#login{max-width:340px}
</style></head><body>
<h1>CMS Service Mode — Quản lý quyền</h1><p class="sub">Đăng nhập admin để bật/tắt theo Machine ID.</p>
<div class="card" id="login"><h2>Đăng nhập admin</h2>
 <input id="pw" type="password" placeholder="Mật khẩu admin" style="width:100%;margin-bottom:10px">
 <button class="grant" onclick="doLogin()">Đăng nhập</button>
 <div id="loginerr" class="off" style="margin-top:8px"></div></div>
<div id="app" style="display:none">
 <div class="card"><h2>Máy mới check-in (chưa cấp quyền)</h2>
  <table id="tnew"><thead><tr><th>Machine ID</th><th>Tên máy</th><th>Lần cuối</th><th></th></tr></thead><tbody></tbody></table></div>
 <div class="card"><h2>Danh sách đã cấu hình</h2>
  <table id="tcli"><thead><tr><th>Machine ID</th><th>Tên</th><th>Trạng thái</th><th>Online</th><th></th></tr></thead><tbody></tbody></table>
  <button class="revoke" style="background:#334155;margin-top:10px" onclick="logout()">Đăng xuất</button></div>
</div>
<script>
var PW=sessionStorage.getItem('pw')||'';
function hdr(){return {'X-Admin-Password':PW,'Content-Type':'application/json'};}
function ago(t){if(!t)return'-';var s=Math.floor(Date.now()/1000)-t;if(s<60)return s+'s';if(s<3600)return Math.floor(s/60)+'ph';return Math.floor(s/3600)+'h';}
function esc(x){return (x||'').replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
async function doLogin(){PW=document.getElementById('pw').value;var r=await fetch('/admin/data',{headers:hdr()});
 if(r.status===401){document.getElementById('loginerr').textContent='Sai mật khẩu';return;}
 sessionStorage.setItem('pw',PW);document.getElementById('login').style.display='none';document.getElementById('app').style.display='block';load();}
function logout(){sessionStorage.removeItem('pw');location.reload();}
async function set(id,en,name){await fetch('/admin/set',{method:'POST',headers:hdr(),body:JSON.stringify({machine_id:id,enabled:en,name:name})});load();}
async function load(){var r=await fetch('/admin/data',{headers:hdr()});if(r.status===401){logout();return;}var d=await r.json();
 var nb=document.querySelector('#tnew tbody');nb.innerHTML='';
 var news=d.seen.filter(function(s){return !(s.id in d.clients);});
 if(!news.length)nb.innerHTML='<tr><td class="empty" colspan=4>Chưa có máy lạ nào check-in.</td></tr>';
 news.forEach(function(s){var tr=document.createElement('tr');
  tr.innerHTML='<td><code>'+esc(s.id)+'</code></td><td>'+esc(s.hostname)+'</td><td class="muted">'+ago(s.last)+' trước</td>'+
  '<td><button class="grant" onclick="set(\''+s.id+'\',true,\''+esc(s.hostname)+'\')">Cấp quyền</button></td>';nb.appendChild(tr);});
 var cb=document.querySelector('#tcli tbody');cb.innerHTML='';var ids=Object.keys(d.clients);
 if(!ids.length)cb.innerHTML='<tr><td class="empty" colspan=5>Chưa có máy nào.</td></tr>';
 ids.forEach(function(id){var c=d.clients[id];var seen=d.seenMap[id];var en=!!c.enabled;var tr=document.createElement('tr');
  tr.innerHTML='<td><code>'+esc(id)+'</code></td><td>'+esc(c.name||'')+'</td>'+
  '<td class="'+(en?'on':'off')+'">'+(en?'ĐANG BẬT':'đã tắt')+'</td>'+
  '<td class="muted">'+(seen?ago(seen.last)+' trước':'chưa thấy')+'</td>'+
  '<td>'+(en?'<button class="revoke" onclick="set(\''+id+'\',false)">Tắt</button>':'<button class="grant" onclick="set(\''+id+'\',true)">Bật</button>')+'</td>';
  cb.appendChild(tr);});}
if(PW){document.getElementById('login').style.display='none';document.getElementById('app').style.display='block';load();}
setInterval(function(){if(document.getElementById('app').style.display!=='none')load();},5000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    server_version = "CMSServModeOnline/1.0"

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

    def _html(self, html):
        data = html.encode()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

    def log_message(self, fmt, *a): log.info("%s - %s", self.address_string(), fmt % a)

    def _is_admin(self):
        return hmac.compare_digest(self.headers.get("X-Admin-Password", ""), ADMIN_PASSWORD)

    def do_GET(self):
        p = urlparse(self.path).path
        if p in ("/", "/admin"): self._html(ADMIN_HTML)
        elif p == "/health": self._json(200, {"ok": True, "time": int(time.time())})
        elif p == "/admin/data":
            if not self._is_admin(): self._json(401, {"error": "unauthorized"}); return
            db = load_db()
            seen = [{"id": k, "hostname": v.get("hostname", ""), "last": v.get("last", 0)}
                    for k, v in sorted(SEEN.items(), key=lambda x: -x[1].get("last", 0))]
            self._json(200, {"clients": db.get("clients", {}), "seen": seen, "seenMap": SEEN})
        else: self._json(404, {"error": "not_found"})

    def _body(self):
        n = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(n) if n else b""

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/admin/set":
            if not self._is_admin(): self._json(401, {"error": "unauthorized"}); return
            try: d = json.loads(self._body().decode() or "{}")
            except Exception: d = {}
            mid = (d.get("machine_id") or "").strip()
            if not mid: self._json(400, {"error": "missing machine_id"}); return
            set_client(mid, bool(d.get("enabled")), d.get("name"))
            log.info("ADMIN set %s enabled=%s", mid, bool(d.get("enabled")))
            self._json(200, {"ok": True})
        elif p == "/heartbeat":
            self._heartbeat()
        else: self._json(404, {"error": "not_found"})

    def _heartbeat(self):
        body = self._body()
        ts = self.headers.get("X-OTP-Timestamp", ""); ck = self.headers.get("X-OTP-Client-Key", "")
        sig = self.headers.get("X-OTP-Signature", "")
        try: tv = int(ts)
        except ValueError: self._json(400, {"access": "denied", "reason": "bad_timestamp"}); return
        if abs(time.time() - tv) > CLOCK_SKEW: self._json(401, {"access": "denied", "reason": "clock_skew"}); return
        if not hmac.compare_digest(sign(body, ts), sig):
            self._json(401, {"access": "denied", "reason": "bad_signature"}); return
        try: payload = json.loads(body.decode() or "{}")
        except Exception: payload = {}
        db = load_db(); entry = db.get("clients", {}).get(ck)
        granted = bool(entry.get("enabled")) if entry else bool(db.get("default_when_unknown", {}).get("enabled"))
        SEEN[ck] = {"hostname": payload.get("hostname", ""), "last": int(time.time()), "granted": granted}
        log.info("Heartbeat %s host=%r granted=%s", ck, payload.get("hostname"), granted)
        self._json(200, {"access": "granted" if granted else "denied", "server_time": int(time.time())})


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    if ADMIN_PASSWORD == "admin": log.warning("DANG DUNG ADMIN_PASSWORD mac dinh 'admin' - doi ngay!")
    if not (GH_TOKEN and GH_REPO): log.warning("Chua cau hinh GH_TOKEN/GH_REPO -> luu LOCAL (mat khi restart).")
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    log.info("Server online chay o cong %d. Admin: /  Heartbeat: /heartbeat", PORT)
    try: httpd.serve_forever()
    except KeyboardInterrupt: httpd.shutdown()


if __name__ == "__main__":
    main()
