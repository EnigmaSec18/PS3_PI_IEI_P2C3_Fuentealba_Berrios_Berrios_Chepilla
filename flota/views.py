import csv
import hmac
import io
import json
import os
from datetime import date

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from PIL import Image

from .forms import ActualizarHorometroForm, AltaEquipoForm
from .models import (
    AuditoriaNoSQL,
    BajaEquipo,
    Cliente,
    ContratoArriendo,
    Equipo,
    FotoModelo,
    OrdenTrabajo,
    RegistroHorometro,
    Repuesto,
)
from .services import procesar_lectura_horometro_unificada
from .taxonomy import CUADRILLAS, RBAC_PERMISSIONS, RBAC_ROLES, SITE_COORDS, SUCURSALES, TAXONOMY, TURNOS


def get_active_role(request) -> str:
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return "Gerencia"
    if user.is_superuser:
        return "Administrador TI"
    group_names = set(user.groups.values_list("name", flat=True))
    for role in RBAC_ROLES:
        if role in group_names:
            return role
    return "Gerencia"


def has_perm(request, action: str) -> bool:
    return action in RBAC_PERMISSIONS.get(get_active_role(request), set())


ALLOWED_IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_IMG_BYTES = 5 * 1024 * 1024  # 5 MB


def validar_imagen_subida(archivo) -> str | None:
    """Valida extensión, tamaño (<= 5 MB) y firma real con Pillow (OWASP)."""
    ext = os.path.splitext(archivo.name or "")[1].lower()
    if ext not in ALLOWED_IMG_EXTS:
        return "Formato no permitido. Usa únicamente JPG, PNG o WEBP."
    if archivo.size > MAX_IMG_BYTES:
        return "La imagen supera el límite máximo permitido de 5 MB."
    try:
        archivo.seek(0)
        with Image.open(archivo) as im:
            im.verify()
        archivo.seek(0)
    except Exception:
        return "El archivo no corresponde a una imagen válida o está dañado."
    return None


def registrar_auditoria_nosql(request, modulo: str, accion: str, payload: dict) -> None:
    """Guarda un documento JSON inmutable de trazabilidad SGI en AuditoriaNoSQL."""
    user = getattr(request, "user", None)
    uname = user.username if (user and user.is_authenticated) else "anonimo"
    AuditoriaNoSQL.objects.create(
        modulo=modulo,
        accion=accion,
        usuario=uname,
        rol=get_active_role(request),
        payload_json=payload,
    )



def normalizar_rut(rut_raw: str) -> str:
    limpio = rut_raw.strip().upper().replace(".", "").replace(" ", "")
    if "-" not in limpio and len(limpio) >= 2:
        limpio = f"{limpio[:-1]}-{limpio[-1]}"
    return limpio


