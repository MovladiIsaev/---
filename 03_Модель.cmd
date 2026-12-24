@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
cd /d "%~dp0_Система"
if errorlevel 1 exit /b 1
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
echo Сначала запустите 01_Установка.cmd.
pause
exit /b 1
)
set "OLLAMA_HOST=127.0.0.1:11434"
where ollama >nul 2>nul
if errorlevel 1 goto missing
ollama show qwen3:4b >nul 2>nul
if not errorlevel 1 goto check
echo Загрузить qwen3:4b для Ollama? Размер около 2,5 ГБ.
choice /C YN /M "Y - да, N - нет"
if errorlevel 2 exit /b
ollama pull qwen3:4b
if errorlevel 1 goto missing
:check
".venv\Scripts\python.exe" agent.py check
set "rc=%errorlevel%"
pause
exit /b %rc%
:missing
echo Установите и запустите Ollama для Windows, затем повторите проверку.
pause
exit /b 1
