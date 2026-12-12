"""CPE 自动探测适配引擎（半自动模式）。

流程：
1. 从 ACS 获取该 CPE 的参数树（real: NBI /devices/{serial}/parameters；mock: 内置模拟树）
2. 依据 manufacturer / OUI / 参数前缀 判定厂商与数据模型(TR-098/181)
3. 用启发式规则在参数树中定位关键节点：光功率、温度、软件版本、WAN IP、WiFi
4. 生成"适配草案"（draft），附置信度与命中证据，供人工一键确认入库

半自动设计：引擎负责 90% 的机械工作（遍历 + 猜测 + 证据），人负责最后确认。
"""
import re
from . import acs

# ---- 厂商特征 ----
VENDOR_HINTS = {
    "Huawei": {"oui": ["00259E", "00E0FC", "781DBA"], "prefix": ["X_HW_", "X_GponInterafceConfig"]},
    "ZTE": {"oui": ["34E0D7", "5C50D9", "9C8ECD"], "prefix": ["X_ZTE", "X_ZTE-COM"]},
    "FiberHome": {"oui": ["0C72D9", "5CE0C5", "9C2EA1"], "prefix": ["X_FH", "X_CT-COM"]},
    "Nokia": {"oui": ["D8FE8F"], "prefix": ["X_ALU", "X_CT-COM"]},
}

# ---- 关键节点语义匹配规则（按优先级）----
KEY_RULES = {
    "optical_rx": [
        r"(?i)(rxpower|rx_power|receivepower|optical.*rx)$",
        r"(?i)rx.*power",
    ],
    "optical_tx": [
        r"(?i)(txpower|tx_power|transmitpower|optical.*tx)$",
        r"(?i)tx.*power",
    ],
    "temp": [
        r"(?i)(transceivertemperature|temperature|temp)$",
    ],
    "sw_version": [
        r"(?i)deviceinfo\.softwareversion$",
        r"(?i)softwareversion$",
    ],
    "wan_ip": [
        r"(?i)wanipconnection\.\d+\.externalipaddress$",
        r"(?i)externalipaddress$",
        r"(?i).*wan.*ipaddress$",
    ],
    "wifi": [
        r"(?i)wlanconfiguration(\.\d+\.ssid)?$",
        r"(?i)wifi.*ssid",
    ],
}


def _mock_tree(serial):
    """构造贴近真机的模拟参数树，按 SN 前缀模拟不同厂商，便于演示自动识别。"""
    s = (serial or "").upper()
    if s.startswith("ZTE"):
        return {
            "InternetGatewayDevice.DeviceInfo.Manufacturer": "ZTE",
            "InternetGatewayDevice.DeviceInfo.ModelName": "F660",
            "InternetGatewayDevice.DeviceInfo.SoftwareVersion": "V6.0.0P1N12",
            "InternetGatewayDevice.DeviceInfo.SerialNumber": serial,
            "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress": "100.64.12.34",
            "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.SSID": "ZTE-Home",
            "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_OpticalIf.RXPower": "-21.0",
            "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_OpticalIf.TXPower": "1.8",
            "InternetGatewayDevice.WANDevice.1.X_ZTE-COM_OpticalIf.TransceiverTemperature": "41",
        }
    if s.startswith("FH"):
        return {
            "InternetGatewayDevice.DeviceInfo.Manufacturer": "FiberHome",
            "InternetGatewayDevice.DeviceInfo.ModelName": "HG6543",
            "InternetGatewayDevice.DeviceInfo.SoftwareVersion": "RP2602",
            "InternetGatewayDevice.DeviceInfo.SerialNumber": serial,
            "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress": "-",
            "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.SSID": "FH-WiFi",
            "InternetGatewayDevice.WANDevice.1.X_FH_Optical.RXPower": "-25.6",
            "InternetGatewayDevice.WANDevice.1.X_FH_Optical.TXPower": "0.0",
            "InternetGatewayDevice.WANDevice.1.X_FH_Optical.Temperature": "39",
        }
    # 默认华为
    return {
        "InternetGatewayDevice.DeviceInfo.Manufacturer": "Huawei",
        "InternetGatewayDevice.DeviceInfo.ModelName": "HG8145V5",
        "InternetGatewayDevice.DeviceInfo.SoftwareVersion": "V5R019C30S050",
        "InternetGatewayDevice.DeviceInfo.SerialNumber": serial,
        "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1.WANIPConnection.1.ExternalIPAddress": "100.64.12.33",
        "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.SSID": "CMCC-Home",
        "InternetGatewayDevice.LANDevice.1.WLANConfiguration.1.Enable": "1",
        "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.RXPower": "-19.3",
        "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.TXPower": "2.1",
        "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.TransceiverTemperature": "45",
        "InternetGatewayDevice.WANDevice.1.X_GponInterafceConfig.OnlineDuration": "86400",
    }


