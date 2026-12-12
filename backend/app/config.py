"""PON_Router 后端核心服务配置。"""
import os

APP_NAME = "PON_Router"
APP_VERSION = "0.1.0"

# 数据目录：OpenWrt 上默认 /etc/ponrouter，本机开发用 ./data
DATA_DIR = os.environ.get("PONR_DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))
os.makedirs(DATA_DIR, exist_ok=True)

DB_PATH = os.path.join(DATA_DIR, "ponrouter.db")

# 监听
HOST = os.environ.get("PONR_HOST", "0.0.0.0")
PORT = int(os.environ.get("PONR_PORT", "8088"))

# 运行模式：real = 真机(OpenWrt/UCI)，mock = 本机开发(模拟)
RUN_MODE = os.environ.get("PONR_RUN_MODE", "mock")

# 默认管理员（首次启动写入，首次登录强制改密）
DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASS = os.environ.get("PONR_ADMIN_PASS", "Admin@123")

# go-acs 默认监听
ACS_CWMP_PORT = int(os.environ.get("PONR_ACS_CWMP_PORT", "7547"))
ACS_PANEL_PORT = int(os.environ.get("PONR_ACS_PANEL_PORT", "7557"))

# TR069 默认 VLAN
DEFAULT_TR069_VLAN = 46
