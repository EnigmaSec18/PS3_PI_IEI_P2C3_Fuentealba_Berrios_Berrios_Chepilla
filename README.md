# Vilas Motors — Sistema de Gestión Integral (SGI) de Flota y Mantención

Plataforma web desarrollada en **Python 3.11+ / Django 5.x** para la administración operativa de la flota de maquinaria de **Vilas Motors** (Casa Matriz Alto Hospicio y Sucursal Arica). El sistema centraliza arriendos, seguimiento GPS en terreno, control de horómetros, órdenes de trabajo, inventario de repuestos y trazabilidad bajo los lineamientos de **ISO 9001:2015**, **ISO 45001:2018** e **ISO/IEC 27001**.

---

## 1. Requisitos del Entorno

El entorno operativo de **Vilas Motors** funciona sobre **Windows 10/11**. Para levantar el proyecto no se requiere instalar motores externos (SQLite viene integrado; el script de inicio instala las dependencias en un entorno virtual):

- **Sistema Operativo:** Windows 10 / Windows 11 (64 bits).
- **Python:** Versión 3.11 o superior disponible mediante el lanzador `py` o en el `PATH` del sistema.
- **Conexión a Internet:** Requerida únicamente en la primera ejecución para descargar los paquetes de `requirements.txt` (`Django`, `openpyxl`, `Pillow`, etc.).
- **Base de Datos:** SQLite 3 por defecto (`db.sqlite3`), o **PostgreSQL 16** opcional para despliegue productivo.

> **Importante al entregar el proyecto:** Python debe estar instalado en el computador que lo ejecutará. Las dependencias no se instalan por el solo hecho de copiar o abrir la carpeta: se instalan al ejecutar `iniciar_vilas_sgi.bat` o el comando manual de más abajo, con conexión a Internet. Al comprimir o entregar el proyecto, usa la carpeta que contiene directamente `manage.py`, `requirements.txt` e `iniciar_vilas_sgi.bat`. No incluyas `.venv` ni la carpeta `__MACOSX`.

---

## 2. Despliegue y Ejecución en Windows (Entorno Principal)

### Opción A: Arranque automático con `iniciar_vilas_sgi.bat` (Recomendado)
En la carpeta raíz del proyecto se incluye el script **`iniciar_vilas_sgi.bat`**. Haz doble clic en él; prepara el entorno, instala las dependencias y arranca el sistema:

1. Abre la carpeta del proyecto en el Explorador de Windows y haz doble clic en **`iniciar_vilas_sgi.bat`**.
2. El script ejecutará automáticamente:
   - Verificación de Python 3.11 o superior y creación del entorno virtual `.venv`.
   - Instalación de dependencias desde `requirements.txt`, mostrando en pantalla cualquier error de `pip`.
   - Aplicación de migraciones (`migrate`) y carga inicial desde `Equipos.xlsx` (**394 equipos reales, 8 kits de repuestos y 5 usuarios RBAC**).
   - Ejecución de la suite de pruebas, con el resultado guardado en `reporte_pruebas.txt`.
   - Apertura del navegador en `http://127.0.0.1:8000/` e inicio del servidor Django.

### Opción B: Ejecución manual desde PowerShell / Terminal VS Code
Si prefieres ejecutar los pasos manualmente desde la terminal en la raíz del proyecto:

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.venv\Scripts\Activate.ps1
$env:DJANGO_DEBUG = "True"
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py importar_equipos Equipos.xlsx
python manage.py test flota -v 2
python manage.py runserver

```

### Anexo Opcional: Ejecución en macOS / Linux (Entorno de Desarrollo)

Aunque la operación productiva de Vilas Motors es sobre Windows, el proyecto puede ejecutarse en **macOS** o **Linux** desde la terminal (`zsh`/`bash`) para desarrollo o revisión local:

```bash
python3 -m venv .venv
source .venv/bin/activate
export DJANGO_DEBUG=True
pip install -r requirements.txt
python manage.py migrate
python manage.py importar_equipos Equipos.xlsx
python manage.py test flota -v 2
python manage.py runserver
