include $(TOPDIR)/rules.mk

PKG_NAME:=netmgmt-core
PKG_VERSION:=0.1.0
PKG_RELEASE:=1
PKG_LICENSE:=AGPL-3.0
PKG_MAINTAINER:=PON_Router

include $(INCLUDE_DIR)/package.mk

define Package/netmgmt-core
  SECTION:=net
  CATEGORY:=Network
  TITLE:=PON_Router management core (TR069 + OLT)
  DEPENDS:=+python3-light +python3-sqlite3 +python3-urllib +python3-logging
  PKGARCH:=all
endef

define Package/netmgmt-core/description
  PON_Router 管理核心：TR069 光猫管理、CPE 自动探测适配、OLT/ONU 管理。
  纯标准库实现，零第三方 Python 依赖。
endef

define Build/Compile
endef

define Package/netmgmt-core/install
	# 后端应用
	$(INSTALL_DIR) $(1)/usr/lib/ponrouter/app/services
	$(INSTALL_DIR) $(1)/usr/lib/ponrouter/app/routers
	$(CP) $(CURDIR)/../../../backend/app/*.py $(1)/usr/lib/ponrouter/app/
	$(CP) $(CURDIR)/../../../backend/app/services/*.py $(1)/usr/lib/ponrouter/app/services/
	# Web 前端
	$(INSTALL_DIR) $(1)/usr/lib/ponrouter/web
	$(CP) $(CURDIR)/../../../web/* $(1)/usr/lib/ponrouter/web/
	# 启动脚本
	$(INSTALL_DIR) $(1)/usr/lib/ponrouter
	$(INSTALL_BIN) $(CURDIR)/files/run.sh $(1)/usr/lib/ponrouter/run.sh
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) $(CURDIR)/files/netmgmt.init $(1)/etc/init.d/netmgmt
	$(INSTALL_DIR) $(1)/etc/ponrouter
	$(INSTALL_CONF) $(CURDIR)/files/ponrouter.env $(1)/etc/ponrouter/ponrouter.env
endef

define Package/netmgmt-core/conffiles
/etc/ponrouter/ponrouter.env
endef

$(eval $(call BuildPackage,netmgmt-core))
