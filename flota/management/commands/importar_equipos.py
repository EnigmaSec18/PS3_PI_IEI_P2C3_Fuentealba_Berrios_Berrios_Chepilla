import hashlib
import re
from datetime import timedelta

import openpyxl
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from flota.management.commands.crear_usuarios_rbac import seed_rbac_users
from flota.models import Cliente, ContratoArriendo, Equipo, Repuesto
from flota.taxonomy import SITE_COORDS

BRAND_FIXES = {
    "JBC": "JCB",
    "MERCEDEZ BENZ": "MERCEDES BENZ",
    "HAULLOTE": "HAULOTTE",
    "MITSUBISHI-FUSO": "MITSUBISHI FUSO",
}

MODEL_FIXES = {
    "MOBILAR": "MOBILAIR",
    "HILIDHT": "HILIGHT",
    "J220LC": "JS220LC",
    "FD16E-8": "FD160E-8",
}

DEFAULT_CLIENTS = [
    ("Minera Doña Inés de Collahuasi", "78.420.110-5"),
    ("Constructora Tarapacá Sur Ltda.", "76.812.340-2"),
    ("Terminal Puerto Arica S.A.", "96.985.200-K"),
    ("Logística ZOFRI Norte SpA", "77.109.450-8"),
    ("Salares del Norte S.A.", "76.330.901-4"),
]


DEFAULT_REPUESTOS = [
    ("KIT-KOM-250", "Kit Filtros 250h (Aceite + Petróleo + Aire) Komatsu", "Grúas Horquilla", 18, 6, 68500),
    ("KIT-JCB-250", "Kit Mantención 250h Motor JCB 3CX / G45QX", "Excavación y Generadores", 14, 5, 74900),
    ("ACE-15W40-20", "Balde Aceite Motor Diésel 15W-40 CI-4 (20 L)", "General Flota", 22, 8, 89000),
    ("FIL-HID-500", "Filtro Hidráulico Alta Presión Pauta 500h", "Manipulación y Carga", 4, 5, 42000),
    ("BAT-12V-100", "Batería Industrial 12V 100Ah Ciclo Pesado", "Generadores y Luminarias", 9, 4, 115000),
    ("COR-ALT-KAE", "Correa Alternador y Ventilador Kaeser M50", "Compresores", 3, 4, 29500),
    ("PAS-FRE-CAM", "Juego Pastillas de Freno Camioneta 4x4 Minera", "Vehículos Livianos", 12, 4, 54000),
    ("KIT-LED-LUM", "Foco LED 320W Repuesto Torre Iluminación", "Iluminación y Torres de Luz", 6, 4, 98000),
]

SITES_AH = [
    "Faena Minera Collahuasi",
    "Faena Salar Grande",
    "Parque Industrial ZOFRI / Iquique",
    "Obra Ruta 5 Pozo Almonte",
    "Obra Vial Alto Hospicio",
]
SITES_ARICA = ["Puerto de Arica"]


def normalize_text(val) -> str:
    if val is None:
        return ""
    text = re.sub(r"\s+", " ", str(val).strip())
    return "" if text.upper() in {"0", "NO APLICA"} else text


def normalize_brand(raw: str) -> str:
    txt = normalize_text(raw).upper()
    if not txt:
        return "SIN MARCA"
    return BRAND_FIXES.get(txt, txt)


def normalize_model_and_code(raw_model: str, raw_interno: str, raw_ppu: str, seq_idx: int) -> tuple[str, str, str]:
    modelo = normalize_text(raw_model).upper()
    interno = normalize_text(raw_interno).upper()
    ppu = normalize_text(raw_ppu).upper()

    for bad, good in MODEL_FIXES.items():
        modelo = modelo.replace(bad, good)

    # Extrae patentes/códigos embebidos en paréntesis como 3CX 4X4 (RCSZ-64) o (LPHL-61)
    m = re.search(r"\(([A-Z]{4}-\d{2})\)", modelo)
    if m:
        extracted = m.group(1)
        if not ppu:
            ppu = extracted
        if not interno:
            interno = extracted
        modelo = re.sub(r"\s*\([A-Z]{4}-\d{2}\)", "", modelo).strip()

    if not modelo:
        modelo = "ESTÁNDAR"

    codigo = interno or ppu or f"VM-{seq_idx:03d}"
    return modelo, codigo, ppu


