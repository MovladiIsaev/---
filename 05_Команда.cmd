@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
cd /d "%~dp0_Система"
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
if not exist "method05.py" (
echo В папке _Система нет method05.py. Восстановите файл ИИ-Методиста 0.5.
pause
exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
echo Сначала запустите 01_Установка.cmd.
pause
exit /b 1
)
".venv\Scripts\python.exe" -u method05.py command
set "rc=%errorlevel%"
pause
exit /b %rc%
