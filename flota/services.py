import logging
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import AuditoriaNoSQL, Equipo, RegistroHorometro

logger = logging.getLogger(__name__)

MAX_SALTO_HOROMETRO_MES = 744  # Máximo físico de horas en un mes de 31 días (24h x 31d)


def notificar_alerta_preventiva(equipo: Equipo, origen: str) -> None:
    """Dispara alerta automática por correo cuando un equipo alcanza >= 80% de pauta (RF-14)."""
    asunto = f"[Vila's Motor SGI] Alerta Preventiva ({equipo.pct_pauta}%) — {equipo.codigo_interno}"
    mensaje = (
        f"Equipo: {equipo.codigo_interno} ({equipo.marca} {equipo.modelo})\n"
        f"Sucursal / Faena: {equipo.sucursal} — {equipo.faena}\n"
        f"Horómetro actual: {equipo.horometro_total} h\n"
        f"Horas en ciclo pauta: {equipo.horas_ciclo} / {equipo.pauta_horas} h ({equipo.pct_pauta}%)\n"
        f"Horas mes efectivas: {equipo.horas_mes_efectivas} h (Tope contractual: 170 h)\n"
        f"Origen de lectura: {origen}\n"
    )
    destinatarios = getattr(settings, "SGI_ALERT_EMAILS", ["planificacion@vilasmotor.cl"])
    try:
        send_mail(
            subject=asunto,
            message=mensaje,
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "sgi@vilasmotor.cl"),
            recipient_list=destinatarios,
            fail_silently=True,
        )
    except Exception as exc:
        logger.warning("No se pudo enviar correo de alerta preventiva: %s", exc)


@transaction.atomic
def procesar_lectura_horometro_unificada(
    identificador: str,
    nueva_lectura: int,
    horas_mes: int | None = None,
    origen: str = "MANUAL",
    usuario: str = "sistema",
    rol: str = "Sistema Telemetría",
    latitud: float | None = None,
    longitud: float | None = None,
    telemetria_extra: dict | None = None,
) -> dict:
    """
    Procesa una lectura de horómetro (Manual, Teltonika AVL ID 247 o Importación Excel/CSV)
    respetando reglas SGI (RF-02, anti-anomalía ISO 9001, piso entero %, tope 170h y NoSQL).
    """
    if nueva_lectura < 0:
        raise ValueError("Regla RF-02: la lectura de horómetro no puede ser negativa.")

    ident = str(identificador).strip()
    eq = (
        Equipo.objects.select_for_update()
        .filter(Q(codigo_interno__iexact=ident) | Q(ppu__iexact=ident), activo=True)
        .first()
    )
    if not eq:
        raise LookupError(f"No se encontró equipo activo con código o PPU '{ident}'.")

    anterior = eq.horometro_total
    if nueva_lectura < anterior:
        raise ValueError(
            f"Bloqueado (RF-02) para {eq.codigo_interno}: lectura {nueva_lectura} h < anterior {anterior} h."
        )

    delta = nueva_lectura - anterior
    if delta > MAX_SALTO_HOROMETRO_MES:
        raise ValueError(
            f"Anomalía detectada (ISO 9001) en {eq.codigo_interno}: incremento de +{delta} h en una sola lectura "
            f"supera el máximo físico mensual ({MAX_SALTO_HOROMETRO_MES} h). Verifica error de digitación."
        )

    pct_antes = eq.pct_pauta

    eq.horometro_total = nueva_lectura
    eq.horas_ciclo += delta

    if not eq.arrendado:
        # Un equipo en bodega no acumula horas contractuales de arriendo
        eq.horas_mes = 0
    elif horas_mes is not None:
        if horas_mes < 0:
            raise ValueError("Las horas del mes no pueden ser negativas.")
        eq.horas_mes = horas_mes
    elif eq.contrato_vigente:
        eq.horas_mes += delta

    if latitud is not None and longitud is not None:
        eq.latitud = float(latitud)
        eq.longitud = float(longitud)

    eq.save()

    RegistroHorometro.objects.create(
        equipo=eq,
        lectura_anterior=anterior,
        lectura_nueva=nueva_lectura,
        horas_mes_reportadas=eq.horas_mes,
        rol_usuario=f"{rol} ({origen})",
    )

    payload = {
        "origen": origen,
        "equipo": eq.codigo_interno,
        "ppu": eq.ppu,
        "anterior": anterior,
        "nueva": nueva_lectura,
        "delta": delta,
        "horas_ciclo": eq.horas_ciclo,
        "pct_pauta": eq.pct_pauta,
        "horas_mes": eq.horas_mes,
        "semaforo": eq.semaforo["code"],
        "timestamp": timezone.now().isoformat(),
    }
    if telemetria_extra:
        payload["telemetria"] = telemetria_extra

    AuditoriaNoSQL.objects.create(
        modulo="Telemetría" if origen.startswith("TELTONIKA") else "Horómetros",
        accion=f"Actualización RF-02 ({origen})",
        usuario=usuario,
        rol=rol,
        payload_json=payload,
    )

    alerta_disparada = False
    if pct_antes < 80 and eq.pct_pauta >= 80:
        notificar_alerta_preventiva(eq, origen)
        alerta_disparada = True

    return {
        "codigo_interno": eq.codigo_interno,
        "ppu": eq.ppu,
        "anterior": anterior,
        "nueva": nueva_lectura,
        "delta": delta,
        "pct_pauta": eq.pct_pauta,
        "horas_mes_efectivas": eq.horas_mes_efectivas,
        "semaforo": eq.semaforo,
        "alerta_disparada": alerta_disparada,
    }