def sanitizar_celda_excel(valor):
    if isinstance(valor, str) and valor and valor[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def parse_fecha(valor, default: date) -> date | None:
    """Devuelve la fecha ISO (YYYY-MM-DD) o None si el texto es inválido."""
    if not valor:
        return default
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return None


def rbac_context(request) -> dict:
    role = get_active_role(request)
    perms = RBAC_PERMISSIONS.get(role, set())
    return {
        "active_role": role,
        "rbac_roles": RBAC_ROLES,
        "can_edit": role != "Gerencia",
        "can_create_machine": "create_machine" in perms,
        "can_manage_contracts": "manage_contracts" in perms,
        "can_update_horometro": "update_horometro" in perms,
        "can_close_ot": "close_ot" in perms,
        "can_decommission": "decommission" in perms,
        "can_view_audit": role in ("Administrador TI", "Gerencia"),
        "is_debug_mode": settings.DEBUG,
    }


LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 300  # 5 minutos (ISO/IEC 27001 A.8.5)


def _client_ip(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        return xff.split(",")[0].strip()[:45]
    return (request.META.get("REMOTE_ADDR") or "0.0.0.0")[:45]


def _login_cache_key(request, username: str) -> str:
    return f"sgi_login_fail:{_client_ip(request)}:{username.lower()[:64]}"


# -----------------------------------------------------------------------------
# AUTENTICACIÓN UNIFICADA (ISO/IEC 27001 + OWASP + DEMO SOLO DEBUG)
# -----------------------------------------------------------------------------
def login_view(request):
    if request.user.is_authenticated:
        return redirect("flota:dashboard")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        ip = _client_ip(request)
        key = _login_cache_key(request, username)
        intentos = cache.get(key, 0)

        if intentos >= LOGIN_MAX_ATTEMPTS:
            AuditoriaNoSQL.objects.create(
                modulo="Seguridad / Login",
                accion="Bloqueo Fuerza Bruta (ISO 27001 A.8.5)",
                usuario=username or "desconocido",
                rol="No Autenticado",
                payload_json={"ip": ip, "intentos": intentos, "bloqueo_seg": LOGIN_LOCKOUT_SECONDS},
            )
            messages.error(
                request,
                "Cuenta bloqueada temporalmente por seguridad tras 5 intentos fallidos (ISO/IEC 27001). Espera 5 minutos.",
            )
            return render(
                request,
                "flota/login.html",
                {"next": request.POST.get("next", ""), "demo_accounts": []},
                status=429,
            )

        user = authenticate(request, username=username, password=password)
        if user is not None and user.is_active:
            cache.delete(key)
            login(request, user)
            request.session.cycle_key()  # Previene Session Fixation (OWASP / ISO 27001)
            AuditoriaNoSQL.objects.create(
                modulo="Seguridad / Login",
                accion="Inicio de Sesión Exitoso",
                usuario=user.username,
                rol=get_active_role(request),
                payload_json={"ip": ip, "metodo": "credenciales"},
            )
            next_url = request.POST.get("next") or request.GET.get("next") or ""
            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            ):
                return redirect(next_url)
            return redirect("flota:dashboard")

        nuevo_conteo = intentos + 1
        cache.set(key, nuevo_conteo, timeout=LOGIN_LOCKOUT_SECONDS)
        AuditoriaNoSQL.objects.create(
            modulo="Seguridad / Login",
            accion="Intento de Acceso Fallido",
            usuario=username or "vacio",
            rol="No Autenticado",
            payload_json={"ip": ip, "intento_nro": nuevo_conteo},
        )
        restantes = max(0, LOGIN_MAX_ATTEMPTS - nuevo_conteo)
        messages.error(
            request,
            f"Credenciales inválidas. Intentos restantes antes de bloqueo temporal: {restantes}.",
        )

    demo_accounts = [
        ("admin_ti", "Administrador TI", "Acceso total + Panel Admin"),
        ("planificador", "Planificador", "Alta, contratos y bajas"),
        ("jefe_taller", "Jefe de Taller", "Horómetros, OT y bajas"),
        ("tecnico", "Técnico de Taller", "Horómetros y cierre de OT"),
        ("gerencia", "Gerencia", "Solo lectura y KPIs"),
    ]
    return render(
        request,
        "flota/login.html",
        {
            "next": request.GET.get("next", ""),
            "demo_accounts": demo_accounts if settings.DEBUG else [],
        },
    )


@require_POST
def demo_login_view(request):
    """Acceso rápido de demostración por rol: estrictamente bloqueado en producción (DEBUG=False)."""
    if not settings.DEBUG:
        raise Http404("Acceso rápido de demostración deshabilitado en producción.")
    username = request.POST.get("username", "").strip()
    allowed = {"admin_ti", "planificador", "jefe_taller", "tecnico", "gerencia"}
    if username not in allowed:
        messages.error(request, "Perfil de demostración inválido.")
        return redirect("flota:login")
    user = User.objects.filter(username=username, is_active=True).first()
    if not user:
        messages.warning(
            request,
            "Primero ejecuta `python manage.py importar_equipos Equipos.xlsx` o `python manage.py crear_usuarios_rbac`.",
        )
        return redirect("flota:login")
    login(request, user)
    request.session.cycle_key()
    AuditoriaNoSQL.objects.create(
        modulo="Seguridad / Login",
        accion="Inicio de Sesión Demo (DEBUG)",
        usuario=user.username,
        rol=get_active_role(request),
        payload_json={"ip": _client_ip(request), "metodo": "demo_rbac"},
    )
    messages.info(request, f"Sesión iniciada como {user.get_full_name() or user.username} ({get_active_role(request)}).")
    return redirect("flota:dashboard")


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        registrar_auditoria_nosql(
            request,
            "Seguridad / Login",
            "Cierre de Sesión",
            {"ip": _client_ip(request)},
        )
    logout(request)
    messages.info(request, "Sesión cerrada correctamente.")
    return redirect("flota:login")


def _filter_queryset(request):
    qs = Equipo.objects.filter(activo=True).select_related("cliente")
    sede = request.GET.get("sede", "ALL")
    cat = request.GET.get("cat", "ALL")
    subcat = request.GET.get("subcat", "ALL")
    subtipo = request.GET.get("subtipo", "ALL")
    modelo = request.GET.get("modelo", "ALL")
    cuadrilla = request.GET.get("cuadrilla", "ALL")
    turno = request.GET.get("turno", "ALL")
    rango = request.GET.get("rango", "ALL")
    estado = request.GET.get("estado", "ALL")

    if sede != "ALL":
        qs = qs.filter(sucursal=sede)
    if cat != "ALL":
        qs = qs.filter(categoria=cat)
    if subcat != "ALL":
        qs = qs.filter(subcategoria=subcat)
    if subtipo != "ALL":
        qs = qs.filter(subtipo=subtipo)
    if modelo != "ALL":
        qs = qs.filter(modelo=modelo)
    if cuadrilla != "ALL":
        qs = qs.filter(cuadrilla=cuadrilla)
    if turno != "ALL":
        qs = qs.filter(turno=turno)
    if rango == "0-500":
        qs = qs.filter(horometro_total__lte=500)
    elif rango == "501-2000":
        qs = qs.filter(horometro_total__gt=500, horometro_total__lte=2000)
    elif rango == "2001+":
        qs = qs.filter(horometro_total__gt=2000)

    items = [e.to_dict() for e in qs]
    if estado != "ALL":
        items = [x for x in items if x["semaforo"]["code"] == estado]
    return items


# -----------------------------------------------------------------------------
# 1. DASHBOARD PRINCIPAL
# -----------------------------------------------------------------------------
@login_required
def dashboard_view(request):
    models_list = sorted(
        set(Equipo.objects.filter(activo=True).values_list("modelo", flat=True))
    )
    context = {
        "active_nav": "dashboard",
        "taxonomy_json": json.dumps(TAXONOMY, ensure_ascii=False),
        "sucursales": [s[0] for s in SUCURSALES],
        "cuadrillas": [c[0] for c in CUADRILLAS],
        "turnos": TURNOS,
        "models_list": models_list,
    }
    return render(request, "flota/dashboard.html", context)


# -----------------------------------------------------------------------------
# 2. GESTIÓN DE ARRIENDOS Y FLOTA
# -----------------------------------------------------------------------------
@login_required
def arriendos_view(request):
    q = request.GET.get("q", "").strip()
    filtro_disp = request.GET.get("disp", "ALL")
    qs = Equipo.objects.filter(activo=True).select_related("cliente")
    if filtro_disp == "bodega":
        qs = qs.filter(arrendado=False)
    elif filtro_disp == "arrendado":
        qs = qs.filter(arrendado=True)
    if q:
        qs = qs.filter(
            Q(codigo_interno__icontains=q)
            | Q(marca__icontains=q)
            | Q(modelo__icontains=q)
            | Q(subcategoria__icontains=q)
            | Q(subtipo__icontains=q)
            | Q(cliente__razon_social__icontains=q)
        )
    paginator = Paginator(qs, 18)
    page_obj = paginator.get_page(request.GET.get("page"))

    fotos_modelo = {
        (fm.marca.upper(), fm.modelo.upper()): fm.imagen.url
        for fm in FotoModelo.objects.all()
        if fm.imagen
    }
    for eq in page_obj:
        if eq.imagen:
            eq.card_image_url = eq.imagen.url
            eq.card_image_source = "Foto propia"
        elif (eq.marca.upper(), eq.modelo.upper()) in fotos_modelo:
            eq.card_image_url = fotos_modelo[(eq.marca.upper(), eq.modelo.upper())]
            eq.card_image_source = "Foto del modelo"
        else:
            eq.card_image_url = static(eq.imagen_defecto_static)
            eq.card_image_source = "Catálogo base"

    context = {
        "active_nav": "arriendos",
        "taxonomy_json": json.dumps(TAXONOMY, ensure_ascii=False),
        "clientes": Cliente.objects.filter(activo=True),
        "disponibles": Equipo.objects.filter(activo=True, arrendado=False),
        "page_obj": page_obj,
        "q": q,
        "filtro_disp": filtro_disp,
        "sites": [s for s in SITE_COORDS.keys() if not s.startswith("Bodega")],
        "today_iso": timezone.localdate().isoformat(),
    }
    return render(request, "flota/arriendos.html", context)


@login_required
@require_POST
def alta_equipo_view(request):
    if not has_perm(request, "create_machine"):
        messages.error(request, f"El perfil {get_active_role(request)} no tiene permiso para dar de alta equipos.")
        return redirect("flota:arriendos")

    imagen = request.FILES.get("imagen")
    if imagen:
        err_img = validar_imagen_subida(imagen)
        if err_img:
            messages.error(request, err_img)
            return redirect("flota:arriendos")

    form = AltaEquipoForm(request.POST)
    if form.is_valid():
        eq = form.save()
        if imagen:
            eq.imagen = imagen
            eq.save(update_fields=["imagen"])
        registrar_auditoria_nosql(
            request,
            "Flota",
            "Alta de Maquinaria (0 h)",
            {
                "equipo": eq.codigo_interno,
                "marca": eq.marca,
                "modelo": eq.modelo,
                "categoria": eq.categoria,
                "sucursal": eq.sucursal,
                "pauta_horas": eq.pauta_horas,
            },
        )
        messages.success(
            request,
            f"Equipo {eq.codigo_interno} ({eq.marca} {eq.modelo}) ingresado en {eq.sucursal} con Horómetro inicial = 0 h.",
        )
    else:
        messages.error(request, f"Revisa los campos del formulario: {form.errors.as_text()}")
    return redirect("flota:arriendos")


@login_required
@require_POST
def subir_foto_equipo_view(request, pk):
    if not has_perm(request, "create_machine"):
        messages.error(request, f"El perfil {get_active_role(request)} no tiene permiso para cargar fotografías.")
        return redirect("flota:arriendos")

    eq = get_object_or_404(Equipo, pk=pk, activo=True)
    imagen = request.FILES.get("imagen")
    if not imagen:
        messages.warning(request, "Selecciona una imagen (JPG, PNG o WEBP) antes de guardar.")
        return redirect("flota:arriendos")

    err_img = validar_imagen_subida(imagen)
    if err_img:
        messages.error(request, err_img)
        return redirect("flota:arriendos")

    aplicar_modelo = request.POST.get("aplicar_a_modelo") == "1"
    if aplicar_modelo:
        fm, _ = FotoModelo.objects.get_or_create(marca=eq.marca.upper(), modelo=eq.modelo.upper())
        fm.imagen = imagen
        fm.save()
        messages.success(
            request,
            f"Fotografía actualizada para todos los equipos modelo {eq.marca} {eq.modelo}.",
        )
    else:
        eq.imagen = imagen
        eq.save(update_fields=["imagen"])
        messages.success(request, f"Fotografía actualizada para el equipo {eq.codigo_interno}.")
    registrar_auditoria_nosql(
        request,
        "Flota",
        "Carga de Fotografía" + (" (Modelo)" if aplicar_modelo else " (Equipo)"),
        {"equipo": eq.codigo_interno, "modelo": f"{eq.marca} {eq.modelo}", "aplicado_a_modelo": aplicar_modelo},
    )
    referer = request.META.get("HTTP_REFERER", "")
    if referer and url_has_allowed_host_and_scheme(
        referer, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(referer)
    return redirect("flota:arriendos")


@login_required
@require_POST
def crear_contrato_view(request):
    if not has_perm(request, "manage_contracts"):
        messages.error(request, f"El perfil {get_active_role(request)} no tiene permiso para crear contratos.")
        return redirect("flota:arriendos")

    hoy = timezone.localdate()
    fecha_inicio = parse_fecha(request.POST.get("fecha_inicio"), hoy)
    if fecha_inicio is None:
        messages.error(request, "La fecha de inicio no es válida (use AAAA-MM-DD).")
        return redirect("flota:arriendos")

    faena = request.POST.get("faena", "")
    sitios_validos = [s for s in SITE_COORDS if not s.startswith("Bodega")]
    if faena not in sitios_validos:
        messages.error(request, "Selecciona una faena válida de la lista.")
        return redirect("flota:arriendos")

    turno = request.POST.get("turno", "Día")
    if turno not in {v for v, _ in TURNOS}:
        messages.error(request, "Selecciona un turno válido.")
        return redirect("flota:arriendos")

    eq_ids = [i for i in request.POST.getlist("equipos_ids") if i.isdigit()]
    if not eq_ids:
        messages.warning(request, "Selecciona al menos una máquina disponible en bodega.")
        return redirect("flota:arriendos")

    crear_nuevo = request.POST.get("crear_nuevo_cliente") == "1"
    if crear_nuevo:
        razon = request.POST.get("nc_razon", "").strip()
        rut = normalizar_rut(request.POST.get("nc_rut", ""))
        if not razon or not rut:
            messages.warning(request, "Debes ingresar Razón Social y RUT para crear un nuevo cliente.")
            return redirect("flota:arriendos")
    else:
        cliente_id = request.POST.get("cliente_id", "")
        if not cliente_id.isdigit():
            messages.warning(request, "Selecciona un cliente existente.")
            return redirect("flota:arriendos")

    base_lat, base_lng = SITE_COORDS[faena]
    es_futuro = fecha_inicio > hoy

    with transaction.atomic():
        equipos = list(
            Equipo.objects.select_for_update().filter(pk__in=eq_ids, activo=True, arrendado=False)
        )
        if not equipos:
            messages.error(request, "Ninguna de las máquinas seleccionadas sigue disponible en bodega.")
            return redirect("flota:arriendos")
        cliente = (
            Cliente.objects.get_or_create(rut=rut, defaults={"razon_social": razon})[0]
            if crear_nuevo
            else get_object_or_404(Cliente, pk=int(cliente_id))
        )

        contrato = ContratoArriendo.objects.create(
            cliente=cliente, fecha_inicio=fecha_inicio, faena=faena, turno=turno, activo=True
        )
        for idx, eq in enumerate(equipos):
            eq.arrendado = True
            eq.cliente = cliente
            eq.fecha_inicio_contrato = fecha_inicio
            eq.faena = faena
            eq.turno = turno
            eq.horas_mes = 0
            eq.latitud = round(base_lat + idx * 0.002, 6)
            eq.longitud = round(base_lng + idx * 0.002, 6)
            eq.save()
        contrato.equipos.add(*equipos)

        registrar_auditoria_nosql(
            request,
            "Arriendos",
            "Activación Contrato Multi-Equipo",
            {
                "contrato_id": contrato.pk,
                "cliente": cliente.razon_social,
                "rut": cliente.rut,
                "faena": faena,
                "fecha_inicio": fecha_inicio.isoformat(),
                "equipos": [e.codigo_interno for e in equipos],
            },
        )

    omitidas = len(eq_ids) - len(equipos)
    aviso = f" ({omitidas} ya no estaba(n) disponible(s))" if omitidas > 0 else ""
    msg = (
        f"Contrato #{contrato.pk} programado para {cliente.razon_social} ({len(equipos)} eq.{aviso}). El tope 170 h/mes inicia el {fecha_inicio}."
        if es_futuro
        else f"Contrato #{contrato.pk} activado para {cliente.razon_social} con {len(equipos)} equipo(s) en {faena}{aviso}."
    )
    messages.success(request, msg)
    return redirect("flota:arriendos")


# -----------------------------------------------------------------------------
# 3. MAPA GPS EN TERRENO
# -----------------------------------------------------------------------------
@login_required
def gps_view(request):
    return render(request, "flota/gps.html", {"active_nav": "gps"})


# -----------------------------------------------------------------------------
# 4. MANTENIMIENTO Y SEMÁFORO
# -----------------------------------------------------------------------------
@login_required
def mantenimiento_view(request):
    activos = list(Equipo.objects.filter(activo=True).select_related("cliente"))
    alertas = [e for e in activos if e.semaforo["code"] in ("critico", "alerta")]
    alertas.sort(key=lambda e: (0 if e.semaforo["code"] == "critico" else 1, -e.pct_pauta))

    repuestos = list(Repuesto.objects.all())
    context = {
        "active_nav": "mantenimiento",
        "taxonomy_json": json.dumps(TAXONOMY, ensure_ascii=False),
        "equipos": activos,
        "alertas": alertas[:48],
        "total_alertas": len(alertas),
        "ultimas_ot": OrdenTrabajo.objects.select_related("equipo", "repuesto_utilizado")[:10],
        "repuestos": repuestos,
        "bajo_stock_count": sum(1 for r in repuestos if r.bajo_stock),
        "tipos_ot": OrdenTrabajo.TIPO_CHOICES,
    }
    return render(request, "flota/mantenimiento.html", context)


@login_required
@require_POST
def actualizar_horometro_view(request):
    if not has_perm(request, "update_horometro"):
        messages.error(request, f"El perfil {get_active_role(request)} solo tiene permisos de lectura.")
        return redirect("flota:mantenimiento")

    form = ActualizarHorometroForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Regla RF-02: ingresa valores numéricos enteros y no negativos (equipo, lectura y horas mes).")
        return redirect("flota:mantenimiento")
    nueva = form.cleaned_data["nueva_lectura"]
    h_mes = form.cleaned_data["horas_mes"]

    eq_obj = get_object_or_404(Equipo, pk=form.cleaned_data["equipo_id"], activo=True)
    try:
        res = procesar_lectura_horometro_unificada(
            identificador=eq_obj.codigo_interno,
            nueva_lectura=nueva,
            horas_mes=h_mes,
            origen="MANUAL",
            usuario=request.user.username,
            rol=get_active_role(request),
        )
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("flota:mantenimiento")

    sem = res["semaforo"]
    alerta_txt = " · Alerta preventiva enviada por correo." if res["alerta_disparada"] else ""
    messages.success(
        request,
        f"Horómetro de {res['codigo_interno']} actualizado a {nueva} h. Estado: {sem['emoji']} {sem['label']} ({sem['motivo']}){alerta_txt}.",
    )
    return redirect("flota:mantenimiento")


@login_required
@require_POST
def importar_horometros_masivo_view(request):
    """Carga masiva semanal o de contingencia offline (RNF-10) desde planilla CSV o Excel (.xlsx)."""
    if not has_perm(request, "update_horometro"):
        messages.error(request, f"El perfil {get_active_role(request)} no tiene permiso para actualizar horómetros.")
        return redirect("flota:mantenimiento")

    archivo = request.FILES.get("archivo_horometros")
    if not archivo:
        messages.warning(request, "Selecciona un archivo .csv o .xlsx con columnas: codigo_interno, horometro_total, horas_mes.")
        return redirect("flota:mantenimiento")

    ext = os.path.splitext(archivo.name or "")[1].lower()
    filas = []
    try:
        if ext == ".csv":
            decoded = archivo.read().decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(decoded))
            for row in reader:
                filas.append({k.strip().lower(): (v or "").strip() for k, v in row.items() if k})
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(archivo, data_only=True)
            ws = wb.active
            headers = [str(c.value or "").strip().lower() for c in ws[1]]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not any(row):
                    continue
                filas.append({headers[i]: ("" if row[i] is None else str(row[i]).strip()) for i in range(len(headers)) if headers[i]})
        else:
            messages.error(request, "Formato no soportado. Sube únicamente archivos .csv o .xlsx.")
            return redirect("flota:mantenimiento")
    except Exception as exc:
        messages.error(request, f"No se pudo leer la planilla: {exc}")
        return redirect("flota:mantenimiento")

    actualizados = 0
    errores = []
    for idx, row in enumerate(filas, start=2):
        ident = row.get("codigo_interno") or row.get("codigo") or row.get("ppu") or row.get("patente")
        lect_raw = row.get("horometro_total") or row.get("horometro") or row.get("lectura")
        hmes_raw = row.get("horas_mes")
        if not ident or not lect_raw:
            errores.append(f"Fila {idx}: faltan columnas obligatorias (codigo_interno / horometro_total).")
            continue
        try:
            lect_val = int(float(lect_raw))
            hmes_val = int(float(hmes_raw)) if hmes_raw not in (None, "") else None
            procesar_lectura_horometro_unificada(
                identificador=ident,
                nueva_lectura=lect_val,
                horas_mes=hmes_val,
                origen="CARGA_MASIVA_PLANILLA",
                usuario=request.user.username,
                rol=get_active_role(request),
            )
            actualizados += 1
        except (ValueError, LookupError) as exc:
            errores.append(f"Fila {idx} ({ident}): {exc}")

    if actualizados:
        messages.success(
            request,
            f"Carga masiva completada: {actualizados} equipo(s) actualizado(s) correctamente."
            + (f" ({len(errores)} fila(s) omitida(s))." if errores else ""),
        )
    if errores:
        resumen_err = " | ".join(errores[:3])
        messages.warning(request, f"Detalle filas rechazadas: {resumen_err}")
    return redirect("flota:mantenimiento")


@login_required
@require_POST
def cerrar_ot_view(request, pk):
    if not has_perm(request, "close_ot"):
        messages.error(request, f"El perfil {get_active_role(request)} no puede cerrar Órdenes de Trabajo.")
        return redirect("flota:mantenimiento")

    tipo_ot = request.POST.get("tipo_ot", "Preventivo")
    tipos_validos = {v for v, _ in OrdenTrabajo.TIPO_CHOICES}
    if tipo_ot not in tipos_validos:
        tipo_ot = "Preventivo"

    mecanico = request.POST.get("mecanico_responsable", "").strip() or "Técnico Turno Taller"
    repuesto_id = request.POST.get("repuesto_id", "").strip()
    try:
        cantidad = max(0, int(request.POST.get("cantidad_repuesto", "0") or "0"))
    except ValueError:
        cantidad = 0

    with transaction.atomic():
        eq = get_object_or_404(Equipo.objects.select_for_update(), pk=pk, activo=True)
        repuesto = None
        if repuesto_id.isdigit() and cantidad > 0:
            repuesto = Repuesto.objects.select_for_update().filter(pk=int(repuesto_id)).first()
            if repuesto:
                if repuesto.stock_actual < cantidad:
                    messages.error(
                        request,
                        f"Stock insuficiente de {repuesto.sku} (disponible: {repuesto.stock_actual}, solicitado: {cantidad}).",
                    )
                    return redirect("flota:mantenimiento")
                repuesto.stock_actual -= cantidad
                repuesto.save(update_fields=["stock_actual", "actualizado_en"])

        if tipo_ot == "Preventivo":
            eq.horas_ciclo = 0
        eq.eventos_mantencion += 1
        eq.save()

        ot = OrdenTrabajo.objects.create(
            equipo=eq,
            tipo=tipo_ot,
            mecanico_responsable=mecanico,
            repuesto_utilizado=repuesto,
            cantidad_repuesto=cantidad if repuesto else 0,
            horometro_cierre=eq.horometro_total,
            rol_usuario=get_active_role(request),
        )
        registrar_auditoria_nosql(
            request,
            "Mantenimiento",
            f"Cierre OT ({tipo_ot})",
            {
                "ot_id": ot.pk,
                "equipo": eq.codigo_interno,
                "tipo": tipo_ot,
                "mecanico": mecanico,
                "repuesto_sku": repuesto.sku if repuesto else None,
                "cantidad": cantidad if repuesto else 0,
                "horometro_cierre": eq.horometro_total,
            },
        )
    extra_rep = f" · Descontado {cantidad}x {repuesto.sku}" if repuesto else ""
    messages.success(
        request,
        f"OT {tipo_ot} cerrada para {eq.codigo_interno} (Mecánico: {mecanico}){extra_rep}.",
    )
    return redirect("flota:mantenimiento")


@login_required
@require_POST
def reponer_repuesto_view(request, pk):
    if not has_perm(request, "close_ot"):
        messages.error(request, f"El perfil {get_active_role(request)} no tiene permiso para reponer inventario.")
        return redirect("flota:mantenimiento")
    with transaction.atomic():
        rep = get_object_or_404(Repuesto.objects.select_for_update(), pk=pk)
        rep.stock_actual += 10
        rep.save(update_fields=["stock_actual", "actualizado_en"])
        registrar_auditoria_nosql(
            request,
            "Repuestos",
            "Reposición de Stock (+10)",
            {"sku": rep.sku, "stock_actual": rep.stock_actual},
        )
    messages.success(request, f"Stock repuesto (+10) para {rep.sku}. Disponible: {rep.stock_actual}.")
    return redirect("flota:mantenimiento")


# -----------------------------------------------------------------------------
# 5. BAJAS DE EQUIPOS Y DESTINO OPERATIVO
# -----------------------------------------------------------------------------
@login_required
def bajas_view(request):
    activos = Equipo.objects.filter(activo=True).select_related("cliente")
    stock_bodega = activos.filter(arrendado=False)
    context = {
        "active_nav": "bajas",
        "equipos_activos": activos,
        "stock_bodega": stock_bodega,
        "historial_bajas": BajaEquipo.objects.select_related("equipo", "equipo_sustituto")[:30],
        "today_iso": timezone.localdate().isoformat(),
    }
    return render(request, "flota/bajas.html", context)


@login_required
@require_POST
def registrar_baja_view(request):
    if not has_perm(request, "decommission"):
        messages.error(request, f"El perfil {get_active_role(request)} no puede dar de baja equipos.")
        return redirect("flota:bajas")

    equipo_id = request.POST.get("equipo_id", "")
    if not equipo_id.isdigit():
        messages.error(request, "Selecciona un equipo válido.")
        return redirect("flota:bajas")
    fecha_baja = parse_fecha(request.POST.get("fecha_baja"), timezone.localdate())
    if fecha_baja is None:
        messages.error(request, "La fecha de baja no es válida (use AAAA-MM-DD).")
        return redirect("flota:bajas")
    motivo = request.POST.get("motivo", "").strip()
    if not motivo:
        messages.warning(request, "El motivo de baja es obligatorio.")
        return redirect("flota:bajas")

    with transaction.atomic():
        eq = get_object_or_404(Equipo.objects.select_for_update(), pk=int(equipo_id), activo=True)
        estaba_arrendado = eq.arrendado
        cliente_ant = eq.cliente.razon_social if eq.cliente else "Bodega / Pañol"
        tipo_accion = "bodega"
        sustituto = None
        obs = "Retiro directo desde Bodega / Pañol sin impacto en faena."

        if estaba_arrendado:
            accion = request.POST.get("accion_faena", "")
            if accion not in ("reemplazo", "taller"):
                messages.warning(request, "El equipo está arrendado: elige Reemplazar desde Bodega o Enviar a Taller.")
                return redirect("flota:bajas")
            tipo_accion = accion
            if accion == "reemplazo":
                sust_id = request.POST.get("sustituto_id", "")
                sustituto = (
                    Equipo.objects.select_for_update()
                    .filter(pk=int(sust_id), activo=True, arrendado=False)
                    .first()
                    if sust_id.isdigit()
                    else None
                )
                if not sustituto:
                    messages.error(request, "Debes seleccionar una máquina sustituta disponible en Bodega/Pañol.")
                    return redirect("flota:bajas")
                sustituto.arrendado = True
                sustituto.cliente = eq.cliente
                sustituto.fecha_inicio_contrato = fecha_baja
                sustituto.faena = eq.faena
                sustituto.turno = eq.turno
                sustituto.latitud = eq.latitud
                sustituto.longitud = eq.longitud
                sustituto.save()
                for contrato in eq.contratos.filter(activo=True):
                    contrato.equipos.remove(eq)
                    contrato.equipos.add(sustituto)
                obs = f"Reemplazo inmediato por {sustituto.codigo_interno} ({sustituto.marca} {sustituto.modelo}) manteniendo contrato de {cliente_ant}."
            else:
                obs = f"Derivado a Taller / Mantención Correctiva profunda para evaluación de reparación o desarme (faena {eq.faena} notificada)."

        eq.activo = False
        eq.arrendado = False
        eq.save()

        BajaEquipo.objects.create(
            equipo=eq,
            fecha_baja=fecha_baja,
            motivo=motivo,
            estaba_arrendado=estaba_arrendado,
            cliente_anterior=cliente_ant,
            tipo_accion=tipo_accion,
            equipo_sustituto=sustituto,
            observacion=obs,
        )
        registrar_auditoria_nosql(
            request,
            "Bajas",
            f"Baja ({tipo_accion})",
            {"equipo": eq.codigo_interno, "motivo": motivo, "sustituto": sustituto.codigo_interno if sustituto else None},
        )
    messages.success(request, f"Baja registrada para {eq.codigo_interno}. {obs}")
    return redirect("flota:bajas")


# -----------------------------------------------------------------------------
# ENDPOINTS JSON (/api/flota/, /api/gps/, /api/kpi/, /api/telemetria/teltonika/)
# -----------------------------------------------------------------------------
@login_required
def api_flota(request):
    items = _filter_queryset(request)
    return JsonResponse({"count": len(items), "results": items})


@login_required
def api_gps(request):
    estado = request.GET.get("estado", "ALL")
    qs = Equipo.objects.filter(activo=True, arrendado=True).select_related("cliente")
    items = [e.to_dict() for e in qs]
    if estado != "ALL":
        items = [x for x in items if x["semaforo"]["code"] == estado]
    return JsonResponse({"count": len(items), "pins": items})


@login_required
def api_kpi(request):
    items = _filter_queryset(request)
    total = len(items)
    normal = sum(1 for x in items if x["semaforo"]["code"] == "normal")
    alerta = sum(1 for x in items if x["semaforo"]["code"] == "alerta")
    critico = sum(1 for x in items if x["semaforo"]["code"] == "critico")
    arrendados = sum(1 for x in items if x["arrendado"])
    return JsonResponse({
        "total": total,
        "arrendados": arrendados,
        "bodega": total - arrendados,
        "normal": normal,
        "alerta": alerta,
        "critico": critico,
    })


@csrf_exempt
@require_POST
def api_telemetria_teltonika(request):
    """
    Endpoint REST para recepción de tramas de horómetro GPS Teltonika
    (parámetro AVL ID 247 / CAN J1939 SPN 247 o ignición DIN1).
    Acepta cabecera 'X-API-Key' (integración M2M) o sesión autenticada (simulador SGI).
    """
    api_key_recibida = request.headers.get("X-API-Key", "").strip()
    api_key_valida = getattr(settings, "TELTONIKA_API_KEY", "VM-TELTONIKA-SGI-2026-TOKEN")

    auth_token = bool(api_key_recibida and hmac.compare_digest(api_key_recibida, api_key_valida))
    auth_sesion = bool(request.user and request.user.is_authenticated)

    if not (auth_token or auth_sesion):
        return JsonResponse({"ok": False, "error": "No autorizado. Cabecera X-API-Key inválida o ausente."}, status=401)

    try:
        data = json.loads(request.body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Payload JSON malformado."}, status=400)

    identificador = data.get("codigo_interno") or data.get("ppu") or data.get("patente")
    if not identificador:
        return JsonResponse({"ok": False, "error": "Debe especificar 'codigo_interno' o 'ppu'."}, status=400)

    horometro_raw = data.get("horometro_total") or data.get("horometro") or data.get("engine_hours")
    io_dict = data.get("io", {}) if isinstance(data.get("io"), dict) else {}

    # Teltonika AVL ID 247 reporta Engine Work Time en segundos -> convertir a horas enteras
    if horometro_raw is None and "247" in io_dict:
        try:
            horometro_raw = int(round(float(io_dict["247"]) / 3600.0))
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "Valor AVL ID 247 inválido."}, status=400)

    if horometro_raw is None:
        return JsonResponse({"ok": False, "error": "Falta lectura ('horometro_total' o 'io.247')."}, status=400)

    try:
        nueva_lectura = int(float(horometro_raw))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Horómetro debe ser numérico."}, status=400)

    horas_mes_raw = data.get("horas_mes")
    horas_mes_val = int(float(horas_mes_raw)) if horas_mes_raw is not None else None

    telemetria_extra = {
        "imei": data.get("imei", "TELTONIKA-FMC130"),
        "avl_id_247_segundos": io_dict.get("247"),
        "ignicion_din1": io_dict.get("1", 1),
        "canal": "WEBHOOK_API_KEY" if auth_token else "SIMULADOR_SGI",
    }

    try:
        res = procesar_lectura_horometro_unificada(
            identificador=identificador,
            nueva_lectura=nueva_lectura,
            horas_mes=horas_mes_val,
            origen="TELTONIKA_API" if auth_token else "TELTONIKA_SIMULADOR",
            usuario=request.user.username if auth_sesion else "teltonika_gateway",
            rol=get_active_role(request) if auth_sesion else "Gateway GPS Teltonika",
            latitud=data.get("lat"),
            longitud=data.get("lon"),
            telemetria_extra=telemetria_extra,
        )
        return JsonResponse({"ok": True, "resultado": res}, status=200)
    except LookupError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=404)
    except ValueError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=422)


