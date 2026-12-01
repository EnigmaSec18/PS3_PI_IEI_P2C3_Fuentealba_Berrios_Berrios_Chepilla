from django.urls import path
from . import views

app_name = "flota"

urlpatterns = [
    # Autenticación Unificada (Apple UI + Vilas Motors)
    path("login/", views.login_view, name="login"),
    path("login/demo/", views.demo_login_view, name="demo_login"),
    path("logout/", views.logout_view, name="logout"),

    # 5 Vistas HTML Principales
    path("", views.dashboard_view, name="dashboard"),
    path("arriendos/", views.arriendos_view, name="arriendos"),
    path("gps/", views.gps_view, name="gps"),
    path("mantenimiento/", views.mantenimiento_view, name="mantenimiento"),
    path("bajas/", views.bajas_view, name="bajas"),
    path("auditoria/", views.auditoria_view, name="auditoria"),
    path("exportar/excel/", views.exportar_excel_view, name="exportar_excel"),

    # Exportaciones Inter-Áreas (Comercial y Bodega/Softland)
    path("exportar/excesos-arriendo/", views.exportar_excesos_arriendo_view, name="exportar_excesos_arriendo"),
    path("exportar/compra-repuestos/", views.exportar_compra_repuestos_view, name="exportar_compra_repuestos"),

    # Ficha Pública QR Operativa SGI (Prevención de Riesgos / ISO 45001)
    path("sgi/equipo/<str:codigo_interno>/", views.ficha_qr_sgi_view, name="ficha_qr_sgi"),

    # Acciones POST
    path("arriendos/alta/", views.alta_equipo_view, name="alta_equipo"),
    path("arriendos/contrato/", views.crear_contrato_view, name="crear_contrato"),
    path("arriendos/foto/<int:pk>/", views.subir_foto_equipo_view, name="subir_foto_equipo"),
    path("mantenimiento/horometro/", views.actualizar_horometro_view, name="actualizar_horometro"),
    path("mantenimiento/horometro/masivo/", views.importar_horometros_masivo_view, name="importar_horometros_masivo"),
    path("mantenimiento/cerrar-ot/<int:pk>/", views.cerrar_ot_view, name="cerrar_ot"),
    path("mantenimiento/repuestos/reponer/<int:pk>/", views.reponer_repuesto_view, name="reponer_repuesto"),
    path("bajas/registrar/", views.registrar_baja_view, name="registrar_baja"),

    # Endpoints JSON API (Flota + Telemetría GPS Teltonika AVL ID 247)
    path("api/flota/", views.api_flota, name="api_flota"),
    path("api/gps/", views.api_gps, name="api_gps"),
    path("api/kpi/", views.api_kpi, name="api_kpi"),
    path("api/telemetria/teltonika/", views.api_telemetria_teltonika, name="api_telemetria_teltonika"),
]