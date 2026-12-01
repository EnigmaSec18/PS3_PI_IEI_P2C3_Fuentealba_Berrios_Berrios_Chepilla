import io
import time
from datetime import timedelta

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from flota.forms import AltaEquipoForm
from flota.management.commands.crear_usuarios_rbac import seed_rbac_users
from flota.models import (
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


def make_test_image(name="equipo.png", size=(100, 100)) -> SimpleUploadedFile:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(220, 38, 38)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class VilasSGISuiteTests(TestCase):
    """Suite integral Evaluación Sumativa N.º 3: Funcional, Seguridad OWASP/RBAC, Borde y Estrés."""

    @classmethod
    def setUpTestData(cls):
        seed_rbac_users("Vilas2026!")
        cls.cliente = Cliente.objects.create(razon_social="Minera Collahuasi Test", rut="78.999.111-K")
        cls.repuesto = Repuesto.objects.create(
            sku="KIT-TEST-250", nombre="Kit Filtros 250h", stock_actual=10, stock_minimo=5
        )
        cls.eq_bodega = Equipo.objects.create(
            codigo_interno="VM-BOD-01",
            marca="KOMATSU",
            modelo="FD30T-17",
            categoria="Maquinaria de Manipulación y Elevación",
            subcategoria="Grúas Horquilla",
            subtipo="Diésel",
            sucursal="Casa Matriz Alto Hospicio",
            horometro_total=0,
            horas_ciclo=0,
            pauta_horas=250,
            horas_mes=0,
            arrendado=False,
        )
        cls.eq_arrendado = Equipo.objects.create(
            codigo_interno="VM-ARR-01",
            marca="JCB",
            modelo="G45QX",
            categoria="Generación de Energía y Apoyo Operativo",
            subcategoria="Generadores Eléctricos",
            subtipo="Mediana (33–91 kVA)",
            sucursal="Casa Matriz Alto Hospicio",
            horometro_total=1000,
            horas_ciclo=210,  # 84% -> Alerta
            pauta_horas=250,
            horas_mes=160,
            arrendado=True,
            cliente=cls.cliente,
            fecha_inicio_contrato=timezone.localdate() - timedelta(days=20),
            faena="Faena Minera Collahuasi",
        )

    def login_as(self, username: str) -> Client:
        c = Client()
        ok = c.login(username=username, password="Vilas2026!")
        self.assertTrue(ok, f"No se pudo autenticar {username}")
        return c

    # 1. SEGURIDAD Y AUTENTICACIÓN (OWASP + RBAC)
    def test_01_vistas_y_apis_exigen_autenticacion(self):
        c = Client()
        for url_name in ("flota:dashboard", "flota:arriendos", "flota:gps", "flota:mantenimiento", "flota:bajas", "flota:api_flota"):
            resp = c.get(reverse(url_name))
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login/", resp["Location"])

    def test_02_login_bloquea_open_redirect_externo(self):
        c = Client()
        resp = c.post(
            reverse("flota:login"),
            {"username": "admin_ti", "password": "Vilas2026!", "next": "https://sitio-malicioso.example/"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("flota:dashboard"))

    def test_03_rbac_gerencia_solo_lectura_bloqueado_en_escritura(self):
        c = self.login_as("gerencia")
        resp = c.post(
            reverse("flota:actualizar_horometro"),
            {"equipo_id": self.eq_arrendado.pk, "nueva_lectura": 1050, "horas_mes": 165},
        )
        self.assertEqual(resp.status_code, 302)
        self.eq_arrendado.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horometro_total, 1000)  # No se modificó

    def test_04_subida_imagen_rechaza_archivo_malicioso_disfrazado(self):
        c = self.login_as("admin_ti")
        fake_img = SimpleUploadedFile("exploit.jpg", b"<?php echo 'hack'; ?>", content_type="image/jpeg")
        resp = c.post(reverse("flota:subir_foto_equipo", args=[self.eq_bodega.pk]), {"imagen": fake_img})
        self.assertEqual(resp.status_code, 302)
        self.eq_bodega.refresh_from_db()
        self.assertFalse(bool(self.eq_bodega.imagen))

    def test_05_subida_imagen_valida_herencia_por_modelo(self):
        c = self.login_as("admin_ti")
        resp = c.post(
            reverse("flota:subir_foto_equipo", args=[self.eq_bodega.pk]),
            {"imagen": make_test_image(), "aplicar_a_modelo": "1"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(FotoModelo.objects.filter(marca="KOMATSU", modelo="FD30T-17").exists())

    # 2. REGLAS DE NEGOCIO Y CASOS DE BORDE (EDGE CASES)
    def test_06_semaforo_division_piso_y_exceso_170h(self):
        eq = Equipo(pauta_horas=250, horas_ciclo=199, arrendado=True, horas_mes=170)
        self.assertEqual(eq.pct_pauta, 79)  # 79.6% -> piso 79% (Al Día)
        self.assertEqual(eq.semaforo["code"], "normal")

        eq.horas_ciclo = 200  # 80% exacto -> Alerta
        self.assertEqual(eq.semaforo["code"], "alerta")

        eq.horas_ciclo = 249  # 99.6% -> piso 99% (aún Alerta)
        self.assertEqual(eq.semaforo["code"], "alerta")

        eq.horas_ciclo = 250  # 100% -> Crítico
        self.assertEqual(eq.semaforo["code"], "critico")

        eq.horas_ciclo = 50
        eq.horas_mes = 171  # Exceso contractual > 170h -> Crítico
        self.assertEqual(eq.semaforo["code"], "critico")

    def test_07_alta_equipo_fuerza_horometro_cero_y_valida_taxonomia(self):
        form_bad = AltaEquipoForm(
            data={
                "codigo_interno": "VM-BAD",
                "marca": "JCB",
                "modelo": "3CX",
                "categoria": "Maquinaria de Manipulación y Elevación",
                "subcategoria": "Grúas Horquilla",
                "subtipo": "SubtipoInventado",
                "pauta_horas": 250,
                "sucursal": "Casa Matriz Alto Hospicio",
                "cuadrilla": "Cuadrilla Taller",
            }
        )
        self.assertFalse(form_bad.is_valid())

        c = self.login_as("planificador")
        c.post(
            reverse("flota:alta_equipo"),
            {
                "codigo_interno": "VM-NEW-01",
                "marca": "KAESER",
                "modelo": "M50",
                "categoria": "Generación de Energía y Apoyo Operativo",
                "subcategoria": "Equipos de Taller y Compresión",
                "subtipo": "Compresores",
                "pauta_horas": 250,
                "sucursal": "Sucursal Arica",
                "cuadrilla": "Cuadrilla Taller",
                "horometro_total": 9999,  # Intento de inyección: debe quedar en 0
            },
        )
        nuevo = Equipo.objects.get(codigo_interno="VM-NEW-01")
        self.assertEqual(nuevo.horometro_total, 0)
        self.assertFalse(nuevo.arrendado)

    def test_08_contrato_fecha_futura_mantiene_horas_efectivas_en_cero(self):
        c = self.login_as("planificador")
        futura = (timezone.localdate() + timedelta(days=5)).isoformat()
        c.post(
            reverse("flota:crear_contrato"),
            {
                "cliente_id": self.cliente.pk,
                "fecha_inicio": futura,
                "faena": "Faena Salar Grande",
                "turno": "Día",
                "equipos_ids": [self.eq_bodega.pk],
            },
        )
        self.eq_bodega.refresh_from_db()
        self.assertTrue(self.eq_bodega.arrendado)
        self.assertEqual(self.eq_bodega.horas_mes_efectivas, 0)
        self.assertEqual(ContratoArriendo.objects.count(), 1)

    def test_09_rf02_bloquea_horometro_menor_o_negativo(self):
        c = self.login_as("tecnico")
        c.post(
            reverse("flota:actualizar_horometro"),
            {"equipo_id": self.eq_arrendado.pk, "nueva_lectura": 950, "horas_mes": 165},
        )
        self.eq_arrendado.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horometro_total, 1000)

        c.post(
            reverse("flota:actualizar_horometro"),
            {"equipo_id": self.eq_arrendado.pk, "nueva_lectura": -5, "horas_mes": 165},
        )
        self.eq_arrendado.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horometro_total, 1000)

    def test_10_cierre_ot_descuenta_repuesto_preserva_horas_mes_y_registra_nosql(self):
        self.eq_arrendado.horas_mes = 185  # Sobreuso contractual
        self.eq_arrendado.save()
        c = self.login_as("jefe_taller")
        c.post(
            reverse("flota:cerrar_ot", args=[self.eq_arrendado.pk]),
            {
                "tipo_ot": "Preventivo",
                "mecanico_responsable": "Mecánico Senior",
                "repuesto_id": self.repuesto.pk,
                "cantidad_repuesto": 2,
            },
        )
        self.eq_arrendado.refresh_from_db()
        self.repuesto.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horas_ciclo, 0)
        self.assertEqual(self.eq_arrendado.horas_mes, 185)  # Integridad contractual intacta
        self.assertEqual(self.repuesto.stock_actual, 8)
        self.assertEqual(OrdenTrabajo.objects.count(), 1)
        self.assertTrue(AuditoriaNoSQL.objects.filter(modulo="Mantenimiento").exists())

    def test_11_baja_equipo_arrendado_con_reemplazo_atomico(self):
        c = self.login_as("planificador")
        c.post(
            reverse("flota:registrar_baja"),
            {
                "equipo_id": self.eq_arrendado.pk,
                "fecha_baja": timezone.localdate().isoformat(),
                "motivo": "Falla crítica de motor / transmisión",
                "accion_faena": "reemplazo",
                "sustituto_id": self.eq_bodega.pk,
            },
        )
        self.eq_arrendado.refresh_from_db()
        self.eq_bodega.refresh_from_db()
        self.assertFalse(self.eq_arrendado.activo)
        self.assertTrue(self.eq_bodega.arrendado)
        self.assertEqual(self.eq_bodega.cliente_id, self.cliente.pk)
        self.assertEqual(BajaEquipo.objects.count(), 1)
        self.assertTrue(AuditoriaNoSQL.objects.filter(modulo="Bajas").exists())

    # 3. PRUEBA DE ESTRÉS Y RENDIMIENTO (RNF-01: < 3 SEGUNDOS CON 394 EQUIPOS)
    def test_12_estres_api_flota_y_kpi_con_394_equipos_bajo_3_segundos(self):
        bulk = [
            Equipo(
                codigo_interno=f"STRESS-{i:03d}",
                marca="KOMATSU",
                modelo="FD30T-17",
                categoria="Maquinaria de Manipulación y Elevación",
                subcategoria="Grúas Horquilla",
                subtipo="Diésel",
                sucursal="Casa Matriz Alto Hospicio",
                horometro_total=i * 10,
                horas_ciclo=(i * 7) % 260,
                pauta_horas=250,
                horas_mes=(i * 5) % 190,
                arrendado=(i % 3 != 0),
                cliente=self.cliente if (i % 3 != 0) else None,
            )
            for i in range(1, 393)
        ]
        Equipo.objects.bulk_create(bulk)
        self.assertEqual(Equipo.objects.filter(activo=True).count(), 394)

        c = self.login_as("admin_ti")
        t0 = time.perf_counter()
        r_flota = c.get(reverse("flota:api_flota"))
        r_kpi = c.get(reverse("flota:api_kpi"))
        r_gps = c.get(reverse("flota:api_gps"))
        elapsed = time.perf_counter() - t0

        self.assertEqual(r_flota.status_code, 200)
        self.assertEqual(r_kpi.status_code, 200)
        self.assertEqual(r_gps.status_code, 200)
        self.assertEqual(r_flota.json()["count"], 394)
        self.assertLess(elapsed, 3.0, f"RNF-01 incumplido: demoró {elapsed:.2f}s (> 3.0s)")

    def test_13_exportacion_excel_respeta_filtros_y_registra_auditoria(self):
        c = self.login_as("admin_ti")
        resp = c.get(reverse("flota:exportar_excel") + "?sede=Casa+Matriz+Alto+Hospicio")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("spreadsheetml.sheet", resp["Content-Type"])
        self.assertTrue(AuditoriaNoSQL.objects.filter(modulo="Reportes").exists())

    def test_14_visor_auditoria_nosql_restringido_por_rbac(self):
        c_admin = self.login_as("admin_ti")
        self.assertEqual(c_admin.get(reverse("flota:auditoria")).status_code, 200)

        c_ger = self.login_as("gerencia")
        self.assertEqual(c_ger.get(reverse("flota:auditoria")).status_code, 200)

        c_tec = self.login_as("tecnico")
        resp_tec = c_tec.get(reverse("flota:auditoria"))
        self.assertEqual(resp_tec.status_code, 302)

    # 4. INTEGRACIÓN TELEMETRÍA TELTONIKA, CARGA MASIVA, QR SGI Y EXPORTACIONES INTER-ÁREAS
    def test_15_api_teltonika_avl_247_actualiza_y_bloquea_regresivos(self):
        c = Client()
        # Sin token ni sesión -> 401
        resp_unauth = c.post(
            reverse("flota:api_telemetria_teltonika"),
            data='{"codigo_interno": "VM-ARR-01", "io": {"247": 3780000}}',
            content_type="application/json",
        )
        self.assertEqual(resp_unauth.status_code, 401)

        # Con X-API-Key válida y AVL ID 247 (3780000 s = 1050 h) -> 200
        resp_ok = c.post(
            reverse("flota:api_telemetria_teltonika"),
            data='{"imei": "352093089412781", "codigo_interno": "VM-ARR-01", "io": {"1": 1, "247": 3780000}}',
            content_type="application/json",
            HTTP_X_API_KEY="VM-TELTONIKA-SGI-2026-TOKEN",
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.eq_arrendado.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horometro_total, 1050)
        self.assertTrue(AuditoriaNoSQL.objects.filter(modulo="Telemetría").exists())

        # Lectura regresiva desde Teltonika -> 422 bloqueada
        resp_reg = c.post(
            reverse("flota:api_telemetria_teltonika"),
            data='{"codigo_interno": "VM-ARR-01", "horometro_total": 900}',
            content_type="application/json",
            HTTP_X_API_KEY="VM-TELTONIKA-SGI-2026-TOKEN",
        )
        self.assertEqual(resp_reg.status_code, 422)

    def test_16_importacion_masiva_horometros_csv(self):
        c = self.login_as("tecnico")
        csv_bytes = b"codigo_interno,horometro_total,horas_mes\nVM-ARR-01,1120,175\nVM-BOD-01,50,0\n"
        f = SimpleUploadedFile("horometros_semana.csv", csv_bytes, content_type="text/csv")
        resp = c.post(reverse("flota:importar_horometros_masivo"), {"archivo_horometros": f})
        self.assertEqual(resp.status_code, 302)
        self.eq_arrendado.refresh_from_db()
        self.eq_bodega.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horometro_total, 1120)
        self.assertEqual(self.eq_arrendado.horas_mes, 175)
        self.assertEqual(self.eq_bodega.horometro_total, 50)

    def test_17_ficha_publica_qr_sgi_accesible_sin_login(self):
        c = Client()
        resp = c.get(reverse("flota:ficha_qr_sgi", args=["VM-ARR-01"]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "VM-ARR-01")
        self.assertContains(resp, "HABILITADO PARA OPERAR")

    def test_18_exportaciones_comercial_y_bodega_softland(self):
        c = self.login_as("admin_ti")
        r_com = c.get(reverse("flota:exportar_excesos_arriendo"))
        self.assertEqual(r_com.status_code, 200)
        self.assertIn("spreadsheetml.sheet", r_com["Content-Type"])

        r_bod = c.get(reverse("flota:exportar_compra_repuestos"))
        self.assertEqual(r_bod.status_code, 200)
        self.assertIn("spreadsheetml.sheet", r_bod["Content-Type"])

    # 5. ENDURECIMIENTO ISO/IEC 27001 Y VALIDACIÓN ANTI-ANOMALÍAS ISO 9001
    @override_settings(DEBUG=False)
    def test_19_demo_login_bloqueado_con_404_en_produccion(self):
        c = Client()
        resp = c.post(reverse("flota:demo_login"), {"username": "admin_ti"})
        self.assertEqual(resp.status_code, 404)

    def test_20_login_bloquea_fuerza_bruta_tras_5_intentos_fallidos(self):
        cache.clear()
        c = Client()
        for _ in range(5):
            r = c.post(reverse("flota:login"), {"username": "admin_ti", "password": "ClaveIncorrecta!"})
            self.assertEqual(r.status_code, 200)

        # El 6to intento debe ser bloqueado con HTTP 429 (ISO/IEC 27001 A.8.5)
        r_lock = c.post(reverse("flota:login"), {"username": "admin_ti", "password": "Vilas2026!"})
        self.assertEqual(r_lock.status_code, 429)
        self.assertTrue(AuditoriaNoSQL.objects.filter(modulo="Seguridad / Login").exists())
        cache.clear()

    def test_21_horometro_rechaza_salto_anomalo_mayor_a_744_horas(self):
        c = self.login_as("tecnico")
        # eq_arrendado tiene 1000 h; intentar saltar a 2000 h (+1000 h > 744 h/mes) debe bloquearse
        c.post(
            reverse("flota:actualizar_horometro"),
            {"equipo_id": self.eq_arrendado.pk, "nueva_lectura": 2000, "horas_mes": 165},
        )
        self.eq_arrendado.refresh_from_db()
        self.assertEqual(self.eq_arrendado.horometro_total, 1000)

    def test_22_excel_sanitiza_formulas(self):
        from flota.views import sanitizar_celda_excel
        self.assertEqual(sanitizar_celda_excel("=SUM(A1:A5)"), "'=SUM(A1:A5)")
        self.assertEqual(sanitizar_celda_excel("KOMATSU"), "KOMATSU")
