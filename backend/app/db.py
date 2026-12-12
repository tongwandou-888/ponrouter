"""SQLite 存储层：账号、配置、CPE 缓存、适配库、操作日志。"""
import sqlite3
import os
import time
import hashlib
import json
from . import config

_conn = None


def get_conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
    return _conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    pass_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    must_change INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS cpe (
    serial TEXT PRIMARY KEY,
    manufacturer TEXT,
    model TEXT,
    oui TEXT,
    data_model TEXT,
    sw_version TEXT,
    last_inform INTEGER,
    online INTEGER DEFAULT 0,
    optical_rx TEXT,
    optical_tx TEXT,
    temp TEXT,
    wan_ip TEXT,
    adapter_id INTEGER,
    raw TEXT
);
CREATE TABLE IF NOT EXISTS adapters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    vendor TEXT,
    model_pattern TEXT,
    oui_prefix TEXT,
    tr069_root TEXT,
    optical_rx_path TEXT,
    optical_tx_path TEXT,
    temp_path TEXT,
    sw_version_path TEXT,
    wan_ip_path TEXT,
    wifi_path TEXT,
    extra TEXT,
    builtin INTEGER DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS olt (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    port INTEGER DEFAULT 23,
    proto TEXT DEFAULT 'telnet',
    username TEXT,
    password TEXT,
    status TEXT DEFAULT 'unknown',
    last_check INTEGER,
    extra TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    user TEXT,
    action TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS provision (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts INTEGER NOT NULL,
    vlan INTEGER,
    cidr TEXT,
    pool_start TEXT,
    pool_end TEXT,
    acs_ip TEXT,
    acs_port INTEGER,
    redirect_domain TEXT,
    status TEXT,
    detail TEXT
);
"""


def init_db():
    c = get_conn()
    c.executescript(SCHEMA)
    c.commit()
    _seed_admin()
    _seed_adapters()


def _hash(passwd, salt):
    return hashlib.sha256((salt + passwd).encode()).hexdigest()


def _seed_admin():
    c = get_conn()
    row = c.execute("SELECT COUNT(*) n FROM users").fetchone()
    if row["n"] == 0:
        import secrets
        salt = secrets.token_hex(8)
        c.execute(
            "INSERT INTO users(username,pass_hash,salt,role,must_change,created_at) VALUES(?,?,?,?,?,?)",
            (config.DEFAULT_ADMIN_USER, _hash(config.DEFAULT_ADMIN_PASS, salt), salt, "admin", 1, int(time.time())),
        )
        c.commit()


BUILTIN_ADAPTERS = [
    {
        "name": "华为 HG8145V5 / HG8245 系列 (TR-098)",
        "vendor": "Huawei",
        "model_pattern": "HG8*",
        "oui_prefix": "00259E,00E0FC,781DBA",
        "tr069_root": "InternetGatewayDevice",
        "optical_rx_path": "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.RXPower",
        "optical_tx_path": "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.TXPower",
        "temp_path": "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.TransceiverTemperature",
        "sw_version_path": "InternetGatewayDevice.DeviceInfo.SoftwareVersion",
        "wan_ip_path": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress",
        "wifi_path": "InternetGatewayDevice.LANDevice.1.WLANConfiguration",
    },
    {
        "name": "华为 V271-20 / FTTR (TR-098)",
        "vendor": "Huawei",
        "model_pattern": "V271*",
        "oui_prefix": "00259E,00E0FC",
        "tr069_root": "InternetGatewayDevice",
        "optical_rx_path": "InternetGatewayDevice.X_HW_Optical.RXPower",
        "optical_tx_path": "InternetGatewayDevice.X_HW_Optical.TXPower",
        "temp_path": "InternetGatewayDevice.X_HW_Optical.Temperature",
        "sw_version_path": "InternetGatewayDevice.DeviceInfo.SoftwareVersion",
        "wan_ip_path": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress",
        "wifi_path": "InternetGatewayDevice.LANDevice.1.WLANConfiguration",
    },
    {
        "name": "中兴 F660 / F760 (TR-098)",
        "vendor": "ZTE",
        "model_pattern": "F6*",
        "oui_prefix": "34E0D7,5C50D9,9C8ECD",
        "tr069_root": "InternetGatewayDevice",
        "optical_rx_path": "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_OpticalIf.RXPower",
        "optical_tx_path": "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_OpticalIf.TXPower",
        "temp_path": "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_OpticalIf.TransceiverTemperature",
        "sw_version_path": "InternetGatewayDevice.DeviceInfo.SoftwareVersion",
        "wan_ip_path": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress",
        "wifi_path": "InternetGatewayDevice.LANDevice.1.WLANConfiguration",
    },
    {
        "name": "烽火 HG6543 / AN5506 (TR-098)",
        "vendor": "FiberHome",
        "model_pattern": "HG65*,AN55*",
        "oui_prefix": "0C72D9,5CE0C5,9C2EA1",
        "tr069_root": "InternetGatewayDevice",
        "optical_rx_path": "InternetGatewayDevice.WANDevice.1.X_FH_Optical.RXPower",
        "optical_tx_path": "InternetGatewayDevice.WANDevice.1.X_FH_Optical.TXPower",
        "temp_path": "InternetGatewayDevice.WANDevice.1.X_FH_Optical.Temperature",
        "sw_version_path": "InternetGatewayDevice.DeviceInfo.SoftwareVersion",
        "wan_ip_path": "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress",
        "wifi_path": "InternetGatewayDevice.LANDevice.1.WLANConfiguration",
    },
]


def _seed_adapters():
    c = get_conn()
    row = c.execute("SELECT COUNT(*) n FROM adapters WHERE builtin=1").fetchone()
    if row["n"] >= len(BUILTIN_ADAPTERS):
        return
    now = int(time.time())
    for a in BUILTIN_ADAPTERS:
        exist = c.execute("SELECT id FROM adapters WHERE name=?", (a["name"],)).fetchone()
        if exist:
            continue
        c.execute(
            """INSERT INTO adapters(name,vendor,model_pattern,oui_prefix,tr069_root,
               optical_rx_path,optical_tx_path,temp_path,sw_version_path,wan_ip_path,wifi_path,
               extra,builtin,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (a["name"], a["vendor"], a["model_pattern"], a["oui_prefix"], a["tr069_root"],
             a["optical_rx_path"], a["optical_tx_path"], a["temp_path"], a["sw_version_path"],
             a["wan_ip_path"], a["wifi_path"], "{}", 1, now, now),
        )
    c.commit()


def audit(user, action, detail=""):
    c = get_conn()
    c.execute("INSERT INTO audit_log(ts,user,action,detail) VALUES(?,?,?,?)",
              (int(time.time()), user, action, detail))
    c.commit()


def get_setting(key, default=None):
    c = get_conn()
    r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key, value):
    c = get_conn()
    c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
              (key, value))
    c.commit()
