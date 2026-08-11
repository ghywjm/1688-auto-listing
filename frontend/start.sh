#!/bin/bash
# 前端开发服务器启动脚本（Mac/Linux）

echo "🚀 启动前端开发服务器..."
echo "📍 服务地址: http://localhost:8080/public/"
echo "📄 首页: http://localhost:8080/public/index.html"
echo ""
echo "按 Ctrl+C 停止服务器"
echo ""

# 检测 Python 命令
if command -v python3 &> /dev/null; then
    python3 -m http.server 8080
elif command -v python &> /dev/null; then
    python -m http.server 8080
else
    echo "❌ 错误: 未找到 Python，请先安装 Python 3"
    exit 1
fi