def classify_equipment(maq_raw: str, modelo: str) -> tuple[str, str, str, int]:
    """Clasifica cada fila de Equipos.xlsx en (Categoría, Subcategoría, Subtipo, PautaHoras)."""
    m = normalize_text(maq_raw).upper().replace("GRUA HORQULLA", "GRUA HORQUILLA")
    m = m.replace("RETRO EXCAVADORA", "RETROEXCAVADORA")

    # 1. Maquinaria de Manipulación y Elevación
    if "GRUA HORQUILLA" in m:
        if "ELECTRICA" in m or modelo.startswith("CPD"):
            subtipo = "Eléctricas"
        elif "GAS" in m or modelo.startswith("FG") or modelo.startswith("CPQYD"):
            subtipo = "Gas"
        else:
            subtipo = "Diésel"
        pauta = 500 if any(t in m for t in ("10 TON", "16 TON", "25 TON")) else 250
        return ("Maquinaria de Manipulación y Elevación", "Grúas Horquilla", subtipo, pauta)

    if "ALZA HOMBRE" in m:
        return ("Maquinaria de Manipulación y Elevación", "Equipos de Trabajo en Altura", "Alza Hombres", 250)

    if "PLATAFORMA TIJERA" in m:
        return ("Maquinaria de Manipulación y Elevación", "Equipos de Trabajo en Altura", "Plataformas Tijera", 250)

    if "MANIPULADOR" in m:
        return ("Maquinaria de Manipulación y Elevación", "Manipuladores Telescópicos", "Estándar", 500)

    # 2. Generación de Energía y Apoyo Operativo
    if "GENERADOR" in m:
        kva_match = re.search(r"(\d+)\s*KVA", m)
        kva = int(kva_match.group(1)) if kva_match else 45
        if kva <= 22:
            subtipo, pauta = "Baja (6–22 kVA)", 250
        elif kva <= 91:
            subtipo, pauta = "Mediana (33–91 kVA)", 250
        else:
            subtipo, pauta = "Alta (115–545 kVA)", 500
        return ("Generación de Energía y Apoyo Operativo", "Generadores Eléctricos", subtipo, pauta)

    if "LUMINARIA SOLAR" in m:
        return ("Generación de Energía y Apoyo Operativo", "Iluminación y Torres de Luz", "Luminarias Solar", 500)

    if "LUMINARIA" in m:
        return ("Generación de Energía y Apoyo Operativo", "Iluminación y Torres de Luz", "Luminarias", 250)

    if "COMPRESOR" in m:
        return ("Generación de Energía y Apoyo Operativo", "Equipos de Taller y Compresión", "Compresores", 250)

    if "SOLDADORA" in m:
        return ("Generación de Energía y Apoyo Operativo", "Equipos de Taller y Compresión", "Soldadores", 250)

    # 3. Movimiento de Tierra y Construcción
    if "RETROEXCAVADORA" in m:
        return ("Movimiento de Tierra y Construcción", "Excavación y Carga", "Retroexcavadoras", 250)
    if "EXCAVADORA" in m:
        return ("Movimiento de Tierra y Construcción", "Excavación y Carga", "Excavadoras", 500)
    if "MINICARGADOR" in m:
        return ("Movimiento de Tierra y Construcción", "Excavación y Carga", "Minicargadores", 250)
    if "CARGADOR FRONTAL" in m:
        return ("Movimiento de Tierra y Construcción", "Excavación y Carga", "Cargadores Frontales", 500)
    if "RODILLO" in m:
        return ("Movimiento de Tierra y Construcción", "Compactación y Pavimentación", "Rodillos", 250)
    if "MOTONIVELADORA" in m:
        return ("Movimiento de Tierra y Construcción", "Compactación y Pavimentación", "Motoniveladoras", 500)

    # 4. Transporte, Camiones y Ramplas
    if "CAMIONETA" in m:
        return ("Transporte, Camiones y Ramplas", "Vehículos Livianos y Utilitarios", "Camionetas", 500)
    if "FURGÓN" in m or "FURGON" in m:
        return ("Transporte, Camiones y Ramplas", "Vehículos Livianos y Utilitarios", "Furgones", 500)
    if "MINIBUS" in m:
        return ("Transporte, Camiones y Ramplas", "Vehículos Livianos y Utilitarios", "Minibuses", 500)

    if "CAMION PLUMA" in m:
        return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Camión Pluma", 500)
    if m == "PLUMA":
        return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Pluma Auxiliar", 250)
    if "CAMION TOLVA" in m:
        return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Camión Tolva", 500)
    if "CAMION ALJIBE" in m:
        return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Camión Aljibe", 500)
    if "TRACTO CAMION" in m:
        return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Tracto Camión", 1000)
    if "CAMION" in m:
        return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Camión Especial / Plano", 500)

    if "CAMA BAJA" in m:
        return ("Transporte, Camiones y Ramplas", "Arrastre y Semirremolques", "Cama Baja", 1000)
    if "SEMIREMOLQUE" in m:
        return ("Transporte, Camiones y Ramplas", "Arrastre y Semirremolques", "Semirremolque", 1000)
    if "RAMPLA" in m:
        return ("Transporte, Camiones y Ramplas", "Arrastre y Semirremolques", "Rampla", 1000)

    return ("Transporte, Camiones y Ramplas", "Camiones Pesados y Especiales", "Camión Especial / Plano", 500)


