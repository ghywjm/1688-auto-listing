#!/bin/bash
# 1688 自动上架服务管理脚本

set -euo pipefail

ACTION=${1:-help}

case "$ACTION" in
  start)
    echo "🚀 启动服务..."
    conda activate 1688_zdsj 2>/dev/null || source activate 1688_zdsj
    python -m auto_listing.app serve
    ;;

  stop)
    echo "🛑 停止服务..."
    pkill -f "auto-listing serve" && echo "✅ 服务已停止" || echo "ℹ️  没有运行中的服务"
    ;;

  restart)
    echo "🔄 重启服务..."
    pkill -f "auto-listing serve" 2>/dev/null || true
    sleep 1
    conda activate 1688_zdsj 2>/dev/null || source activate 1688_zdsj
    python -m auto_listing.app serve
    ;;

  status)
    echo "📊 服务状态："
    if ps aux | grep -E "auto-listing serve" | grep -v grep > /dev/null; then
      echo "✅ 服务运行中："
      ps aux | grep -E "auto-listing serve" | grep -v grep | awk '{print "   PID: " $2 ", CPU: " $3 "%, MEM: " $4 "%"}'
      echo ""
      echo "🌐 测试连接："
      curl -s http://127.0.0.1:4060/health && echo "" || echo "❌ 服务无响应"
    else
      echo "❌ 服务未运行"
    fi
    ;;

  clean)
    echo "🧹 清理所有相关进程..."
    echo ""
    echo "发现以下进程："
    ps aux | grep -E "auto_listing|auto-listing" | grep -v grep | grep -v "manage_service.sh" || echo "  无"
    echo ""
    read -p "确认清理？[y/N] " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
      pkill -f "auto-listing" && echo "✅ 已清理" || echo "ℹ️  没有需要清理的进程"
    else
      echo "🛑 已取消"
    fi
    ;;

  logs)
    echo "📜 查看服务日志（实时）..."
    tail -f logs/app.log 2>/dev/null || echo "❌ 日志文件不存在"
    ;;

  help|*)
    echo "1688 自动上架服务管理"
    echo ""
    echo "用法: ./manage_service.sh <command>"
    echo ""
    echo "命令："
    echo "  start    - 启动服务"
    echo "  stop     - 停止服务"
    echo "  restart  - 重启服务"
    echo "  status   - 查看服务状态"
    echo "  clean    - 清理所有相关进程"
    echo "  logs     - 查看实时日志"
    echo "  help     - 显示此帮助"
    echo ""
    echo "示例："
    echo "  ./manage_service.sh start"
    echo "  ./manage_service.sh status"
    echo "  ./manage_service.sh stop"
    ;;
esac