# -----------------------------------------------------------------------------
# 6. HOJA DE VIDA + FICHA PÚBLICA QR OPERATIVA SGI (ISO 45001)
# -----------------------------------------------------------------------------
def ficha_qr_sgi_view(request, codigo_interno: str):
    """
    Ficha operativa SGI de solo lectura (accesible mediante código QR en cabina)
    para Prevención de Riesgos, Operaciones y Mandantes en faena (ISO 45001).
    """
    eq = get_object_or_404(Equipo.objects.select_related("cliente"), codigo_interno__iexact=codigo_interno)
    sem = eq.semaforo
    habilitado_operar = eq.activo and sem["code"] != "critico"

    qr_url = request.build_absolute_uri()
    context = {
        "equipo": eq,
        "semaforo": sem,
        "habilitado_operar": habilitado_operar,
        "qr_url": qr_url,
        "historial_horometro": eq.registros_horometro.all()[:12],
        "ordenes_trabajo": eq.ordenes_trabajo.select_related("repuesto_utilizado")[:12],
    }
    return render(request, "flota/ficha_qr.html", context)


# -----------------------------------------------------------------------------
# 7. EXPORTACIONES EXCEL (.XLSX) INTER-ÁREAS (FLOTA, COMERCIAL Y BODEGA/SOFTLAND)
# -----------------------------------------------------------------------------
def _styled_excel_response(filename: str, sheet_title: str, headers: list[str], rows: list[list]) -> HttpResponse:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title
    ws.append(headers)

    hdr_fill = PatternFill(start_color="B91C1C", end_color="B91C1C", fill_type="solid")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"

    for row in rows:
        ws.append(row)

    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 38)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def exportar_excel_view(request):
    """Exporta la flota filtrada en tiempo real a un libro Excel (.xlsx) estilizado."""
    items = _filter_queryset(request)
    headers = [
        "Código", "Marca", "Modelo", "Categoría", "Subcategoría", "Sucursal",
        "Cliente / Destino", "Horómetro Total (h)", "Horas Ciclo", "Pauta (h)",
        "% Pauta", "Horas Mes", "Semáforo", "Motivo Estado",
    ]
    rows = [
        [
            sanitizar_celda_excel(item["id"]), sanitizar_celda_excel(item["marca"]), sanitizar_celda_excel(item["modelo"]),
            sanitizar_celda_excel(item["categoria"]), sanitizar_celda_excel(item["subcategoria"]),
            sanitizar_celda_excel(item["sucursal"]), sanitizar_celda_excel(item["cliente"]), item["horometro_total"], item["horas_ciclo"],
            item["pauta_horas"], f"{item['pct_pauta']}%", item["horas_mes_efectivas"],
            item["semaforo"]["label"], item["semaforo"]["motivo"],
        ]
        for item in items
    ]
    registrar_auditoria_nosql(
        request,
        "Reportes",
        "Exportación Excel (.xlsx)",
        {
            "registros_exportados": len(items),
            "sede": request.GET.get("sede", "ALL"),
            "categoria": request.GET.get("cat", "ALL"),
            "estado": request.GET.get("estado", "ALL"),
        },
    )
    return _styled_excel_response("Reporte_Flota_SGI_Vilas_Motor.xlsx", "Reporte Flota SGI", headers, rows)


