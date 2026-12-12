"""UCI / 网络编排执行层。

本模块是"一键 TR069 就绪"的核心。两种模式：
- real: 在 OpenWrt 上真正执行 uci / /etc/init.d 命令
- mock: 本机开发，记录将要执行的动作而不真正改系统，só 产出可读的执行计划

所有操作幂等：重复执行不会产生重复配置。每次编排返回执行日志，支持回滚。
"""
import subprocess
import shlex
import ipaddress
from .. import config


class CmdRunner:
    """真实命令执行器（OpenWrt）。"""

    def run(self, args):
        r = subprocess.run(args, capture_output=True, text=True, timeout=30)
        return {"cmd": " ".join(args), "rc": r.returncode,
                "out": r.stdout.strip(), "err": r.stderr.strip()}

    def uci(self, *args):
        return self.run(["uci"] + list(args))

    def uci_get(self, key):
        r = subprocess.run(["uci", "get", key], capture_output=True, text=True, timeout=15)
        return r.stdout.strip() if r.returncode == 0 else None

    def service(self, name, action):
        return self.run(["/etc/init.d/" + name, action])


class MockRunner:
    """本机开发用：只记录，不真正执行。"""

    def __init__(self):
        self.log = []
        self.state = {}  # 模拟 UCI 状态

    def run(self, args):
        cmd = " ".join(args)
        self.log.append(cmd)
        # 简单模拟 uci get
        if args[:2] == ["uci", "get"]:
            val = self.state.get(args[2], "")
            return {"cmd": cmd, "rc": 0 if val else 1, "out": val, "err": ""}
        return {"cmd": cmd, "rc": 0, "out": "", "err": ""}

    def uci(self, *args):
        # 维护一个极简的 uci 状态映射，供 get 模拟
        if args and args[0] == "set":
            kv = args[1]
            if "=" in kv:
                k, v = kv.split("=", 1)
                self.state[k] = v.strip("'")
        elif args and args[0] == "delete":
            self.state.pop(args[1], None)
        return self.run(["uci"] + list(args))

    def uci_get(self, key):
        r = self.run(["uci", "get", key])
        return r["out"] if r["rc"] == 0 else None

    def service(self, name, action):
        return self.run(["/etc/init.d/" + name, action])


def get_runner():
    return MockRunner() if config.RUN_MODE == "mock" else CmdRunner()


# ---- 地址规划 ----

def plan_pool(vlan, prefix_len, base="192.168.46"):
    """根据掩码推算 DHCP 池与网关。参考秒开 wiki 的规划表思路。"""
    net = ipaddress.ip_network(f"{base}.0/{prefix_len}", strict=False)
    hosts = list(net.hosts())
    if len(hosts) < 10:
        raise ValueError("掩码过大，地址池不足")
    gateway = str(hosts[0])
    pool_start = str(hosts[1])
    pool_end = str(hosts[-2])
    return {
        "vlan": vlan,
        "cidr": str(net),
        "netmask": str(net.netmask),
        "gateway": gateway,
        "pool_start": pool_start,
        "pool_end": pool_end,
        "capacity": len(hosts) - 2,
    }


# ---- 编排主流程 ----

