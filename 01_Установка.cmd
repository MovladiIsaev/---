@echo off
chcp 65001 >nul
setlocal DisableDelayedExpansion
cd /d "%~dp0_Система"
if errorlevel 1 exit /b 1
set PYTHONUTF8=1
echo Установка библиотек ИИ-Методиста 0.5 в локальную папку.
if exist ".venv\Scripts\python.exe" goto packages
py -3 -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
if errorlevel 1 goto python
py -3 -m venv .venv
goto packages
:python
python -c "import sys; assert sys.version_info >= (3,10)" >nul 2>nul
if errorlevel 1 goto missing
python -m venv .venv
:packages
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Готово. Для проверки без модели запустите 07_Самопроверка.cmd.
echo Для своих лекций запустите 03_Модель.cmd, затем ИИ-Методист_0.5.cmd.
pause
exit /b 0
:missing
echo Нужен Python 3.10 или новее с python.org. После установки повторите этот шаг.
goto end
:fail
echo Не удалось установить библиотеки. Проверьте интернет и сообщения выше.
:end
pause
exit /b 1