class Command(BaseCommand):
    help = "Importa y normaliza los 394 equipos reales de Vilas Motors desde Equipos.xlsx."

    def add_arguments(self, parser):
        parser.add_argument("excel_path", type=str, help="Ruta al archivo Equipos.xlsx")
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Limpia equipos y contratos previos (requiere --yes y DEBUG=True)",
        )
        parser.add_argument("--yes", action="store_true", help="Confirma el borrado destructivo de --reset")

    @transaction.atomic
    def handle(self, *args, **options):
        excel_path = options["excel_path"]
        try:
            wb = openpyxl.load_workbook(excel_path, data_only=True)
        except Exception as exc:
            raise CommandError(f"No se pudo abrir {excel_path}: {exc}") from exc

        ws = wb["Hoja1"] if "Hoja1" in wb.sheetnames else wb.active
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            raise CommandError("El archivo Excel no contiene filas de datos.")

        if options["reset"]:
            if not settings.DEBUG:
                raise CommandError("Por seguridad SGI, --reset está prohibido cuando DEBUG=False.")
            if not options["yes"]:
                raise CommandError("Debes confirmar explícitamente con --reset --yes.")
            ContratoArriendo.objects.all().delete()
            Equipo.objects.all().delete()

        clients = []
        for razon, rut in DEFAULT_CLIENTS:
            cl, _ = Cliente.objects.get_or_create(rut=rut, defaults={"razon_social": razon})
            clients.append(cl)

        cuadrillas = ["Cuadrilla Norte", "Cuadrilla Faena Alta", "Cuadrilla Puerto", "Cuadrilla Taller"]
        turnos = ["Día", "Noche", "24x7"]
        today = timezone.localdate()

        imported = 0   # filas de datos leídas (define el correlativo VM-###, estable entre corridas)
        created = 0
        skipped = 0
        contratos_map = {}
        db_codes = set(Equipo.objects.values_list("codigo_interno", flat=True))
        seen_codes = set()  # códigos repetidos DENTRO del Excel

        for raw_row in rows[1:]:
            if not raw_row or not any(x is not None and str(x).strip() != "" for x in raw_row):
                continue  # Descarta fila 229 completamente vacía

            imported += 1
            maq_raw = normalize_text(raw_row[0] if len(raw_row) > 0 else "")
            marca = normalize_brand(raw_row[1] if len(raw_row) > 1 else "")
            raw_model = raw_row[2] if len(raw_row) > 2 else ""
            raw_int = raw_row[3] if len(raw_row) > 3 else ""
            raw_ppu = raw_row[4] if len(raw_row) > 4 else ""

            modelo, codigo, ppu = normalize_model_and_code(raw_model, raw_int, raw_ppu, imported)
            if codigo in seen_codes:
                codigo = f"{codigo}-{imported:03d}"
            seen_codes.add(codigo)
            if codigo in db_codes:
                skipped += 1  # ya existe en la BD: la importación es idempotente (usa --reset para recargar)
                continue

            cat, subcat, subtipo, pauta = classify_equipment(maq_raw, modelo)

            # Distribución determinista (hash estable). Cada decisión usa un tramo DISTINTO del hash:
            # antes sucursal y arriendo salían del mismo número (h % 100) y todo equipo de Arica
            # quedaba arrendado (Bodega Arica siempre vacía).
            digest = hashlib.md5(f"{codigo}-{imported}".encode()).hexdigest()
            h_suc = int(digest[0:8], 16)
            h_arr = int(digest[8:16], 16)
            h_int = int(digest[16:24], 16)
            h_bucket = int(digest[24:32], 16)
            sucursal = "Sucursal Arica" if (h_suc % 100) < 28 else "Casa Matriz Alto Hospicio"
            arrendado = (h_arr % 100) < 76  # 76% desplegados en faena, 24% disponibles en Bodega/Pañol

            if arrendado:
                cliente = clients[h_int % len(clients)]
                faena = SITES_ARICA[0] if sucursal == "Sucursal Arica" else SITES_AH[h_int % len(SITES_AH)]
                base_lat, base_lng = SITE_COORDS[faena]
                # Pequeño jitter determinista para no apilar pines exactamente encima
                lat = round(base_lat + (((h_int % 21) - 10) * 0.0014), 6)
                lng = round(base_lng + ((((h_int // 21) % 21) - 10) * 0.0014), 6)
                fecha_inicio = today - timedelta(days=10 + (h_int % 55))
                turno = turnos[(h_int // 5) % len(turnos)]
                cuadrilla = cuadrillas[(h_int // 15) % 3]

                # Perfiles realistas de semáforo: ~64% Al Día, ~22% Alerta >=80%, ~14% Crítico
                bucket = h_bucket % 100
                if bucket < 14:
                    horas_ciclo = int(pauta * (1.03 + (bucket % 10) * 0.015))
                    horas_mes = 174 + (bucket % 24)
                elif bucket < 36:
                    horas_ciclo = int(pauta * (0.81 + (bucket % 16) * 0.01))
                    horas_mes = 135 + (bucket % 32)
                else:
                    horas_ciclo = int(pauta * (0.18 + (bucket % 55) * 0.01))
                    horas_mes = 65 + (bucket % 95)
                horometro_total = horas_ciclo + ((h_int % 12) * pauta)
                eventos = max(1, horometro_total // pauta)
            else:
                cliente = None
                faena = "Bodega Sucursal Arica" if sucursal == "Sucursal Arica" else "Bodega Casa Matriz Alto Hospicio"
                lat, lng = SITE_COORDS[faena]
                fecha_inicio = None
                turno = "Día"
                cuadrilla = "Cuadrilla Taller"
                horometro_total = (h_int % 4) * 120
                horas_ciclo = horometro_total % pauta
                horas_mes = 0
                eventos = horometro_total // pauta

            eq_obj = Equipo.objects.create(
                codigo_interno=codigo,
                ppu=ppu,
                maquinaria_raw=maq_raw,
                marca=marca,
                modelo=modelo,
                categoria=cat,
                subcategoria=subcat,
                subtipo=subtipo,
                sucursal=sucursal,
                cuadrilla=cuadrilla,
                turno=turno,
                horometro_total=horometro_total,
                horas_ciclo=horas_ciclo,
                pauta_horas=pauta,
                horas_mes=horas_mes,
                eventos_mantencion=eventos,
                arrendado=arrendado,
                cliente=cliente,
                fecha_inicio_contrato=fecha_inicio,
                faena=faena,
                latitud=lat,
                longitud=lng,
                ficha_tecnica_nosql={
                    "origen_catastro": "Equipos.xlsx",
                    "maquinaria_original": maq_raw,
                    "norma_sgi": ["ISO 9001:2015", "ISO 45001:2018"],
                    "intervalo_pauta_h": pauta,
                    "tope_arriendo_mensual_h": 170,
                },
                activo=True,
            )
            if arrendado and cliente is not None:
                key = (cliente.pk, faena)
                if key not in contratos_map:
                    contratos_map[key] = ContratoArriendo.objects.create(
                        cliente=cliente, fecha_inicio=fecha_inicio, faena=faena, turno=turno, activo=True
                    )
                contratos_map[key].equipos.add(eq_obj)
            created += 1

        for sku, nom, fam, stk, smin, precio in DEFAULT_REPUESTOS:
            Repuesto.objects.get_or_create(
                sku=sku,
                defaults={
                    "nombre": nom,
                    "familia_compatible": fam,
                    "stock_actual": stk,
                    "stock_minimo": smin,
                    "precio_unitario_clp": precio,
                },
            )
        rbac_created = seed_rbac_users()
        self.stdout.write(
            self.style.SUCCESS(
                f"Importación completada: {created} equipos cargados, {skipped} omitidos | Usuarios RBAC inicializados ({rbac_created} nuevos, clave inicial: Vilas2026!)."
            )
        )
