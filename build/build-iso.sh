#!/usr/bin/env bash
#
# PON_Router 一键 ISO 构建脚本
# ------------------------------------------------------------
# 在任意 Linux x86-64 环境（Debian/Ubuntu 本机、VPS、CI、Docker）运行：
#   ./build/build-iso.sh
# 产出：
#   build/out/ponrouter-x86-64.iso        （可启动安装/体验 ISO）
#   build/out/ponrouter-x86-64.img.gz     （磁盘镜像，dd 写盘 / VM 直用，保底产物）
#
# 原理：OpenWrt ImageBuilder + files overlay，无需编译 SDK。
#   - 后端（纯标准库 Python）、Web、启动脚本 → files/ 打进镜像
#   - go-acs 静态二进制 → 自动下载
#   - python3 等依赖 → PACKAGES 列表安装
#   - ISO：通过 CONFIG_TARGET_IMAGES_ISO 打开（OpenWrt x86 默认不产 ISO）
# ------------------------------------------------------------
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"

# ---- 可配置（可用环境变量覆盖）----
OWRT_VER="${OWRT_VER:-24.10.8}"      # 最新稳定 24.10.x
ACS_VER="${ACS_VER:-1.2.5}"
ACS_REPO="hakureiyuyuko/go-acs"
PANEL_TITLE="${PANEL_TITLE:-PON_Router}"
OUT_DIR="$HERE/out"
WORK="$HERE/.work"
IMG_DIR="$WORK/imgbuilder"
OVERLAY="$WORK/overlay"

mkdir -p "$OUT_DIR" "$WORK"
log(){ echo -e "\033[1;34m[build]\033[0m $*"; }
warn(){ echo -e "\033[1;33m[warn]\033[0m $*"; }
err(){ echo -e "\033[1;31m[error]\033[0m $*" >&2; exit 1; }

# ---- 0. 依赖检查 ----
for t in curl tar gzip; do command -v $t >/dev/null || err "缺少依赖：$t"; done
command -v zstd >/dev/null || command -v unzstd >/dev/null || err "缺少依赖：zstd（解压 ImageBuilder 用）。apt: sudo apt install zstd"
log "环境检查通过"

# ---- 1. overlay 文件系统 ----
log "构建 overlay 文件系统…"
rm -rf "$OVERLAY"
mkdir -p "$OVERLAY/usr/lib/ponrouter/app/services" "$OVERLAY/usr/lib/ponrouter/web" \
         "$OVERLAY/etc/init.d" "$OVERLAY/etc/ponrouter" "$OVERLAY/etc/uci-defaults" "$OVERLAY/etc/rc.d"