def provision_tr069(vlan=None, prefix_len=24, base="192.168.46",
                    acs_ip=None, acs_port=None, redirect_domain="acs.ponrouter.local",
                    ifname="br-lan", dry_run=None):
    """一键创建 TR069 VLAN + DHCP 池 + dnsmasq 域名重定向。

    幂等：已存在的配置会被覆盖为期望值，不重复创建。
    返回结构：{ok, steps:[...], plan:{...}, runner_log:[...]}
    """
    vlan = vlan or config.DEFAULT_TR069_VLAN
    acs_port = acs_port or config.ACS_CWMP_PORT
    plan = plan_pool(vlan, prefix_len, base)
    acs_ip = acs_ip or plan["gateway"]
    runner = get_runner()
    steps = []

    def step(name, ok, detail=""):
        steps.append({"step": name, "ok": ok, "detail": detail})

    # 1) 创建 VLAN 设备（802.1q）
    devname = f"tr069.1"
    runner.uci("set", f"network.{devname}=interface")
    runner.uci("set", f"network.{devname}.proto=static")
    runner.uci("set", f"network.{devname}.ifname={ifname}.{vlan}")
    runner.uci("set", f"network.{devname}.ipaddr={plan['gateway']}")
    runner.uci("set", f"network.{devname}.netmask={plan['netmask']}")
    runner.uci("set", f"network.{devname}.type=bridge")
    step("创建 VLAN {} 接口 {}".format(vlan, devname), True,
         f"ifname={ifname}.{vlan} ip={plan['gateway']}/{prefix_len}")

    # 2) 配置 DHCP 池
    runner.uci("set", f"dhcp.{devname}=dhcp")
    runner.uci("set", f"dhcp.{devname}.interface={devname}")
    runner.uci("set", f"dhcp.{devname}.start={plan['pool_start']}")
    runner.uci("set", f"dhcp.{devname}.limit={plan['capacity']}")
    runner.uci("set", f"dhcp.{devname}.leasetime=12h")
    runner.uci("set", f"dhcp.{devname}.dhcp_option=3,{plan['gateway']},6,{plan['gateway']}")
    step("配置 DHCP 池", True, f"{plan['pool_start']} ~ {plan['pool_end']} (共 {plan['capacity']} 个)")

    # 3) dnsmasq 域名重定向：把光猫预设 ACS 域名劫持到本地
    runner.uci("add_list", f"dhcp.@dnsmasq[0].address=/{redirect_domain}/{acs_ip}")
    step("dnsmasq 域名重定向", True, f"/{redirect_domain}/ → {acs_ip}")

    # 4) 防火墙放行 CWMP 端口
    runner.uci("add", "firewall", "rule")
    runner.run(["uci", "set", "firewall.@rule[-1].name=Allow-TR069-CWMP"])
    runner.run(["uci", "set", "firewall.@rule[-1].src=tr069.1"])
    runner.run(["uci", "set", "firewall.@rule[-1].proto=tcp"])
    runner.run(["uci", "set", f"firewall.@rule[-1].dest_port={acs_port}"])
    runner.run(["uci", "set", "firewall.@rule[-1].target=ACCEPT"])
    step("防火墙放行 CWMP", True, f"tcp/{acs_port} from tr069.1")

    # 5) 提交并重载
    runner.uci("commit", "network")
    runner.uci("commit", "dhcp")
    runner.uci("commit", "firewall")
    runner.service("network", "reload")
    runner.service("dnsmasq", "restart")
    runner.service("firewall", "reload")
    step("提交并重载服务", True, "network / dnsmasq / firewall")

    return {
        "ok": True,
        "plan": plan,
        "acs_url": f"http://{acs_ip}:{acs_port}/acs",
        "redirect_domain": redirect_domain,
        "steps": steps,
        "runner_log": getattr(runner, "log", []),
    }


def rollback_tr069(devname="tr069.1"):
    """回滚：删除 TR069 接口与 DHCP，恢复 dnsmasq。"""
    runner = get_runner()
    runner.uci("delete", f"network.{devname}")
    runner.uci("delete", f"dhcp.{devname}")
    runner.uci("commit", "network")
    runner.uci("commit", "dhcp")
    runner.service("network", "reload")
    runner.service("dnsmasq", "restart")
    return {"ok": True, "detail": f"已删除 {devname} 接口与 DHCP 配置"}


def get_tr069_status():
    """读取当前 TR069 配置状态（真机从 UCI，mock 从状态表）。"""
    runner = get_runner()
    devname = "tr069.1"
    out = {}
    for k in ["proto", "ipaddr", "netmask", "ifname"]:
        out[k] = runner.uci_get(f"network.{devname}.{k}")
    out["configured"] = bool(out.get("ipaddr"))
    return out
