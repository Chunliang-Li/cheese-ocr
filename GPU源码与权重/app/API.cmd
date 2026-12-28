@echo off
setlocal DisableDelayedExpansion
set "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True"
set "PADDLE_PDX_CACHE_HOME=%~dp0cache"
set "HF_HUB_OFFLINE=1"
"%~dp0ppsv3-env\python.exe" -I -B -u -X utf8 "%~dp0ppsv3-tables\local_api.py" %*
exit /b %errorlevel%
