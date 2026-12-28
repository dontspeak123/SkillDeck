@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
echo 将在当前目录创建 .venv 并联网安装 requirements.txt 中的依赖。
if exist ".venv\Scripts\python.exe" goto install
py -3.13 -m venv .venv 2>nul && goto install
python -c "import sys;sys.exit(sys.version_info[:2]!=(3,13))" || goto missing
python -m venv .venv || goto fail
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
".venv\Scripts\python.exe" -m pip check || goto fail
echo 安装完成。以后请双击「启动技栈.cmd」。
pause
exit /b 0
:missing
echo 请先安装 Python 3.13 x64，勾选 Add Python to PATH，再重新运行。
:fail
echo 安装未完成。请检查 Python 版本、网络和目录写入权限。
pause
exit /b 1
