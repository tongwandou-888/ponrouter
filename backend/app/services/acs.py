"""go-acs 生命周期与 NBI 交互。

ACS 本体是 go-acs 静态二进制，本模块负责：
- 启动 / 停止 / 状态（real: systemd/init.d 管理；mock: 模拟状态）
- 通过 NBI(默认 :7557) 或本地 SQLite 拉取设备列表
- 归一化输出给前端

说明：go-acs 的北向 API 路径可能因版本不同，这里做了容错与降级：
优先 HTTP NBI，失败则回退到直接读取 go-acs 的 SQLite(acs.db)（同机部署时可读）。
"""
import os
import json
import time
import sqlite3
import subprocess
from . import httpc
from .. import config

MOCK_DEVICES = [
    {"serial": "HWTC12345678", "manufacturer": "Huawei", "model": "HG8145V5",
     "oui": "00259E", "data_model": "InternetGatewayDevice", "sw_version": "V5R019C30S050",
     "online": True, "optical_rx": "-19.3 dBm", "optical_tx": "2.1 dBm", "temp": "45℃",
     "wan_ip": "100.64.12.33", "last_inform": 0},
    {"serial": "ZTEG98765432", "manufacturer": "ZTE", "model": "F660",
     "oui": "34E0D7", "data_model": "InternetGatewayDevice", "sw_version": "V6.0.0P1N12",
     "online": True, "optical_rx": "-21.0 dBm", "optical_tx": "1.8 dBm", "temp": "41℃",
     "wan_ip": "100.64.12.34", "last_inform": 0},
    {"serial": "FHTT11223344", "manufacturer": "FiberHome", "model": "HG6543",
     "oui": "0C72D9", "data_model": "InternetGatewayDevice", "sw_version": "RP2602",
     "online": False, "optical_rx": "-25.6 dBm", "optical_tx": "0.0 dBm", "temp": "39℃",
     "wan_ip": "-", "last_inform": 0},
]


def _port_open(port, host="127.0.0.1"):
    import socket
    s = socket.socket()
    s.settimeout(1.0)
    try:
        return s.connect_ex((host, port)) == 0
    finally:
        s.close()


def service_status():
    if config.RUN_MODE == "mock":
        return {"running": True, "cwmp_port": config.ACS_CWMP_PORT,
                "panel_port": config.ACS_PANEL_PORT, "mode": "mock"}
    # real: 以 CWMP 监听端口为准（ACS 为本机 python3 轻量服务）
    running = _port_open(config.ACS_CWMP_PORT)
    return {"running": running, "cwmp_port": config.ACS_CWMP_PORT,
            "panel_port": config.ACS_PANEL_PORT, "mode": "real"}


def start():
    if config.RUN_MODE == "mock":
        return {"ok": True, "detail": "mock 模式：已模拟启动 go-acs"}
    r = subprocess.run(["/etc/init.d/acs", "start"], capture_output=True, text=True, timeout=30)
    return {"ok": r.returncode == 0, "detail": (r.stdout + r.stderr).strip()}


def stop():
    if config.RUN_MODE == "mock":
        return {"ok": True, "detail": "mock 模式：已模拟停止 go-acs"}
    r = subprocess.run(["/etc/init.d/acs", "stop"], capture_output=True, text=True, timeout=30)
    return {"ok": r.returncode == 0, "detail": (r.stdout + r.stderr).strip()}


def _nbi_base():
    return f"http://127.0.0.1:{config.ACS_PANEL_PORT}"


def list_devices():
    """拉取设备列表。同机部署：直接读 ACS SQLite（避免精简 Python 的 urllib/idna 问题）。"""
    if config.RUN_MODE == "mock":
        return MOCK_DEVICES

    dbp = os.environ.get("PONR_ACS_DB", "/var/lib/acs/acs.db")
    if os.path.exists(dbp):
        try:
            conn = sqlite3.connect(dbp)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM devices ORDER BY last_inform DESC").fetchall()
            conn.close()
            return [_normalize_sqlite(dict(x)) for x in rows]
        except Exception:
            pass

    # 兜底：尝试 NBI（正常情况下同机 SQLite 已足够）
    try:
        status, data = httpc.get(f"{_nbi_base()}/devices", timeout=5)
        if status == 200 and isinstance(data, list):
            return [_normalize_nbi(d) for d in data]
    except Exception:
        pass
    return []


def _normalize_nbi(d):
    return {
        "serial": d.get("serial") or d.get("_id", ""),
        "manufacturer": d.get("manufacturer", ""),
        "model": d.get("model", ""),
        "oui": d.get("oui", ""),
        "data_model": d.get("data_model", ""),
        "sw_version": d.get("sw_version", ""),
        "online": bool(d.get("online", False)),
        "optical_rx": d.get("optical_rx", ""),
        "optical_tx": d.get("optical_tx", ""),
        "temp": d.get("temp", ""),
        "wan_ip": d.get("wan_ip", ""),
        "last_inform": d.get("last_inform", 0),
    }


def _normalize_sqlite(d):
    return {
        "serial": d.get("serial", ""),
        "manufacturer": d.get("manufacturer", ""),
        "model": d.get("model", ""),
        "oui": d.get("oui", ""),
        "data_model": d.get("data_model", ""),
        "sw_version": d.get("sw_version", ""),
        "online": bool(d.get("online", 0)),
        "optical_rx": d.get("optical_rx", ""),
        "optical_tx": d.get("optical_tx", ""),
        "temp": d.get("temp", ""),
        "wan_ip": d.get("wan_ip", ""),
        "last_inform": d.get("last_inform", 0),
    }


def reboot(serial):
    if config.RUN_MODE == "mock":
        return {"ok": True, "detail": f"mock: 已向 {serial} 下发 Reboot"}
    # 同机部署：直接把 reboot 任务写入 ACS SQLite（轻量 ACS 的 NBI 也读这张表）
    dbp = os.environ.get("PONR_ACS_DB", "/var/lib/acs/acs.db")
    try:
        conn = sqlite3.connect(dbp)
        row = conn.execute("SELECT tasks FROM devices WHERE serial=?", (serial,)).fetchone()
        tasks = json.loads(row[0]) if row and row[0] else []
        tasks.append({"name": "reboot", "at": int(time.time())})
        conn.execute("UPDATE devices SET tasks=? WHERE serial=?", (json.dumps(tasks), serial))
        conn.commit()
        conn.close()
        return {"ok": True, "detail": f"已向 {serial} 下发 Reboot 任务（待 CPE 下次 Inform 拉取）"}
    except Exception as e:
        return {"ok": False, "detail": str(e)}