@login_required
def exportar_excesos_arriendo_view(request):
    """Vinculación Área Comercial / Facturación: liquidación de equipos arrendados y excesos > 170 h/mes."""
    arrendados = Equipo.objects.filter(activo=True, arrendado=True).select_related("cliente")
    headers = [
        "Código Equipo", "PPU", "Marca / Modelo", "Cliente", "RUT Cliente", "Faena",
        "Inicio Contrato", "Horas Mes Efectivas", "Tope Contractual (h)", "Horas Exceso Facturable", "Estado",
    ]
    rows = []
    for eq in arrendados:
        h_ef = eq.horas_mes_efectivas
        exceso = max(0, h_ef - 170)
        rows.append([
            eq.codigo_interno,
            eq.ppu or "S/P",
            f"{eq.marca} {eq.modelo}",
            eq.cliente.razon_social if eq.cliente else "Sin Cliente",
            eq.cliente.rut if eq.cliente else "-",
            eq.faena,
            eq.fecha_inicio_contrato.isoformat() if eq.fecha_inicio_contrato else "-",
            h_ef,
            170,
            exceso,
            "CON SOBREUSO (>170h)" if exceso > 0 else "DENTRO DE CONTRATO",
        ])

    registrar_auditoria_nosql(
        request,
        "Comercial",
        "Exportación Liquidación Excesos (>170h)",
        {"equipos_arrendados": len(rows)},
    )
    return _styled_excel_response("Liquidacion_Comercial_Excesos_170h.xlsx", "Liquidación Arriendos", headers, rows)


