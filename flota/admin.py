from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group, User
from unfold.admin import ModelAdmin
from unfold.decorators import display
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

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

# Re-registra User y Group con el diseño moderno de Django Unfold
admin.site.unregister(User)
admin.site.unregister(Group)


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm
    list_display = ("username", "first_name", "last_name", "is_staff", "is_active")


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    pass


@admin.register(Cliente)
class ClienteAdmin(ModelAdmin):
    list_display = ("razon_social", "rut", "activo", "creado_en")
    search_fields = ("razon_social", "rut")
    list_filter = ("activo",)
    list_per_page = 25


@admin.register(Equipo)
class EquipoAdmin(ModelAdmin):
    list_display = (
        "codigo_interno",
        "marca",
        "modelo",
        "subcategoria",
        "sucursal",
        "horometro_total",
        "mostrar_semaforo",
        "arrendado",
        "activo",
    )
    list_filter = ("activo", "arrendado", "sucursal", "categoria", "subcategoria", "turno")
    search_fields = ("codigo_interno", "ppu", "marca", "modelo", "cliente__razon_social")
    list_per_page = 25

    @display(
        description="Semáforo",
        label={
            "Al Día": "success",
            "Alerta ≥ 80%": "warning",
            "Crítico": "danger",
        },
    )
    def mostrar_semaforo(self, obj):
        return obj.semaforo["label"]


@admin.register(ContratoArriendo)
class ContratoArriendoAdmin(ModelAdmin):
    list_display = ("id", "cliente", "fecha_inicio", "faena", "turno", "activo")
    list_filter = ("activo", "turno", "faena")
    filter_horizontal = ("equipos",)
    list_per_page = 25


@admin.register(RegistroHorometro)
class RegistroHorometroAdmin(ModelAdmin):
    list_display = (
        "equipo",
        "lectura_anterior",
        "lectura_nueva",
        "horas_mes_reportadas",
        "rol_usuario",
        "registrado_en",
    )
    readonly_fields = ("registrado_en",)
    list_per_page = 25


@admin.register(OrdenTrabajo)
class OrdenTrabajoAdmin(ModelAdmin):
    list_display = ("equipo", "tipo", "mecanico_responsable", "repuesto_utilizado", "cantidad_repuesto", "horometro_cierre", "cerrada_en")
    list_filter = ("tipo",)
    list_per_page = 25


@admin.register(BajaEquipo)
class BajaEquipoAdmin(ModelAdmin):
    list_display = (
        "equipo",
        "fecha_baja",
        "motivo",
        "estaba_arrendado",
        "tipo_accion",
        "equipo_sustituto",
    )
    list_filter = ("tipo_accion", "estaba_arrendado")
    list_per_page = 25

@admin.register(FotoModelo)
class FotoModeloAdmin(ModelAdmin):
    list_display = ("marca", "modelo", "imagen", "actualizado_en")
    search_fields = ("marca", "modelo")
    list_per_page = 25

@admin.register(Repuesto)
class RepuestoAdmin(ModelAdmin):
    list_display = ("sku", "nombre", "familia_compatible", "stock_actual", "stock_minimo", "estado_stock", "precio_unitario_clp")
    search_fields = ("sku", "nombre", "familia_compatible")
    list_per_page = 25

    @display(description="Estado Stock", label={"Bajo Stock": "danger", "OK": "success"})
    def estado_stock(self, obj):
        return "Bajo Stock" if obj.bajo_stock else "OK"


@admin.register(AuditoriaNoSQL)
class AuditoriaNoSQLAdmin(ModelAdmin):
    list_display = ("modulo", "accion", "usuario", "rol", "registrado_en")
    list_filter = ("modulo", "rol")
    readonly_fields = ("modulo", "accion", "usuario", "rol", "payload_json", "registrado_en")
    list_per_page = 25

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
