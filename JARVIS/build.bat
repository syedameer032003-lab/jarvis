@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"
echo ============================================================================
echo   PROJECT JARVIS - One-Click Windows 11 Build ^& Packaging
echo ============================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
set EXIT_CODE=%ERRORLEVEL%

echo.
if %EXIT_CODE% NEQ 0 (
    echo [ERROR] JARVIS build failed with exit code %EXIT_CODE%.
    echo Check logs\build.log for details.
    pause
    exit /b %EXIT_CODE%
)

echo [COMPLETE] Standalone executable ready in dist\JARVIS.exe
pause
exit /b 0
