"""OLT/ONU 管理引擎（首版：连接管理 + 命令模板骨架 + mock）。

real 模式用 paramiko 走 Telnet/SSH 连华为 OLT，Jinja 渲染命令模板下发。
首版聚焦 TR069 主链路，OLT 交互保留完整接口与模板结构，便于二版扩展。
"""
import time
import json
from .. import config, db

try:
    import paramiko  # noqa
    _HAS_PARAMIKO = True
except Exception:
    _HAS_PARAMIKO = False


# 华为 OLT 命令模板（GPON 光猫注册）
CMD_TEMPLATES = {
    "discover_ont": "display ont autofind all",
    "register_ont": [
        "interface gpon {frame}/{slot}",
        "ont confirm {port} {ont_id} sn-auth {sn} omci ont-lineprofile-id {line_profile} ont-srvprofile-id {srv_profile}",
        "ont port native-vlan {port} {ont_id} eth 1 vlan {user_vlan}",
        "quit",
        "service-port vlan {svlan} gpon {frame}/{slot}/{port} ont {ont_id} gemport 1 "
        "multi-service user-vlan {user_vlan} tag-transform translate",
    ],
    "save": "save",
}


def list_olt():
    c = db.get_conn()
    rows = c.execute("SELECT * FROM olt ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.pop("password", None)  # 不回传密码
        out.append(d)
    return out


def add_olt(name, host, port=23, proto="telnet", username="root", password="admin"):
    c = db.get_conn()
    c.execute("INSERT INTO olt(name,host,port,proto,username,password,status,last_check,extra) "
              "VALUES(?,?,?,?,?,?,?,?,?)",
              (name, host, port, proto, username, password, "unknown", 0, "{}"))
    c.commit()
    db.audit("admin", "olt.add", f"{name} {host}:{port}")
    return {"ok": True, "id": c.execute("SELECT last_insert_rowid() id").fetchone()["id"]}


def delete_olt(olt_id):
    c = db.get_conn()
    c.execute("DELETE FROM olt WHERE id=?", (olt_id,))
    c.commit()
    return {"ok": True}


def test_connection(olt_id):
    c = db.get_conn()
    row = c.execute("SELECT * FROM olt WHERE id=?", (olt_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "OLT 不存在"}
    if config.RUN_MODE == "mock":
        return {"ok": True, "detail": f"mock: {row['host']}:{row['port']} 连通（模拟）", "latency_ms": 12}
    if not _HAS_PARAMIKO:
        return {"ok": False, "detail": "paramiko 未安装"}
    try:
        t0 = time.time()
        if row["proto"] == "ssh":
            cli = paramiko.SSHClient()
            cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            cli.connect(row["host"], port=row["port"], username=row["username"],
                        password=row["password"], timeout=8)
            cli.close()
        else:
            # Telnet 用 paramiko 的 telnet 不支持，改用 socket 探测
            import socket
            s = socket.create_connection((row["host"], row["port"]), timeout=8)
            s.close()
        return {"ok": True, "detail": "连接成功", "latency_ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "detail": str(e)}


def render_register_commands(sn, frame=0, slot=0, port=1, ont_id=None, line_profile=10,
                             srv_profile=10, user_vlan=41, svlan=41):
    """渲染注册命令（供预览/dry-run）。"""
    cmds = []
    for line in CMD_TEMPLATES["register_ont"]:
        cmds.append(line.format(frame=frame, slot=slot, port=port,
                                ont_id=ont_id or "<自动>", sn=sn,
                                line_profile=line_profile, srv_profile=srv_profile,
                                user_vlan=user_vlan, svlan=svlan))
    return cmds


def mock_ont_list():
    """mock: 未注册 ONT 列表。"""
    return [
        {"sn": "485754431234ABCD", "model": "HG8145V5", "port": "0/1/1", "state": "unregistered"},
        {"sn": "48575443ABCDEF01", "model": "HG8245", "port": "0/1/2", "state": "unregistered"},
    ]
