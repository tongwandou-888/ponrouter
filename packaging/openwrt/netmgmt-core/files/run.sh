#!/bin/sh
# PON_Router 启动包装：设置 PYTHONPATH 并运行纯标准库服务
export PYTHONPATH=/usr/lib/ponrouter:$PYTHONPATH
cd /usr/lib/ponrouter
exec python3 -m app.server
