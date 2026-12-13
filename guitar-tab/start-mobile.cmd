@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 手机访问模式：监听 0.0.0.0，按启动横幅中的局域网地址在手机浏览器打开。
rem 首次启动时 Windows 防火墙可能询问，请允许“专用网络”。
call py.cmd run.py --lan %*
