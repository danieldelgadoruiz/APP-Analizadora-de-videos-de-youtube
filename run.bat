@echo off
setlocal
cd /d "%~dp0"

REM UTF-8 en la consola: evita errores con acentos, enes y cedillas
chcp 65001 >nul 2>&1
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
title Transcriptor IA

echo.
echo ==========================================
echo    TRANSCRIPTOR IA
echo ==========================================
echo.

if exist ".venv\Scripts\python.exe" goto run

REM ---------- buscar Python (py launcher o python en PATH) ----------
set "PYCMD="
where py >nul 2>&1
if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD goto nopython

echo Primera ejecucion: preparando el entorno.
echo Esto tarda unos minutos y solo pasa una vez...
echo.

%PYCMD% -m venv .venv
if errorlevel 1 goto venvfail

".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto installfail

:run
echo Abriendo la aplicacion en el navegador...
echo.
echo   Si el navegador no se abre solo, entra en:  http://localhost:8501
echo.
echo   PARA CERRAR LA APP: cierra esta ventana negra.
echo.
".venv\Scripts\python.exe" -m streamlit run app.py
goto end

:nopython
echo [ERROR] No se encontro Python en este equipo.
echo.
echo   1. Descargalo de https://www.python.org/downloads/
echo   2. Al instalarlo, MARCA la casilla "Add python.exe to PATH".
echo   3. Vuelve a hacer doble clic en run.bat
echo.
pause
goto end

:venvfail
echo [ERROR] No se pudo crear el entorno virtual (.venv).
echo Prueba a ejecutar este archivo como administrador, o revisa el espacio en disco.
echo.
pause
goto end

:installfail
echo [ERROR] Fallo la instalacion de las librerias.
echo Comprueba tu conexion a internet y vuelve a intentarlo.
echo.
pause

:end
endlocal
