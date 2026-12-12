# PON_Router

> 集成 **光猫 TR069 管理** 与 **OLT/ONU 管理** 的一体化光路由系统。
> 基于 OpenWrt 24.10，交付可启动 x86 ISO；纯开源、无授权费、无硬件绑定。

---

## 这是什么

一套可自行部署的 PON 网管路由系统，核心能力：

- **TR069 一键就绪**：选 VLAN → 自动建 DHCP 池 → dnsmasq 域名重定向劫持光猫 ACS 地址 → 拉起 go-acs，全程幂等可回滚。
- **光猫管理**：在线列表、光功率/温度、参数读写、重启、固件下发。
- **CPE 自动探测适配**：连上光猫自动遍历参数树，识别厂商/数据模型，用启发式规则定位光功率/WiFi/WAN/软件版本节点，生成适配草案，人工一键确认入库。半自动——机器干 90%，人做最后确认。
- **OLT/ONU 管理**：添加华为 OLT（Telnet/SSH）、注册命令模板预览、状态采集、与 TR069 联动（注册光猫时下发 TR069 模板）。
- **适配库**：内置华为/中兴/烽火模板 + 自定义添加 + 参数别名映射。

## 架构

```
ISO 交付（OpenWrt 24.10 x86-64）
  └─ 路由层：VLAN / DHCP / dnsmasq 重定向 / 防火墙 / LuCI
  └─ netmgmtd（纯标准库 Python 后端，:8088）
        ├─ TR069 网络编排（UCI）
        ├─ CPE 自动探测适配引擎
        ├─ OLT 管理引擎（paramiko/命令模板）
        └─ SQLite 存储
  └─ go-acs（TR069 ACS 引擎，:7547）
  └─ Web 控制台（原生 JS SPA）
```

## 快速开始（本机预览，无需 OpenWrt）

```bash
cd backend
pip install -r requirements.txt      # 仅本机开发需要；OpenWrt 上零依赖
PONR_RUN_MODE=mock python -m app.server
# 浏览器打开 http://127.0.0.1:8088  默认 admin / Admin@123
```

`mock` 模式下所有功能可操作，数据为模拟光猫/OLT，适合演示与联调。

## 构建 ISO

在任意 Linux x86-64（Debian/Ubuntu、VPS、CI、Docker）运行：

```bash
./build/build-iso.sh
```

产出 `build/out/ponrouter-x86-64.iso` 与 `.img.gz`。
- ISO：VMware / PVE / VirtualBox 直接挂载启动，或 `dd` 写 U 盘。
- IMG：`dd` 写盘，或 `qemu-img convert` 转 vmdk/qcow2。

**没有 Linux 机器？**
- Docker：`docker build -f build/Dockerfile -t ponrouter-build . && docker run --rm -v "$PWD/build/out:/src/build/out" ponrouter-build`
- GitHub Actions：推送代码后手动触发 `build-iso` workflow，产物从 Artifacts 下载。

依赖：`curl tar gzip xz-utils zstd make gawk unzip rsync bc`（脚本会提示缺什么）。

## 首次启动

1. 设备默认管理 IP `192.168.10.254`（可在 `/etc/uci-defaults/99-ponrouter` 改）。
2. 浏览器访问 `http://192.168.10.254:8088`。
3. 默认账号 `admin` / `Admin@123`，**首次登录后请立即改密**。
4. 进入「TR069 配置向导」→ 预览 → 试运行 → 应用，光猫即可被纳管。

## 目录结构

```
backend/app/
  config.py         配置
  db.py             SQLite（用户/设置/CPE/适配库/OLT/日志）
  server.py         ★ 纯标准库 HTTP 服务（OpenWrt 运行入口）
  main.py           FastAPI 版（本机开发可选）
  services/
    netorch.py      ★ UCI 网络编排（一键 TR069）
    probe.py        ★ CPE 自动探测适配引擎
    acs.py          go-acs 生命周期 + NBI 交互
    olt.py          OLT 管理引擎
    auth.py         鉴权
    httpc.py        纯标准库 HTTP 客户端
web/                Web 控制台（index.html / app.js / style.css）
packaging/openwrt/  opkg 包定义与 init 脚本
build/              build-iso.sh / Dockerfile / GitHub Actions
```

## 说明与边界

- 首版聚焦 TR069 主链路（按需求确认）；OLT 管理已具备连接管理、命令模板、注册预览与状态接口，真机批量下发可在二版扩展。
- 后端纯标准库实现，OpenWrt 上仅需 `python3 + python3-sqlite3`，无 pip 依赖。
- go-acs 为 AGPL-3.0；若对外提供修改版网络服务需开源。仅供管理自有设备。
- 光猫各厂商参数差异大，探测结果建议先在实验室验证再批量应用。

## 许可

本项目代码 AGPL-3.0。集成组件 go-acs（AGPL-3.0）、OpenWrt（GPL-2.0）遵循各自许可。