@login_required
def exportar_compra_repuestos_view(request):
    """Vinculación Bodega / Softland: solicitud de reposición de repuestos en stock crítico."""
    repuestos = Repuesto.objects.all()
    headers = [
        "SKU Softland", "Descripción Repuesto", "Familia Compatible",
        "Stock Actual", "Stock Mínimo", "Cantidad Sugerida Compra",
        "Precio Unitario Referencial (CLP)", "Subtotal Estimado (CLP)", "Prioridad",
    ]
    rows = []
    for r in repuestos:
        sugerido = max(0, (r.stock_minimo * 2) - r.stock_actual) if r.bajo_stock else 0
        rows.append([
            r.sku,
            r.nombre,
            r.familia_compatible,
            r.stock_actual,
            r.stock_minimo,
            sugerido,
            r.precio_unitario_clp,
            sugerido * r.precio_unitario_clp,
            "URGENTE (BAJO MÍNIMO)" if r.bajo_stock else "NORMAL",
        ])

    registrar_auditoria_nosql(
        request,
        "Bodega",
        "Exportación Solicitud Compra Softland",
        {"items_evaluados": len(rows)},
    )
    return _styled_excel_response("Solicitud_Compra_Repuestos_Softland.xlsx", "Reposición Bodega", headers, rows)


@login_required
def auditoria_view(request):
    """Visor de solo lectura de la Bitácora Documental NoSQL (solo Administrador TI y Gerencia)."""
    role = get_active_role(request)
    if role not in ("Administrador TI", "Gerencia"):
        messages.warning(
            request,
            f"Acceso restringido (RBAC): el perfil {role} no tiene permiso para consultar la Bitácora SGI.",
        )
        return redirect("flota:dashboard")

    modulo_sel = request.GET.get("modulo", "ALL")
    qs = AuditoriaNoSQL.objects.all()
    if modulo_sel != "ALL":
        qs = qs.filter(modulo=modulo_sel)

    registros = []
    for reg in qs[:100]:
        reg.payload_pretty = json.dumps(reg.payload_json, ensure_ascii=False, indent=2)
        registros.append(reg)

    modulos = sorted(set(AuditoriaNoSQL.objects.values_list("modulo", flat=True)))
    context = {
        "active_nav": "auditoria",
        "registros": registros,
        "total_eventos": AuditoriaNoSQL.objects.count(),
        "modulos": modulos,
        "modulo_sel": modulo_sel,
    }
    return render(request, "flota/auditoria.html", context)