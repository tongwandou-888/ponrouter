"""PON_Router 纯标准库 HTTP 服务（OpenWrt 部署用，零第三方依赖）。

与 main.py(FastAPI) 功能一致，仅依赖 python3 标准库：
  http.server + json + sqlite3 + urllib
可直接在 OpenWrt 上以 python3 运行，无需 pip 安装任何包。

启动：python3 -m app.server   （默认 0.0.0.0:8088）
"""
import os
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import socketserver

from . import config, db
from .services import auth, netorch, acs, probe, olt

_HERE = os.path.dirname(__file__)
# 兼容两种布局：源码树 backend/app -> ../../web；镜像部署 /usr/lib/ponrouter/app -> ../web
WEB_DIR = os.path.join(_HERE, "..", "web")
if not os.path.isdir(WEB_DIR):
    WEB_DIR = os.path.join(_HERE, "..", "..", "web")


class SafeHTTPServer(ThreadingHTTPServer):
    """绕过 HTTPServer.server_bind 内的 socket.getfqdn()。
    精简 OpenWrt Python 缺少 encodings.idna，getfqdn 会抛 LookupError。"""
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host if host and host not in ("0.0.0.0", "::", "") else "localhost"
        self.server_port = port


def _j(obj, status=200):
    return status, json.dumps(obj, ensure_ascii=False).encode("utf-8")


class Router:
    """极简路由表：method + 正则 -> handler(db, params, body, user)"""

    def __init__(self):
        self.routes = []

    def add(self, method, pattern, handler, need_auth=True):
        self.routes.append((method, re.compile("^" + pattern + "$"), handler, need_auth))

    def match(self, method, path):
        for m, rx, h, na in self.routes:
            mm = rx.match(path)
            if mm and m == method:
                return h, mm.groupdict(), na
        return None, None, None


R = Router()


# ---------- 认证 ----------
def h_login(params, q, body, user):
    u = auth.verify_password(body.get("username", ""), body.get("password", ""))
    if not u:
        db.audit(body.get("username", ""), "login.fail", "")
        return _j({"detail": "用户名或密码错误"}, 401)
    tok = auth.issue_token(u)
    db.audit(u["username"], "login.ok", "")
    return _j({"ok": True, "token": tok, "user": u})


def h_logout(params, q, body, user):
    return _j({"ok": True})


def h_me(params, q, body, user):
    return _j(user or {})


def h_change_password(params, q, body, user):
    u = auth.verify_password(user["username"], body.get("old_password", ""))
    if not u:
        return _j({"detail": "原密码错误"}, 400)
    auth.change_password(u["id"], body.get("new_password", ""))
    return _j({"ok": True})


# ---------- 仪表盘 ----------
def h_dashboard(params, q, body, user):
    devs = acs.list_devices()
    online = sum(1 for d in devs if d.get("online"))
    st = acs.service_status()
    tr069 = netorch.get_tr069_status()
    ol = olt.list_olt()
    return _j({
        "cpe_total": len(devs), "cpe_online": online, "cpe_offline": len(devs) - online,
        "acs": st, "tr069": tr069,
        "olt_total": len(ol), "olt_online": sum(1 for o in ol if o.get("status") == "online"),
    })


def h_sysinfo(params, q, body, user):
    return _j({"app": config.APP_NAME, "version": config.APP_VERSION,
               "run_mode": config.RUN_MODE, "acs_cwmp_port": config.ACS_CWMP_PORT})


# ---------- TR069 ----------
def h_plan(params, q, body, user):
    try:
        return _j(netorch.plan_pool(int(body.get("vlan", 46)), int(body.get("prefix_len", 24)),
                                    body.get("base", "192.168.46")))
    except Exception as e:
        return _j({"detail": str(e)}, 400)


