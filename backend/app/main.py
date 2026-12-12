"""PON_Router 后端主程序（FastAPI）。"""
import time
from fastapi import FastAPI, Request, HTTPException, Depends, Header
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import os

from . import config, db
from .services import auth, netorch, acs, probe, olt

app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _startup():
    db.init_db()


# ---------- 鉴权依赖 ----------
def current_user(authorization: str = Header(default="")):
    tok = authorization.replace("Bearer ", "").strip()
    u = auth.check_token(tok)
    if not u:
        raise HTTPException(status_code=401, detail="未登录或登录已过期")
    return u


# ---------- 请求模型 ----------
class LoginReq(BaseModel):
    username: str
    password: str


class ChangePassReq(BaseModel):
    old_password: str
    new_password: str


class ProvisionReq(BaseModel):
    vlan: int = config.DEFAULT_TR069_VLAN
    prefix_len: int = 24
    base: str = "192.168.46"
    acs_ip: str | None = None
    acs_port: int | None = None
    redirect_domain: str = "acs.ponrouter.local"
    dry_run: bool = True


class ProbeReq(BaseModel):
    serial: str
    manufacturer: str = ""


class AdapterReq(BaseModel):
    name: str
    vendor: str = ""
    model_pattern: str = ""
    oui_prefix: str = ""
    tr069_root: str = "InternetGatewayDevice"
    optical_rx_path: str = ""
    optical_tx_path: str = ""
    temp_path: str = ""
    sw_version_path: str = ""
    wan_ip_path: str = ""
    wifi_path: str = ""
    extra: str = "{}"


class OltReq(BaseModel):
    name: str
    host: str
    port: int = 23
    proto: str = "telnet"
    username: str = "root"
    password: str = "admin"


class RegisterReq(BaseModel):
    sn: str
    frame: int = 0
    slot: int = 0
    port: int = 1
    ont_id: int | None = None
    line_profile: int = 10
    srv_profile: int = 10
    user_vlan: int = 41
    svlan: int = 41


# ---------- 认证 ----------
@app.post("/api/login")
def login(req: LoginReq):
    u = auth.verify_password(req.username, req.password)
    if not u:
        db.audit(req.username, "login.fail", "")
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    tok = auth.issue_token(u)
    db.audit(req.username, "login.ok", "")
    return {"ok": True, "token": tok, "user": u}


@app.post("/api/logout")
def logout(authorization: str = Header(default="")):
    auth.revoke(authorization.replace("Bearer ", "").strip())
    return {"ok": True}


@app.post("/api/change_password")
def change_password(req: ChangePassReq, user=Depends(current_user)):
    u = auth.verify_password(user["username"], req.old_password)
    if not u:
        raise HTTPException(status_code=400, detail="原密码错误")
    auth.change_password(user["id"], req.new_password)
    db.audit(user["username"], "password.change", "")
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return user


# ---------- 仪表盘 ----------
@app.get("/api/dashboard")
def dashboard(user=Depends(current_user)):
    devs = acs.list_devices()
    online = sum(1 for d in devs if d.get("online"))
    offline = len(devs) - online
    st = acs.service_status()
    tr069 = netorch.get_tr069_status()
    olt_list = olt.list_olt()
    olt_online = sum(1 for o in olt_list if o.get("status") == "online")
    return {
        "cpe_total": len(devs),
        "cpe_online": online,
        "cpe_offline": offline,
        "acs": st,
        "tr069": tr069,
        "olt_total": len(olt_list),
        "olt_online": olt_online,
    }


