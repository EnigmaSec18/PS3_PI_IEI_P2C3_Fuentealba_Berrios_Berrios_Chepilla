#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
export DJANGO_DEBUG=True

echo "=== VILA'S MOTOR SGI (macOS / Linux) ==="
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -r requirements.txt --quiet
python manage.py migrate --noinput
python manage.py importar_equipos Equipos.xlsx
python manage.py crear_usuarios_rbac
python manage.py test flota -v 2 | tee reporte_pruebas.txt
echo "Servidor iniciando en http://127.0.0.1:8000/ ..."
python manage.py runserver
