@echo off
chcp 65001 >nul
cd /d "%~dp0..\backend"
echo ============================================
echo   Material Collector Backend - starting on 127.0.0.1:18765
echo ============================================
echo.
set PY=python
where %PY% >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python 3.10+ not found on PATH. / 未在 PATH 中找到 Python
  echo 1. Install Python 3.10+ from https://www.python.org  请先安装 Python（python.org 下载）
  echo 2. In this skill folder run: python -m pip install -r requirements.txt  在 Skill 目录安装依赖
  echo Tip: or install this Skill in your AI assistant and say 「帮我把这个采集工具装好」 to auto-setup.
  echo 提示：也可以让 AI 代劳——装上本 Skill 后说「帮我把这个采集工具装好」。
  pause
  exit /b 1
)
REM Clear inherited proxy so direct sites are reached without an unwanted proxy.
set HTTP_PROXY=
set HTTPS_PROXY=
set http_proxy=
set https_proxy=
REM Clear agent sandbox shims (NODE_OPTIONS/PYTHONPATH) that can block bulk
REM temp-file deletion and freeze long fragment downloads around 50 fragments.
set NODE_OPTIONS=
set NODE_PATH=
set PYTHONPATH=
set PYTHONSTARTUP=
REM Optional settings (uncomment only if needed):
REM set COLLECTOR_API_TOKEN=your-local-token
REM set COLLECTOR_PROXY=http://127.0.0.1:8902
REM set COLLECTOR_FFMPEG=C:\path\to\ffmpeg.exe
"%PY%" server.py --host 127.0.0.1 --port 18765
pause
