@echo off
:: UA: Встановлюємо кодування UTF-8 для коректного відображення кирилиці
chcp 65001 >nul
setlocal

:: --- 1. ПЕРЕВІРКА ПРАВ АДМІНІСТРАТОРА ---
:: UA: Перевіряємо, чи є права адміна. Якщо ні - перезапускаємо скрипт із запитом прав.
NET SESSION >nul 2>&1
if %errorLevel% neq 0 (
    echo [INFO] Запит прав адміністратора...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

:: --- 2. НАЛАШТУВАННЯ ШЛЯХІВ (auto-detect CAPSULE_ROOT) ---
:: UA: Два рівні вгору від розташування цього файлу:
::     doublecmdupdate\ → devops\ → CAPSULE_ROOT\
set "SCRIPT_DIR=%~dp0"
for %%A in ("%SCRIPT_DIR%..\..") do set "CAPSULE_ROOT=%%~fA"
set "PYTHON_EXE=%CAPSULE_ROOT%\apps\python\current\python\python.exe"
set "SCRIPT_FILE=%CAPSULE_ROOT%\devops\doublecmdupdate\doublecmd_manager.py"

:: --- 3. ВІЗУАЛІЗАЦІЯ ---
echo ========================================================
echo   DOUBLE COMMANDER PORTABLE MAINTENANCE (Admin Mode)
echo   Capsule: %CAPSULE_ROOT%
echo   (c) Oleksii Rovnianskyi System
echo ========================================================

:: --- 4. ПЕРЕВІРКИ БЕЗПЕКИ ---
if not exist "%PYTHON_EXE%" (
    echo [CRITICAL ERROR] Python not found at:
    echo "%PYTHON_EXE%"
    pause
    exit /b 1
)

if not exist "%SCRIPT_FILE%" (
    echo [CRITICAL ERROR] Script not found at:
    echo "%SCRIPT_FILE%"
    pause
    exit /b 1
)

:: --- 5. ЗАПУСК СКРИПТА ---
echo [INFO] Запуск Python скрипта...
"%PYTHON_EXE%" "%SCRIPT_FILE%" %*

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] Скрипт завершився з помилкою %ERRORLEVEL%.
    echo Перевір лог-файл.
    pause
) else (
    echo.
    echo [OK] Успішно завершено.
)

endlocal
exit /b 0