def h_provision(params, q, body, user):
    try:
        res = netorch.provision_tr069(
            vlan=int(body.get("vlan", 46)), prefix_len=int(body.get("prefix_len", 24)),
            base=body.get("base", "192.168.46"), acs_ip=body.get("acs_ip"),
            acs_port=body.get("acs_port"), redirect_domain=body.get("redirect_domain", "acs.ponrouter.local"),
            dry_run=body.get("dry_run", True))
        c = db.get_conn()
        p = res["plan"]
        c.execute("""INSERT INTO provision(ts,vlan,cidr,pool_start,pool_end,acs_ip,acs_port,
                    redirect_domain,status,detail) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                  (int(time.time()), p["vlan"], p["cidr"], p["pool_start"], p["pool_end"],
                   res["acs_url"], body.get("acs_port") or config.ACS_CWMP_PORT,
                   body.get("redirect_domain", ""), "applied" if not body.get("dry_run", True) else "dry_run", ""))
        c.commit()
        db.audit(user["username"], "tr069.provision", f"vlan={p['vlan']}")
        return _j(res)
    except Exception as e:
        return _j({"detail": str(e)}, 400)


def h_tr069_rollback(params, q, body, user):
    return _j(netorch.rollback_tr069())


def h_tr069_status(params, q, body, user):
    return _j(netorch.get_tr069_status())


# ---------- ACS ----------
def h_acs_status(params, q, body, user):
    return _j(acs.service_status())


def h_acs_start(params, q, body, user):
    return _j(acs.start())


def h_acs_stop(params, q, body, user):
    return _j(acs.stop())


# ---------- CPE ----------
def h_cpe_list(params, q, body, user):
    return _j(acs.list_devices())


def h_cpe_reboot(params, q, body, user):
    db.audit(user["username"], "cpe.reboot", params["serial"])
    return _j(acs.reboot(params["serial"]))


def h_cpe_probe(params, q, body, user):
    return _j(probe.probe(body.get("serial", ""), body.get("manufacturer", "")))


# ---------- 适配库 ----------
def h_adapters(params, q, body, user):
    c = db.get_conn()
    return _j([dict(r) for r in c.execute("SELECT * FROM adapters ORDER BY id DESC").fetchall()])


def h_adapter_add(params, q, body, user):
    c = db.get_conn()
    now = int(time.time())
    c.execute("""INSERT INTO adapters(name,vendor,model_pattern,oui_prefix,tr069_root,
               optical_rx_path,optical_tx_path,temp_path,sw_version_path,wan_ip_path,wifi_path,
               extra,builtin,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (body.get("name", ""), body.get("vendor", ""), body.get("model_pattern", ""),
               body.get("oui_prefix", ""), body.get("tr069_root", "InternetGatewayDevice"),
               body.get("optical_rx_path", ""), body.get("optical_tx_path", ""),
               body.get("temp_path", ""), body.get("sw_version_path", ""),
               body.get("wan_ip_path", ""), body.get("wifi_path", ""),
               body.get("extra", "{}"), 0, now, now))
    c.commit()
    return _j({"ok": True, "id": c.execute("SELECT last_insert_rowid() id").fetchone()["id"]})


def h_adapter_del(params, q, body, user):
    c = db.get_conn()
    row = c.execute("SELECT builtin FROM adapters WHERE id=?", (int(params["aid"]),)).fetchone()
    if row and row["builtin"]:
        return _j({"detail": "内置适配不可删除"}, 400)
    c.execute("DELETE FROM adapters WHERE id=?", (int(params["aid"]),))
    c.commit()
    return _j({"ok": True})


# ---------- OLT ----------
def h_olt_list(params, q, body, user):
    return _j(olt.list_olt())


def h_olt_add(params, q, body, user):
    return _j(olt.add_olt(body.get("name", ""), body.get("host", ""),
                          int(body.get("port", 23)), body.get("proto", "telnet"),
                          body.get("username", "root"), body.get("password", "")))


def h_olt_del(params, q, body, user):
    return _j(olt.delete_olt(int(params["oid"])))


def h_olt_test(params, q, body, user):
    return _j(olt.test_connection(int(params["oid"])))


def h_olt_pending(params, q, body, user):
    return _j(olt.mock_ont_list())


def h_olt_register_preview(params, q, body, user):
    return _j({"commands": olt.render_register_commands(
        body.get("sn", ""), int(body.get("frame", 0)), int(body.get("slot", 0)),
        int(body.get("port", 1)), body.get("ont_id"),
        int(body.get("line_profile", 10)), int(body.get("srv_profile", 10)),
        int(body.get("user_vlan", 41)), int(body.get("svlan", 41)))})


# ---------- 日志 ----------
def h_audit(params, q, body, user):
    c = db.get_conn()
    limit = int(q.get("limit", ["100"])[0])
    return _j([dict(r) for r in c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()])


# 注册路由
R.add("POST", r"/api/login", h_login, False)
R.add("POST", r"/api/logout", h_logout, False)
R.add("GET", r"/api/me", h_me)
R.add("GET", r"/api/system/info", h_sysinfo)
R.add("POST", r"/api/change_password", h_change_password)
R.add("GET", r"/api/dashboard", h_dashboard)
R.add("POST", r"/api/tr069/plan", h_plan)
R.add("POST", r"/api/tr069/provision", h_provision)
R.add("POST", r"/api/tr069/rollback", h_tr069_rollback)
R.add("GET", r"/api/tr069/status", h_tr069_status)
R.add("GET", r"/api/acs/status", h_acs_status)
R.add("POST", r"/api/acs/start", h_acs_start)
R.add("POST", r"/api/acs/stop", h_acs_stop)
R.add("GET", r"/api/cpe", h_cpe_list)
R.add("POST", r"/api/cpe/(?P<serial>[^/]+)/reboot", h_cpe_reboot)
R.add("POST", r"/api/cpe/probe", h_cpe_probe)
R.add("GET", r"/api/adapters", h_adapters)
R.add("POST", r"/api/adapters", h_adapter_add)
R.add("DELETE", r"/api/adapters/(?P<aid>\d+)", h_adapter_del)
R.add("GET", r"/api/olt", h_olt_list)
R.add("POST", r"/api/olt", h_olt_add)
R.add("DELETE", r"/api/olt/(?P<oid>\d+)", h_olt_del)
R.add("POST", r"/api/olt/(?P<oid>\d+)/test", h_olt_test)
R.add("GET", r"/api/olt/ont/pending", h_olt_pending)
R.add("POST", r"/api/olt/register/preview", h_olt_register_preview)
R.add("GET", r"/api/audit", h_audit)


class Handler(BaseHTTPRequestHandler):
    server_version = "PONRouter/0.1"

    def log_message(self, fmt, *args):
        pass  # 静默，避免刷屏

    def _auth_user(self):
        tok = self.headers.get("Authorization", "").replace("Bearer ", "").strip()
        return auth.check_token(tok) if tok else None

    def _send(self, status, payload, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(payload)

    def _serve_static(self, path):
        if path == "/" or path == "":
            path = "/index.html"
        # 安全：防目录穿越
        rel = path.lstrip("/").replace("..", "")
        fp = os.path.join(WEB_DIR, rel)
        if not os.path.isfile(fp):
            return self._send(404, b"Not Found", "text/plain")
        ctype = "text/html"
        if fp.endswith(".css"):
            ctype = "text/css"
        elif fp.endswith(".js"):
            ctype = "application/javascript"
        elif fp.endswith(".svg"):
            ctype = "image/svg+xml"
        with open(fp, "rb") as f:
            self._send(200, f.read(), ctype)

    def _dispatch(self, method):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or (not path.startswith("/api")):
            return self._serve_static(path)
        # 读 body
        body = {}
        clen = int(self.headers.get("Content-Length", 0) or 0)
        if clen > 0:
            try:
                body = json.loads(self.rfile.read(clen).decode("utf-8"))
            except Exception:
                body = {}
        q = parse_qs(parsed.query)
        handler, params, need_auth = R.match(method, path)
        if not handler:
            return self._send(404, json.dumps({"detail": "not found"}).encode(), "application/json")
        user = self._auth_user()
        if need_auth and not user:
            return self._send(401, json.dumps({"detail": "未登录或登录已过期"}).encode(), "application/json")
        try:
            status, payload = handler(params, q, body, user)
            self._send(status, payload, "application/json")
        except Exception as e:
            self._send(500, json.dumps({"detail": str(e)}, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type,Authorization")
        self.end_headers()


def main():
    db.init_db()
    srv = SafeHTTPServer((config.HOST, config.PORT), Handler)
    print(f"[PON_Router] listening on {config.HOST}:{config.PORT} mode={config.RUN_MODE}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
