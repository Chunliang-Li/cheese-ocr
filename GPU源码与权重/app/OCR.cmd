@echo off
setlocal DisableDelayedExpansion
if "%~1"=="" (
  echo Drag PDFs, folders or images here. Or run OCR.cmd --help.
  pause
  exit /b 2
)
set "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True"
set "PADDLE_PDX_CACHE_HOME=%~dp0cache"
set "HF_HUB_OFFLINE=1"
"%~dp0ppsv3-env\python.exe" -I -B -u -X utf8 "%~dp0ocr.py" %*
exit /b %errorlevel%
