from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from .taxonomy import CUADRILLAS, PAUTAS_HORAS, SUCURSALES, TURNOS


class Cliente(models.Model):
    razon_social = models.CharField("Razón Social", max_length=160)
    rut = models.CharField("RUT", max_length=20, unique=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["razon_social"]
        verbose_name = "Cliente"
        verbose_name_plural = "Clientes"

    def __str__(self) -> str:
        return f"{self.razon_social} ({self.rut})"


class Equipo(models.Model):
    codigo_interno = models.CharField("Código Interno", max_length=40, unique=True, db_index=True)
    ppu = models.CharField("PPU / Patente", max_length=30, blank=True, default="")
    maquinaria_raw = models.CharField("Maquinaria Original (Excel)", max_length=120, blank=True, default="")
    marca = models.CharField("Marca", max_length=80)
    modelo = models.CharField("Modelo", max_length=120, blank=True, default="ESTÁNDAR")

    categoria = models.CharField("Categoría", max_length=100, db_index=True)
    subcategoria = models.CharField("Subcategoría", max_length=100, db_index=True)
    subtipo = models.CharField("Subtipo", max_length=100, db_index=True)

    sucursal = models.CharField("Sucursal", max_length=60, choices=SUCURSALES, db_index=True)
    cuadrilla = models.CharField("Cuadrilla Asignada", max_length=60, choices=CUADRILLAS, default="Cuadrilla Taller")
    turno = models.CharField("Turno Operativo", max_length=20, choices=TURNOS, default="Día")

    horometro_total = models.PositiveIntegerField("Horómetro Total (h)", default=0)
    horas_ciclo = models.PositiveIntegerField("Horas en Ciclo Pauta (h)", default=0)
    pauta_horas = models.PositiveIntegerField("Pauta de Mantención (h)", choices=PAUTAS_HORAS, default=250)
    horas_mes = models.PositiveIntegerField("Horas Mes Arriendo", default=0)
    eventos_mantencion = models.PositiveIntegerField("Eventos de Mantención", default=0)

    arrendado = models.BooleanField("Arrendado en Faena", default=False, db_index=True)
    cliente = models.ForeignKey(Cliente, on_delete=models.SET_NULL, null=True, blank=True, related_name="equipos")
    fecha_inicio_contrato = models.DateField("Fecha Inicio Contrato", null=True, blank=True)
    faena = models.CharField("Faena / Ubicación", max_length=140, default="Bodega Casa Matriz Alto Hospicio")
    latitud = models.FloatField("Latitud GPS", default=-20.2741)
    longitud = models.FloatField("Longitud GPS", default=-70.0971)

    imagen = models.ImageField("Fotografía del Equipo", upload_to="equipos/", blank=True, null=True)
    # Capa documental NoSQL (JSONB en PostgreSQL 16 / JSON1 en SQLite) para fichas técnicas heterogéneas
    ficha_tecnica_nosql = models.JSONField("Ficha Técnica NoSQL (JSON)", default=dict, blank=True)

    activo = models.BooleanField("Activo en Flota", default=True, db_index=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["codigo_interno"]
        verbose_name = "Equipo"
        verbose_name_plural = "Equipos"
        indexes = [
            models.Index(fields=["activo", "sucursal", "categoria"], name="idx_eq_act_suc_cat"),
            models.Index(fields=["activo", "arrendado"], name="idx_eq_act_arr"),
            models.Index(fields=["marca", "modelo"], name="idx_eq_marca_modelo"),
        ]

    def __str__(self) -> str:
        return f"{self.codigo_interno} · {self.marca} {self.modelo}"

    @property
    def pct_pauta(self) -> int:
        if not self.pauta_horas:
            return 0
        # División entera (piso): 79,6 % NO debe alertarse como 80 % ni 99,5 % como 100 %
        return (self.horas_ciclo * 100) // self.pauta_horas

    @property
    def contrato_vigente(self) -> bool:
        if not self.arrendado:
            return False
        if not self.fecha_inicio_contrato:
            return True
        return self.fecha_inicio_contrato <= timezone.localdate()

    @property
    def horas_mes_efectivas(self) -> int:
        if not self.arrendado:
            return 0
        return self.horas_mes if self.contrato_vigente else 0

    @property
    def semaforo(self) -> dict:
        pct = self.pct_pauta
        h_mes = self.horas_mes_efectivas
        if pct >= 100 or h_mes > 170:
            if pct >= 100 and h_mes > 170:
                motivo = "Pauta vencida + Exceso >170 h"
            elif pct >= 100:
                motivo = "Pauta 100% vencida"
            else:
                motivo = "Exceso arriendo >170 h/mes"
            return {"code": "critico", "label": "Crítico", "emoji": "🔴", "motivo": motivo}
        if pct >= 80:
            return {
                "code": "alerta",
                "label": "Alerta ≥ 80%",
                "emoji": "🟡",
                "motivo": "Alerta preventiva: programar insumos",
            }
        motivo = "Operación normal" if (not self.arrendado or self.contrato_vigente) else "Contrato programado (0 h/mes)"
        return {"code": "normal", "label": "Al Día", "emoji": "🟢", "motivo": motivo}

    @property
    def imagen_defecto_static(self) -> str:
        mapa = {
            "Grúas Horquilla": "flota/img/grua_horquilla.webp",
            "Manipuladores Telescópicos": "flota/img/grua_horquilla.webp",
            "Equipos de Trabajo en Altura": "flota/img/alza_hombre.webp",
            "Generadores Eléctricos": "flota/img/generador.webp",
            "Iluminación y Torres de Luz": "flota/img/luminaria.webp",
            "Equipos de Taller y Compresión": "flota/img/compresor.webp",
            "Excavación y Carga": "flota/img/excavacion.webp",
            "Compactación y Pavimentación": "flota/img/excavacion.webp",
            "Camiones Pesados y Especiales": "flota/img/camion_pesado.webp",
            "Arrastre y Semirremolques": "flota/img/camion_pesado.webp",
            "Vehículos Livianos y Utilitarios": "flota/img/camioneta.webp",
        }
        return mapa.get(self.subcategoria, "flota/img/excavacion.webp")

    def to_dict(self) -> dict:
        sem = self.semaforo
        return {
            "id": self.codigo_interno,
            "pk": self.pk,
            "ppu": self.ppu,
            "marca": self.marca,
            "modelo": self.modelo,
            "categoria": self.categoria,
            "subcategoria": self.subcategoria,
            "subtipo": self.subtipo,
            "sucursal": self.sucursal,
            "cuadrilla": self.cuadrilla,
            "turno": self.turno,
            "horometro_total": self.horometro_total,
            "horas_ciclo": self.horas_ciclo,
            "pauta_horas": self.pauta_horas,
            "pct_pauta": self.pct_pauta,
            "horas_mes": self.horas_mes,
            "horas_mes_efectivas": self.horas_mes_efectivas,
            "eventos_mantencion": self.eventos_mantencion,
            "arrendado": self.arrendado,
            "cliente": self.cliente.razon_social if self.cliente else "Bodega / Pañol",
            "fecha_inicio_contrato": self.fecha_inicio_contrato.isoformat() if self.fecha_inicio_contrato else "",
            "faena": self.faena,
            "lat": self.latitud,
            "lng": self.longitud,
            "semaforo": sem,
        }


class FotoModelo(models.Model):
    """Fotografía compartida por Marca + Modelo para heredarla automáticamente en múltiples equipos."""

    marca = models.CharField("Marca", max_length=80)
    modelo = models.CharField("Modelo", max_length=120)
    imagen = models.ImageField("Fotografía del Modelo", upload_to="modelos/")
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("marca", "modelo")
        ordering = ["marca", "modelo"]
        verbose_name = "Fotografía por Modelo"
        verbose_name_plural = "Fotografías por Modelo"

    def __str__(self) -> str:
        return f"{self.marca} {self.modelo}"


class Repuesto(models.Model):
    """Control de inventario de repuestos e insumos críticos vinculado a Órdenes de Trabajo."""

    sku = models.CharField("Código SKU", max_length=32, unique=True, db_index=True)
    nombre = models.CharField("Nombre del Repuesto / Kit", max_length=150)
    familia_compatible = models.CharField("Familia Compatible", max_length=100, default="General Flota")
    stock_actual = models.PositiveIntegerField("Stock Actual", default=10)
    stock_minimo = models.PositiveIntegerField("Stock Mínimo Alerta", default=5)
    precio_unitario_clp = models.PositiveIntegerField("Precio Referencial (CLP)", default=25000)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sku"]
        verbose_name = "Repuesto / Insumo"
        verbose_name_plural = "Inventario de Repuestos"

    def __str__(self) -> str:
        return f"{self.sku} — {self.nombre} (Stock: {self.stock_actual})"

    @property
    def bajo_stock(self) -> bool:
        return self.stock_actual <= self.stock_minimo


class ContratoArriendo(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="contratos")
    equipos = models.ManyToManyField(Equipo, related_name="contratos")
    fecha_inicio = models.DateField("Fecha de Inicio Contractual")
    faena = models.CharField("Faena / Destino", max_length=140)
    turno = models.CharField("Turno", max_length=20, choices=TURNOS, default="Día")
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]
        verbose_name = "Contrato de Arriendo"
        verbose_name_plural = "Contratos de Arriendo"

    def __str__(self) -> str:
        return f"Contrato #{self.pk} — {self.cliente.razon_social} ({self.fecha_inicio})"


class RegistroHorometro(models.Model):
    equipo = models.ForeignKey(Equipo, on_delete=models.CASCADE, related_name="registros_horometro")
    lectura_anterior = models.PositiveIntegerField()
    lectura_nueva = models.PositiveIntegerField()
    horas_mes_reportadas = models.PositiveIntegerField(default=0)
    rol_usuario = models.CharField(max_length=50, default="Administrador TI")
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en"]
        verbose_name = "Registro de Horómetro (Auditoría SGI)"
        verbose_name_plural = "Registros de Horómetro"

    def clean(self):
        if self.lectura_nueva < self.lectura_anterior:
            raise ValidationError(
                f"Regla RF-02: la lectura nueva ({self.lectura_nueva} h) no puede ser menor a la anterior ({self.lectura_anterior} h)."
            )


class OrdenTrabajo(models.Model):
    TIPO_CHOICES = [
        ("Preventivo", "Mantenimiento Preventivo (Pauta SGI)"),
        ("Correctivo", "Mantenimiento Correctivo (Falla)"),
        ("Adaptativo", "Mantenimiento Adaptativo (Faena / Norma)"),
        ("Perfectivo", "Mantenimiento Perfectivo (Mejora Rendimiento)"),
    ]

    equipo = models.ForeignKey(Equipo, on_delete=models.CASCADE, related_name="ordenes_trabajo")
    tipo = models.CharField("Tipo de Mantenimiento", max_length=20, choices=TIPO_CHOICES, default="Preventivo")
    mecanico_responsable = models.CharField("Mecánico Responsable", max_length=100, default="Técnico Turno Taller")
    repuesto_utilizado = models.ForeignKey(
        Repuesto, on_delete=models.SET_NULL, null=True, blank=True, related_name="ordenes_trabajo"
    )
    cantidad_repuesto = models.PositiveIntegerField("Cantidad Utilizada", default=0)
    horometro_cierre = models.PositiveIntegerField()
    observaciones = models.TextField(blank=True, default="Kit de filtros y lubricantes aplicado; ciclo reiniciado a 0 h.")
    rol_usuario = models.CharField(max_length=50, default="Jefe de Taller")
    cerrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cerrada_en"]
        verbose_name = "Orden de Trabajo (OT)"
        verbose_name_plural = "Órdenes de Trabajo (OT)"


class BajaEquipo(models.Model):
    ACCION_CHOICES = [
        ("bodega", "Retiro directo desde Bodega / Pañol"),
        ("reemplazo", "Reemplazo inmediato desde Bodega / Pañol"),
        ("taller", "Envío a Taller / Mantención Correctiva"),
    ]

    equipo = models.OneToOneField(Equipo, on_delete=models.CASCADE, related_name="baja")
    fecha_baja = models.DateField("Fecha de Baja")
    motivo = models.CharField("Motivo / Causa", max_length=180)
    estaba_arrendado = models.BooleanField(default=False)
    cliente_anterior = models.CharField(max_length=160, blank=True, default="Bodega / Pañol")
    tipo_accion = models.CharField(max_length=20, choices=ACCION_CHOICES, default="bodega")
    equipo_sustituto = models.ForeignKey(
        Equipo, on_delete=models.SET_NULL, null=True, blank=True, related_name="reemplazos_realizados"
    )
    observacion = models.TextField(blank=True, default="")
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha_baja", "-creado_en"]
        verbose_name = "Baja de Equipo"
        verbose_name_plural = "Bajas de Equipos"


class AuditoriaNoSQL(models.Model):
    """Bitácora documental NoSQL (JSONB / JSON) inmutable para trazabilidad SGI ISO 9001 y 45001."""

    modulo = models.CharField("Módulo", max_length=40, db_index=True)
    accion = models.CharField("Acción", max_length=60)
    usuario = models.CharField("Usuario", max_length=80)
    rol = models.CharField("Rol RBAC", max_length=50)
    payload_json = models.JSONField("Documento de Trazabilidad (JSON)", default=dict)
    registrado_en = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-registrado_en"]
        verbose_name = "Bitácora Documental NoSQL (SGI)"
        verbose_name_plural = "Bitácora Documental NoSQL (SGI)"
        indexes = [
            models.Index(fields=["modulo", "-registrado_en"], name="idx_aud_mod_fecha"),
        ]

    def __str__(self) -> str:
        return f"[{self.modulo}] {self.accion} por {self.usuario}"