# ---------- TR069 编排 ----------
@app.post("/api/tr069/provision")
def tr069_provision(req: ProvisionReq, user=Depends(current_user)):
    try:
        res = netorch.provision_tr069(
            vlan=req.vlan, prefix_len=req.prefix_len, base=req.base,
            acs_ip=req.acs_ip, acs_port=req.acs_port,
            redirect_domain=req.redirect_domain, dry_run=req.dry_run,
        )
        db.audit(user["username"], "tr069.provision",
                 f"vlan={req.vlan} dry_run={req.dry_run}")
        # 记录到 provision 表
        c = db.get_conn()
        p = res["plan"]
        c.execute("""INSERT INTO provision(ts,vlan,cidr,pool_start,pool_end,acs_ip,acs_port,
                    redirect_domain,status,detail) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                  (int(time.time()), req.vlan, p["cidr"], p["pool_start"], p["pool_end"],
                   res["acs_url"], req.acs_port or config.ACS_CWMP_PORT, req.redirect_domain,
                   "applied" if not req.dry_run else "dry_run", ""))
        c.commit()
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/tr069/rollback")
def tr069_rollback(user=Depends(current_user)):
    res = netorch.rollback_tr069()
    db.audit(user["username"], "tr069.rollback", "")
    return res


@app.get("/api/tr069/status")
def tr069_status(user=Depends(current_user)):
    return netorch.get_tr069_status()


@app.post("/api/tr069/plan")
def tr069_plan(req: ProvisionReq, user=Depends(current_user)):
    """仅做地址规划预览，不改系统。"""
    try:
        return netorch.plan_pool(req.vlan, req.prefix_len, req.base)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------- ACS 控制 ----------
@app.get("/api/acs/status")
def acs_status(user=Depends(current_user)):
    return acs.service_status()


@app.post("/api/acs/start")
def acs_start(user=Depends(current_user)):
    return acs.start()


@app.post("/api/acs/stop")
def acs_stop(user=Depends(current_user)):
    return acs.stop()


# ---------- CPE ----------
@app.get("/api/cpe")
def cpe_list(user=Depends(current_user)):
    return acs.list_devices()


@app.post("/api/cpe/{serial}/reboot")
def cpe_reboot(serial: str, user=Depends(current_user)):
    db.audit(user["username"], "cpe.reboot", serial)
    return acs.reboot(serial)


@app.post("/api/cpe/probe")
def cpe_probe(req: ProbeReq, user=Depends(current_user)):
    res = probe.probe(req.serial, req.manufacturer)
    db.audit(user["username"], "cpe.probe", req.serial)
    return res


# ---------- 适配库 ----------
@app.get("/api/adapters")
def adapters(user=Depends(current_user)):
    c = db.get_conn()
    return [dict(r) for r in c.execute("SELECT * FROM adapters ORDER BY id DESC").fetchall()]


@app.post("/api/adapters")
def adapter_add(req: AdapterReq, user=Depends(current_user)):
    c = db.get_conn()
    now = int(time.time())
    c.execute("""INSERT INTO adapters(name,vendor,model_pattern,oui_prefix,tr069_root,
               optical_rx_path,optical_tx_path,temp_path,sw_version_path,wan_ip_path,wifi_path,
               extra,builtin,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (req.name, req.vendor, req.model_pattern, req.oui_prefix, req.tr069_root,
               req.optical_rx_path, req.optical_tx_path, req.temp_path, req.sw_version_path,
               req.wan_ip_path, req.wifi_path, req.extra, 0, now, now))
    c.commit()
    db.audit(user["username"], "adapter.add", req.name)
    return {"ok": True, "id": c.execute("SELECT last_insert_rowid() id").fetchone()["id"]}


@app.delete("/api/adapters/{aid}")
def adapter_del(aid: int, user=Depends(current_user)):
    c = db.get_conn()
    row = c.execute("SELECT builtin FROM adapters WHERE id=?", (aid,)).fetchone()
    if row and row["builtin"]:
        raise HTTPException(status_code=400, detail="内置适配不可删除")
    c.execute("DELETE FROM adapters WHERE id=?", (aid,))
    c.commit()
    return {"ok": True}


# ---------- OLT ----------
@app.get("/api/olt")
def olt_list_api(user=Depends(current_user)):
    return olt.list_olt()


@app.post("/api/olt")
def olt_add_api(req: OltReq, user=Depends(current_user)):
    return olt.add_olt(req.name, req.host, req.port, req.proto, req.username, req.password)


@app.delete("/api/olt/{oid}")
def olt_del_api(oid: int, user=Depends(current_user)):
    return olt.delete_olt(oid)


@app.post("/api/olt/{oid}/test")
def olt_test_api(oid: int, user=Depends(current_user)):
    return olt.test_connection(oid)


@app.get("/api/olt/ont/pending")
def olt_pending(user=Depends(current_user)):
    return olt.mock_ont_list()


@app.post("/api/olt/register/preview")
def olt_register_preview(req: RegisterReq, user=Depends(current_user)):
    return {"commands": olt.render_register_commands(
        req.sn, req.frame, req.slot, req.port, req.ont_id,
        req.line_profile, req.srv_profile, req.user_vlan, req.svlan)}


# ---------- 系统 ----------
@app.get("/api/system/info")
def system_info(user=Depends(current_user)):
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "run_mode": config.RUN_MODE,
        "acs_cwmp_port": config.ACS_CWMP_PORT,
    }


@app.get("/api/audit")
def audit_log(user=Depends(current_user), limit: int = 100):
    c = db.get_conn()
    rows = c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# ---------- 静态前端 ----------
WEB_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "web")
if os.path.isdir(WEB_DIR):
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


@app.get("/")
def root():
    idx = os.path.join(WEB_DIR, "index.html")
    if os.path.exists(idx):
        return FileResponse(idx)
    return JSONResponse({"app": config.APP_NAME, "version": config.APP_VERSION})
