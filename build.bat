@echo off
chcp 65001 >nul
echo [1/3] 安装依赖...
pip install psutil pyinstaller || goto :err
echo [2/3] 打包中...
pyinstaller -F -w -n NetMonitor net_monitor.py || goto :err
echo [3/3] 完成: dist\NetMonitor.exe
pause
exit /b 0
:err
echo 打包失败, 请确认已安装 Python 并加入 PATH
pause
exit /b 1