def fetch_parameter_tree(serial):
    """获取参数树（key->value）。real 走 NBI；失败/mock 用模拟树。"""
    if acs.config.RUN_MODE != "mock":
        try:
            from . import httpc
            status, data = httpc.get(f"{acs._nbi_base()}/devices/{serial}/parameters", timeout=15)
            if status == 200 and isinstance(data, dict):
                return data
        except Exception:
            pass
    return _mock_tree(serial)


def _guess_vendor(tree, hw_manu=""):
    """依据 manufacturer + OUI + 参数前缀判厂商。"""
    manu = (hw_manu or tree.get("InternetGatewayDevice.DeviceInfo.Manufacturer", "")
            or tree.get("Device.DeviceInfo.Manufacturer", ""))
    for v, hint in VENDOR_HINTS.items():
        if v.lower() in str(manu).lower():
            return v, "manufacturer 命中"
    joined = " ".join(tree.keys())
    for v, hint in VENDOR_HINTS.items():
        for p in hint["prefix"]:
            if p in joined:
                return v, f"参数前缀 {p} 命中"
    return "Unknown", "未匹配到已知厂商特征"


def _detect_data_model(tree):
    """依据参数树前缀判定数据模型。

    注意：'InternetGatewayDevice.' 内部也含 'Device.'，必须按"以某前缀开头"独立计数，
    不能用子串 count，否则会误判。
    """
    igd = sum(1 for k in tree if k.startswith("InternetGatewayDevice."))
    dev = sum(1 for k in tree if k.startswith("Device."))
    if igd >= dev:
        return "TR-098 (InternetGatewayDevice)"
    return "TR-181 (Device)"


def _match_node(tree, patterns):
    """按规则在参数树里找节点，返回 (path, value, 命中的规则)。"""
    keys = sorted(tree.keys(), key=len)  # 短路径优先，避免误匹配深层
    for pat in patterns:
        rx = re.compile(pat)
        for k in keys:
            if rx.search(k):
                v = tree[k]
                # 光功率类做单位归一
                if "power" in k.lower() and re.match(r"^-?\d+(\.\d+)?$", str(v)):
                    v = f"{v} dBm"
                elif "temperature" in k.lower() or k.lower().endswith("temp"):
                    if re.match(r"^-?\d+(\.\d+)?$", str(v)):
                        v = f"{v}℃"
                return k, v, pat
    return None, None, None


def probe(serial, hw_manu=""):
    """对单个 CPE 执行探测，返回适配草案。"""
    tree = fetch_parameter_tree(serial)
    vendor, vendor_reason = _guess_vendor(tree, hw_manu)
    data_model = _detect_data_model(tree)

    found = {}
    evidence = {}
    for field, patterns in KEY_RULES.items():
        path, val, rule = _match_node(tree, patterns)
        found[field] = path
        if path:
            evidence[field] = {"path": path, "value": val, "rule": rule, "confidence": 0.9}
        else:
            evidence[field] = {"path": None, "value": None, "rule": None, "confidence": 0.0}

    # 置信度：命中字段数 / 总字段
    hit = sum(1 for v in found.values() if v)
    confidence = round(hit / len(KEY_RULES), 2)

    draft = {
        "name": f"{vendor} {tree.get('InternetGatewayDevice.DeviceInfo.ModelName', 'Auto')} (自动探测)",
        "vendor": vendor,
        "model_pattern": tree.get("InternetGatewayDevice.DeviceInfo.ModelName", "*"),
        "oui_prefix": "",
        "tr069_root": "InternetGatewayDevice" if "TR-098" in data_model else "Device",
        "optical_rx_path": found["optical_rx"],
        "optical_tx_path": found["optical_tx"],
        "temp_path": found["temp"],
        "sw_version_path": found["sw_version"],
        "wan_ip_path": found["wan_ip"],
        "wifi_path": found["wifi"],
    }

    return {
        "serial": serial,
        "vendor": vendor,
        "vendor_reason": vendor_reason,
        "data_model": data_model,
        "param_count": len(tree),
        "confidence": confidence,
        "draft": draft,
        "evidence": evidence,
    }
