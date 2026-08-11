@echo off
REM 前端开发服务器启动脚本（Windows）

echo 🚀 启动前端开发服务器...
echo 📍 服务地址: http://localhost:8080/public/
echo 📄 首页: http://localhost:8080/public/index.html
echo.
echo 按 Ctrl+C 停止服务器
echo.

REM 检测 Python 命令
where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python -m http.server 8080
    goto :end
)

where python3 >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python3 -m http.server 8080
    goto :end
)

echo ❌ 错误: 未找到 Python，请先安装 Python 3
pause
exit /b 1

:end
