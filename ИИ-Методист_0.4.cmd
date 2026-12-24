@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
cd /d "%~dp0_Система"
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
if not exist "method04.py" (
echo В папке _Система нет method04.py. Восстановите файл ИИ-Методиста 0.4.
pause
exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
echo Сначала запустите 01_Установка.cmd.
pause
exit /b 1
)
".venv\Scripts\python.exe" -u method04.py
set "rc=%errorlevel%"
pause
exit /b %rc%
