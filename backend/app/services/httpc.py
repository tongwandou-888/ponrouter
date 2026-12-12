"""极简 HTTP 客户端（纯标准库 urllib），替代 httpx，保证 OpenWrt 上零 pip 依赖。"""
import json
import urllib.request
import urllib.error


def _request(method, url, data=None, timeout=8):
    headers = {"Content-Type": "application/json"}
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(raw)
            except Exception:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw
    except Exception as e:
        return 0, str(e)


def get(url, timeout=8):
    return _request("GET", url, None, timeout)


def post(url, data=None, timeout=8):
    return _request("POST", url, data, timeout)
