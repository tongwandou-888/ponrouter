#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轻量 CWMP/TR-069 ACS 服务（零第三方依赖，兼容 OpenWrt python3-light）。

- :7547  接收 CPE 的 Inform / 后续 SOAP 请求，落地设备信息到 SQLite
- :7557  北向 API：GET /devices、POST /devices/<serial>/tasks
- SOAP 解析用正则，不依赖 xml（精简 Python 无该模块）
"""
import os
import re
import json
import time
import sqlite3
import threading
import socketserver
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB_PATH = os.environ.get("PONR_ACS_DB", "/var/lib/acs/acs.db")
CWMP_PORT = int(os.environ.get("PONR_ACS_CWMP_PORT", "7547"))
NBI_PORT = int(os.environ.get("PONR_ACS_PANEL_PORT", "7557"))

SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
CWMP_NS = "urn:dmtf-org:service:tr-069:1.0"
INFORM_RESPONSE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<soap:Envelope xmlns:soap="%s" xmlns:cwmp="%s">'
    '<soap:Body><cwmp:InformResponse><MaxEnvelopes>1</MaxEnvelopes>'
    '</cwmp:InformResponse></soap:Body></soap:Envelope>'
) % (SOAP_NS, CWMP_NS)


def init_db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS devices (
        serial TEXT PRIMARY KEY,
        manufacturer TEXT DEFAULT '', model TEXT DEFAULT '', oui TEXT DEFAULT '',
        data_model TEXT DEFAULT '', sw_version TEXT DEFAULT '', online INTEGER DEFAULT 1,
        optical_rx TEXT DEFAULT '', optical_tx TEXT DEFAULT '', temp TEXT DEFAULT '',
        wan_ip TEXT DEFAULT '', last_inform INTEGER DEFAULT 0, tasks TEXT DEFAULT '[]'
    )""")
    conn.commit()
    conn.close()


def _tag(body, name):
    """提取 <name>value</name>（允许命名空间前缀），返回首个非空值。"""
    m = re.search(r"<(?:[A-Za-z_][\w.-]*:)?%s\b[^>]*>\s*([^<]*?)\s*</(?:[A-Za-z_][\w.-]*:)?%s\s*>"
                  % (re.escape(name), re.escape(name)), body, re.S)
    return m.group(1).strip() if m and m.group(1).strip() else ""


def parse_inform(body):
    dev = {
        "serial":       _tag(body, "SerialNumber"),
        "manufacturer": _tag(body, "Manufacturer"),
        "model":        _tag(body, "ModelName"),
        "oui":          _tag(body, "OUI"),
        "data_model":   "InternetGatewayDevice" if "InternetGatewayDevice" in body else "Device",
        "sw_version":   _tag(body, "SoftwareVersion"),
        "optical_rx": "", "optical_tx": "", "temp": "", "wan_ip": "",
    }
    for m in re.finditer(r"<(?:[\w.-]*:)?Name\b[^>]*>\s*([^<]*?)\s*</(?:[\w.-]*:)?Name\s*>"
                         r"\s*<(?:[\w.-]*:)?Value\b[^>]*>\s*([^<]*?)\s*</(?:[\w.-]*:)?Value\s*>",
                         body, re.S):
        name, value = m.group(1).strip(), m.group(2).strip()
        low = name.lower()
        if low.endswith(".modelname") and not dev["model"]:
            dev["model"] = value
        elif low.endswith(".softwareversion") and not dev["sw_version"]:
            dev["sw_version"] = value
        elif "externalipaddress" in low and not dev["wan_ip"]:
            dev["wan_ip"] = value
        elif "optical" in low and "rx" in low and not dev["optical_rx"]:
            dev["optical_rx"] = value
        elif "optical" in low and "tx" in low and not dev["optical_tx"]:
            dev["optical_tx"] = value
        elif "temperature" in low and not dev["temp"]:
            dev["temp"] = value
    return dev


def save_device(dev):
    if not dev.get("serial"):
        return
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""INSERT INTO devices
        (serial, manufacturer, model, oui, data_model, sw_version, online,
         optical_rx, optical_tx, temp, wan_ip, last_inform, tasks)
        VALUES (?,?,?,?,?,?,1,?,?,?,?,?,'[]')
        ON CONFLICT(serial) DO UPDATE SET
          manufacturer=excluded.manufacturer, model=excluded.model, oui=excluded.oui,
          data_model=excluded.data_model, sw_version=excluded.sw_version,
          online=1, optical_rx=excluded.optical_rx, optical_tx=excluded.optical_tx,
          temp=excluded.temp, wan_ip=excluded.wan_ip, last_inform=excluded.last_inform""",
        (dev["serial"], dev["manufacturer"], dev["model"], dev["oui"],
         dev["data_model"], dev["sw_version"], dev["optical_rx"],
         dev["optical_tx"], dev["temp"], dev["wan_ip"], int(time.time())))
    conn.commit()
    conn.close()


class SafeServer(ThreadingHTTPServer):
    """绕过 HTTPServer.server_bind 内的 getfqdn（精简 Python 缺 idna）。"""
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host if host and host not in ("0.0.0.0", "::", "") else "localhost"
        self.server_port = port


class CWMPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        body = self.rfile.read(n) if n else b""
        text = body.decode("utf-8", "replace")
        is_inform = bool(re.search(r"<(?:[\w.-]*:)?Inform\b", text))
        if is_inform:
            save_device(parse_inform(text))
            payload = INFORM_RESPONSE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", 'text/xml; charset="utf-8"')
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_GET(self):
        payload = b"PON_Router ACS (CWMP) OK"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        pass


class NBIHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _json(self, obj, status=200):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.split("?")[0] == "/devices":
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM devices ORDER BY last_inform DESC").fetchall()
            conn.close()
            self._json([dict(r) for r in rows])
        else:
            self._json({"ok": True, "app": "PON_Router ACS NBI", "db": DB_PATH})

    def do_POST(self):
        m = re.match(r"^/devices/([^/]+)/tasks/?", self.path)
        if not m:
            self._json({"ok": False, "detail": "not found"}, 404)
            return
        serial = m.group(1)
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        body = self.rfile.read(n).decode("utf-8", "replace") if n else "{}"
        try:
            task = json.loads(body)
        except ValueError:
            task = {"name": "raw"}
        conn = sqlite3.connect(DB_PATH)
        row = conn.execute("SELECT tasks FROM devices WHERE serial=?", (serial,)).fetchone()
        tasks = json.loads(row[0]) if row and row[0] else []
        tasks.append({"name": task.get("name", "reboot"), "at": int(time.time())})
        conn.execute("UPDATE devices SET tasks=? WHERE serial=?", (json.dumps(tasks), serial))
        conn.commit()
        conn.close()
        self._json({"ok": True, "serial": serial, "task": task.get("name", "reboot")})

    def log_message(self, fmt, *args):
        pass


def serve():
    init_db()
    cwmp = SafeServer(("0.0.0.0", CWMP_PORT), CWMPHandler)
    nbi = SafeServer(("0.0.0.0", NBI_PORT), NBIHandler)
    print("[acs] CWMP :%d  NBI :%d  DB %s" % (CWMP_PORT, NBI_PORT, DB_PATH), flush=True)
    threading.Thread(target=nbi.serve_forever, daemon=True).start()
    cwmp.serve_forever()


if __name__ == "__main__":
    serve()
