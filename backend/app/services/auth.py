"""鉴权：Token（内存 HMAC）与会话校验。轻量实现，无外部依赖。"""
import hmac
import hashlib
import time
import secrets
import base64
from .. import db

SECRET = secrets.token_hex(32)  # 进程级密钥，重启后 token 失效（可接受）
TOKEN_TTL = 12 * 3600

_users = {}  # token -> {user, exp}


def verify_password(username, password):
    c = db.get_conn()
    r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not r:
        return None
    calc = hashlib.sha256((r["salt"] + password).encode()).hexdigest()
    if hmac.compare_digest(calc, r["pass_hash"]):
        return {"id": r["id"], "username": r["username"], "role": r["role"],
                "must_change": bool(r["must_change"])}
    return None


def issue_token(user):
    tok = secrets.token_urlsafe(32)
    _users[tok] = {"user": user, "exp": time.time() + TOKEN_TTL}
    return tok


def check_token(tok):
    e = _users.get(tok)
    if not e:
        return None
    if e["exp"] < time.time():
        _users.pop(tok, None)
        return None
    return e["user"]


def revoke(tok):
    _users.pop(tok, None)


def change_password(user_id, new_pass):
    c = db.get_conn()
    salt = secrets.token_hex(8)
    calc = hashlib.sha256((salt + new_pass).encode()).hexdigest()
    c.execute("UPDATE users SET pass_hash=?, salt=?, must_change=0 WHERE id=?", (calc, salt, user_id))
    c.commit()
    return True
