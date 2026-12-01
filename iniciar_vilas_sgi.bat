@echo off
setlocal
title Vila's Motor SGI - Despliegue y Servidor
cd /d "%~dp0"
set "DJANGO_DEBUG=True"
set "PYTHON_CMD="

echo ====================================================================
echo   VILA'S MOTOR SGI - INSTALACION Y ARRANQUE
echo ====================================================================

if not exist "requirements.txt" (
    echo [ERROR] No se encontro requirements.txt.
    echo Ejecuta este archivo desde la carpeta raiz del proyecto.
    pause
    exit /b 1
)

where py >nul 2>&1
if not errorlevel 1 set "PYTHON_CMD=py -3"

if defined PYTHON_CMD (
    %PYTHON_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if errorlevel 1 set "PYTHON_CMD="
)

if not defined PYTHON_CMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=python"
)

if not defined PYTHON_CMD (
    echo [ERROR] No se encontro Python 3.11 o superior.
    echo Instala Python 3.11+ y habilita el lanzador py o agrega Python al PATH.
    pause
    exit /b 1
)

%PYTHON_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
    echo [ERROR] Se requiere Python 3.11 o superior.
    %PYTHON_CMD% --version
    pause
    exit /b 1
)

echo.
echo [1/5] Preparando entorno virtual .venv...
if not exist ".venv\Scripts\python.exe" (
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear .venv. Revisa la instalacion de Python.
        pause
        exit /b 1
    )
)

set "VENV_PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%VENV_PYTHON%" (
    echo [ERROR] No se encontro el Python del entorno virtual:
    echo %VENV_PYTHON%
    pause
    exit /b 1
)

echo.
echo [2/5] Instalando dependencias de requirements.txt...
echo Se requiere conexion a Internet durante la primera instalacion.
"%VENV_PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Fallo pip al instalar las dependencias. El detalle aparece arriba.
    echo Comprueba la conexion a Internet y vuelve a ejecutar este archivo.
    pause
    exit /b 1
)

echo.
echo [3/5] Aplicando migraciones y cargando datos iniciales...
"%VENV_PYTHON%" manage.py migrate --noinput
if errorlevel 1 (
    echo [ERROR] Fallaron las migraciones de la base de datos.
    pause
    exit /b 1
)
"%VENV_PYTHON%" manage.py importar_equipos Equipos.xlsx
if errorlevel 1 (
    echo [ERROR] No se pudieron importar los equipos desde Equipos.xlsx.
    pause
    exit /b 1
)
"%VENV_PYTHON%" manage.py crear_usuarios_rbac
if errorlevel 1 (
    echo [ERROR] No se pudieron crear los usuarios iniciales.
    pause
    exit /b 1
)

echo.
echo [4/5] Ejecutando pruebas. Evidencia: reporte_pruebas.txt...
"%VENV_PYTHON%" manage.py test flota -v 2 > reporte_pruebas.txt 2>&1
if errorlevel 1 (
    echo [ERROR] Fallaron algunas pruebas. Revisa reporte_pruebas.txt:
    type reporte_pruebas.txt
    pause
    exit /b 1
)
echo [OK] Pruebas aprobadas. Evidencia guardada en reporte_pruebas.txt.

echo.
echo [5/5] Iniciando servidor Django en http://127.0.0.1:8000/ ...
start "" "http://127.0.0.1:8000/"
"%VENV_PYTHON%" manage.py runserver
pause
