@echo off
cd /d "%~dp0"
if not exist node_modules (
  echo 首次启动需先执行: npm install
  exit /b 1
)
npm run dev
