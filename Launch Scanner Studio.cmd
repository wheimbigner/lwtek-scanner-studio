@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%~dp0scanner_studio.pyw"
) else (
    python "%~dp0scanner_studio.pyw"
)
if errorlevel 1 pause
