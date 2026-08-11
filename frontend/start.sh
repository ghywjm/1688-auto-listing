#!/bin/bash
# 前端开发服务器启动脚本

echo "🚀 启动前端开发服务器..."
echo "📍 服务地址: http://localhost:8080/public/"
echo "📄 首页: http://localhost:8080/public/index.html"
echo ""
echo "按 Ctrl+C 停止服务器"
echo ""

python3 -m http.server 8080