cp "$ROOT"/backend/app/*.py "$OVERLAY/usr/lib/ponrouter/app/"
cp "$ROOT"/backend/app/services/*.py "$OVERLAY/usr/lib/ponrouter/app/services/"
cp "$ROOT"/web/* "$OVERLAY/usr/lib/ponrouter/web/"
cp "$ROOT"/packaging/openwrt/netmgmt-core/files/run.sh "$OVERLAY/usr/lib/ponrouter/run.sh"
cp "$ROOT"/packaging/openwrt/netmgmt-core/files/netmgmt.init "$OVERLAY/etc/init.d/netmgmt"
cp "$ROOT"/packaging/openwrt/netmgmt-core/files/ponrouter.env "$OVERLAY/etc/ponrouter/ponrouter.env"
chmod +x "$OVERLAY/usr/lib/ponrouter/run.sh" "$OVERLAY/etc/init.d/netmgmt"
ln -sf /etc/init.d/netmgmt "$OVERLAY/etc/rc.d/S96netmgmt" 2>/dev/null || true

# ---- 2. go-acs ----
log "下载 go-acs v${ACS_VER} (linux-amd64)…"
ACS_URL="https://github.com/${ACS_REPO}/releases/download/v${ACS_VER}/acs-${ACS_VER}-linux-amd64.tar.gz"
ACS_TMP="$WORK/acs.tar.gz"
if curl -fSL --retry 3 --connect-timeout 20 -o "$ACS_TMP" "$ACS_URL"; then
  tar -xzf "$ACS_TMP" -C "$WORK"
  ACS_BIN="$(find "$WORK" -maxdepth 3 -type f -name 'acs' | head -1)"
  if [ -n "$ACS_BIN" ]; then
    install -Dm755 "$ACS_BIN" "$OVERLAY/usr/bin/acs"
    log "go-acs 就位：$ACS_BIN"
  else
    warn "压缩包内未找到 acs 二进制，跳过 ACS（路由/OLT 功能不受影响）"
  fi
else
  warn "go-acs 下载失败，跳过 ACS。可手动放 acs 到 overlay/usr/bin/acs 后重跑。"
fi

if [ -f "$OVERLAY/usr/bin/acs" ]; then
cat > "$OVERLAY/etc/init.d/acs" <<'EOS'
#!/bin/sh /etc/rc.common
START=95
USE_PROCD=1
start_service() {
    mkdir -p /var/lib/acs
    procd_open_instance
    procd_set_param command /usr/bin/acs -listen :7547 -web-listen :7557 -db /var/lib/acs/acs.db
    procd_set_param respawn 3600 5 5
    procd_set_param stdout 1
    procd_set_param stderr 1
    procd_close_instance
}
EOS
chmod +x "$OVERLAY/etc/init.d/acs"
ln -sf /etc/init.d/acs "$OVERLAY/etc/rc.d/S95acs" 2>/dev/null || true
fi

# ---- 3. 首次启动初始化 ----
cat > "$OVERLAY/etc/uci-defaults/99-ponrouter" <<'EOS'
#!/bin/sh
uci set network.lan.ipaddr='192.168.10.254' 2>/dev/null
uci commit network 2>/dev/null
/etc/init.d/netmgmt enable 2>/dev/null
[ -x /etc/init.d/acs ] && /etc/init.d/acs enable 2>/dev/null
exit 0
EOS
chmod +x "$OVERLAY/etc/uci-defaults/99-ponrouter"
log "overlay 完成：$(find "$OVERLAY" -type f | wc -l) 个文件"

# ---- 4. ImageBuilder ----
IB_NAME="openwrt-imagebuilder-${OWRT_VER}-x86-64.Linux-x86_64"
IB_TAR="${IB_NAME}.tar.zst"
IB_BASE="https://downloads.openwrt.org/releases/${OWRT_VER}/targets/x86/64"
if [ ! -d "$IMG_DIR" ]; then
  log "下载 OpenWrt ImageBuilder ${OWRT_VER}…"
  curl -fSL --retry 3 -o "$WORK/$IB_TAR" "$IB_BASE/$IB_TAR" || err "ImageBuilder 下载失败（检查 OWRT_VER 或网络）"
  tar -xf "$WORK/$IB_TAR" -C "$WORK"
  if [ -d "$WORK/$IB_NAME" ]; then mv "$WORK/$IB_NAME" "$IMG_DIR"; else mv "$WORK"/openwrt-imagebuilder-* "$IMG_DIR"; fi
fi
log "ImageBuilder 就绪：$IMG_DIR"

# ---- 5. 构建 ----
PACKAGES="python3-light python3-sqlite3 python3-urllib python3-logging \
luci luci-base luci-compat luci-theme-bootstrap \
-dnsmasq dnsmasq-full ip-full iptables-nft curl ca-bundle"

cd "$IMG_DIR"
# 打开 ISO 产出开关（OpenWrt x86 默认不产 ISO）
if [ -f .config ]; then
  grep -q "^CONFIG_TARGET_IMAGES_ISO=y" .config || echo "CONFIG_TARGET_IMAGES_ISO=y" >> .config
fi

log "开始构建（首次较慢，含下载包）…"
make image \
  PROFILE="generic" \
  PACKAGES="$PACKAGES" \
  FILES="$OVERLAY" \
  ROOTFS_PARTSIZE="512" \
  CONFIG_TARGET_IMAGES_ISO=y \
  2>&1 | tee "$WORK/build.log" || err "构建失败，见 $WORK/build.log"

# ---- 6. 收集 ----
BIN="$IMG_DIR/bin/targets/x86/64"
ISO_SRC=$(find "$BIN" -maxdepth 1 -name "*.iso" 2>/dev/null | head -1)
IMG_GZ=$(find "$BIN" -maxdepth 1 -name "*combined*.img.gz" 2>/dev/null | head -1)

if [ -n "$ISO_SRC" ]; then
  cp "$ISO_SRC" "$OUT_DIR/ponrouter-x86-64.iso"
  log "ISO 已生成：$OUT_DIR/ponrouter-x86-64.iso ($(du -h "$OUT_DIR/ponrouter-x86-64.iso" | cut -f1))"
else
  warn "本次未生成 ISO（部分环境不支持），将提供磁盘镜像。你仍可用 .img.gz 部署。"
fi
if [ -n "$IMG_GZ" ]; then
  cp "$IMG_GZ" "$OUT_DIR/"
  log "磁盘镜像：$OUT_DIR/$(basename "$IMG_GZ") ($(du -h "$OUT_DIR/$(basename "$IMG_GZ")" | cut -f1))"
fi

log "==============================================="
log "构建完成，产物在：$OUT_DIR"
log "部署："
log "  ISO：VMware/PVE/VirtualBox 直接挂载启动；或 dd if=*.iso of=/dev/sdX bs=4M"
log "  IMG：dd if=*.img.gz of=/dev/sdX bs=4M  或 qemu-img convert 转 vmdk/qcow2"
log "  启动后浏览器访问 http://192.168.10.254:8088  默认 admin / Admin@123"
log "==============================================="
