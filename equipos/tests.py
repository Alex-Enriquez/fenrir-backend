import threading

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, TransactionTestCase
from rest_framework.test import APIClient

from equipos.models import CategoriaEquipo, ContadorInventario, Equipo


def _cliente(es_admin):
    usuario = User.objects.create_user(
        username="admin" if es_admin else "tecnico", password="Clave1234", is_staff=es_admin
    )
    c = APIClient()
    c.force_authenticate(usuario)
    return c


class NumeroInventarioAutomatico(TestCase):
    def setUp(self):
        self.cat = CategoriaEquipo.objects.create(nombre="Laptop")
        self.admin = _cliente(True)
        self.tecnico = _cliente(False)

    def _alta(self, cliente, **extra):
        datos = {"categoria": self.cat.id, "marca": "Dell", "modelo": "Latitude"}
        datos.update(extra)
        return cliente.post("/api/equipos/", datos, format="json")

    def test_consecutivos_con_formato(self):
        numeros = [self._alta(self.admin).data["numero_inventario"] for _ in range(3)]
        self.assertEqual(numeros, ["ALX-TI-0001", "ALX-TI-0002", "ALX-TI-0003"])

    def test_vista_previa_no_reserva(self):
        a = self.admin.get("/api/equipos/siguiente-inventario/").data["numero"]
        b = self.admin.get("/api/equipos/siguiente-inventario/").data["numero"]
        self.assertEqual((a, b), ("ALX-TI-0001", "ALX-TI-0001"))
        self.assertEqual(self._alta(self.admin).data["numero_inventario"], "ALX-TI-0001")
        self.assertEqual(self.admin.get("/api/equipos/siguiente-inventario/").data["numero"], "ALX-TI-0002")

    def test_numero_eliminado_no_se_reutiliza(self):
        primero = self._alta(self.admin).data
        self.admin.delete(f"/api/equipos/{primero['id']}/")
        self.assertEqual(self._alta(self.admin).data["numero_inventario"], "ALX-TI-0002")

    def test_guardado_fallido_no_gasta_numero(self):
        self.assertEqual(self.admin.post("/api/equipos/", {"marca": "x"}, format="json").status_code, 400)
        self.assertEqual(self._alta(self.admin).data["numero_inventario"], "ALX-TI-0001")

    def test_tecnico_no_puede_dar_de_alta(self):
        r = self._alta(self.tecnico, numero_inventario="ALX-TI-0099")
        self.assertEqual(r.status_code, 403)
        self.assertIn("administrador", r.data["detail"])
        self.assertEqual(self._alta(self.tecnico).status_code, 403)

    def test_admin_numero_manual_y_repetido(self):
        self.assertEqual(self._alta(self.admin, numero_inventario="ESP-EXTRA-1").status_code, 201)
        r = self._alta(self.admin, numero_inventario="ESP-EXTRA-1")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Ya existe", str(r.data["numero_inventario"]))

    def test_manual_alto_hace_que_el_automatico_lo_respete(self):
        self._alta(self.admin, numero_inventario="alx-ti-0010")   # se normaliza a mayúsculas
        self.assertEqual(self._alta(self.admin).data["numero_inventario"], "ALX-TI-0011")

    def test_compatibilidad_con_formatos_viejos(self):
        Equipo.objects.create(categoria=self.cat, marca="HP", modelo="x", numero_inventario="ALX-PER-0001")
        self.assertEqual(self._alta(self.admin).data["numero_inventario"], "ALX-TI-0001")

    def test_editar_no_cambia_el_numero(self):
        eq = self._alta(self.admin).data
        r = self.admin.patch(f"/api/equipos/{eq['id']}/", {"marca": "Lenovo", "numero_inventario": eq["numero_inventario"]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["numero_inventario"], "ALX-TI-0001")

    def test_tecnico_no_cambia_el_numero_de_uno_existente(self):
        eq = self._alta(self.admin).data
        r = self.tecnico.patch(f"/api/equipos/{eq['id']}/", {"numero_inventario": "OTRO-1"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.admin.get(f"/api/equipos/{eq['id']}/").data["numero_inventario"], "ALX-TI-0001")

    def test_equipos_viejos_sin_numero_se_quedan_igual(self):
        viejo = Equipo.objects.create(categoria=self.cat, marca="HP", modelo="x", numero_inventario="X-1")
        r = self.admin.patch(f"/api/equipos/{viejo.id}/", {"marca": "HP2"}, format="json")
        self.assertEqual(r.data["numero_inventario"], "X-1")


class NumeroInventarioSimultaneo(TransactionTestCase):
    """Altas al mismo tiempo (hilos, conexiones distintas a PostgreSQL): ningún número se repite."""

    def test_altas_simultaneas(self):
        cat = CategoriaEquipo.objects.create(nombre="Laptop")
        hilos_n, resultados, errores = 12, [], []

        def alta():
            try:
                resultados.append(Equipo.objects.create(categoria=cat, marca="Dell", modelo="L").numero_inventario)
            except Exception as e:   # pragma: no cover
                errores.append(repr(e))
            finally:
                connection.close()

        hilos = [threading.Thread(target=alta) for _ in range(hilos_n)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        self.assertEqual(errores, [])
        self.assertEqual(len(set(resultados)), hilos_n)
        self.assertEqual(sorted(resultados), [ContadorInventario.formato(i) for i in range(1, hilos_n + 1)])
        self.assertEqual(ContadorInventario.objects.get(pk=1).valor, hilos_n)


class PerfilesDeCategoria(TestCase):
    def setUp(self):
        self.admin = _cliente(True)
        self.tecnico = _cliente(False)
        from equipos.perfiles import inferir_perfil
        self.inferir = inferir_perfil

    def _cat(self, nombre, perfil=None):
        datos = {"nombre": nombre}
        if perfil:
            datos["perfil"] = perfil
        return self.admin.post("/api/categorias-equipo/", datos, format="json")

    def _alta(self, categoria_id, cliente=None, **extra):
        datos = {"categoria": categoria_id, "marca": "X", "modelo": "Y"}
        datos.update(extra)
        return (cliente or self.admin).post("/api/equipos/", datos, format="json")

    def test_inferencia_por_nombre(self):
        casos = {
            "Laptop": "computo", "PC de escritorio": "computo", "Computadora portátil": "computo", "Servidor": "computo",
            "Celular": "movil", "Tablet": "movil", "Teléfono": "movil", "iPhone": "movil",
            "Monitor": "otro", "Impresora": "otro", "Mouse": "otro", "Switch": "otro",
        }
        for nombre, esperado in casos.items():
            self.assertEqual(self.inferir(nombre), esperado, nombre)

    def test_categoria_nueva_deduce_su_tipo_y_se_puede_elegir(self):
        self.assertEqual(self._cat("Laptop Gamer").data["perfil"], "computo")
        self.assertEqual(self._cat("Radio de mano", "movil").data["perfil"], "movil")

    def test_tecnico_no_crea_categorias(self):
        r = self.tecnico.post("/api/categorias-equipo/", {"nombre": "Laptop"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_laptop_acepta_especificaciones_y_rechaza_imei(self):
        cat = self._cat("Laptop").data["id"]
        self.assertEqual(self._alta(cat, procesador="i5", memoria_ram="8GB DDR4", disco_tipo="SSD").status_code, 201)
        r = self._alta(cat, imei="123456789012345")
        self.assertEqual(r.status_code, 400)
        self.assertIn("imei", r.data)

    def test_celular_acepta_imei_y_rechaza_procesador(self):
        cat = self._cat("Celular").data["id"]
        self.assertEqual(self._alta(cat, imei="123456789012345", disco_capacidad="128 GB").status_code, 201)
        for campo, valor in (("procesador", "Snapdragon"), ("memoria_ram", "8GB"), ("disco_tipo", "SSD")):
            r = self._alta(cat, **{campo: valor})
            self.assertEqual(r.status_code, 400, campo)
            self.assertIn(campo, r.data)

    def test_monitor_solo_identificacion(self):
        cat = self._cat("Monitor").data["id"]
        self.assertEqual(self._alta(cat, ubicacion="TI").status_code, 201)
        for campo, valor in (("imei", "123456789012345"), ("procesador", "x"), ("memoria_ram", "8GB"), ("disco_capacidad", "1 TB")):
            self.assertEqual(self._alta(cat, **{campo: valor}).status_code, 400, campo)

    def test_error_se_explica_en_espanol(self):
        cat = self._cat("Monitor").data["id"]
        r = self._alta(cat, procesador="x")
        self.assertIn("no aplica a la categoría", str(r.data["procesador"]))

    def test_editar_no_borra_ni_bloquea_datos_viejos(self):
        """Un equipo con datos que hoy «no aplican» (capturados antes) los conserva y se puede seguir editando."""
        cat = self._cat("Monitor").data["id"]
        viejo = Equipo.objects.create(
            categoria_id=cat, marca="HP", modelo="Z", procesador="Intel raro", memoria_ram="4GB", imei="111111111111111",
        )
        r = self.admin.patch(f"/api/equipos/{viejo.id}/", {"marca": "HP2", "procesador": "Intel raro"}, format="json")
        self.assertEqual(r.status_code, 200)
        viejo.refresh_from_db()
        self.assertEqual((viejo.procesador, viejo.memoria_ram, viejo.imei), ("Intel raro", "4GB", "111111111111111"))
        # pero no se puede escribir un valor nuevo en un campo que no aplica
        self.assertEqual(self.admin.patch(f"/api/equipos/{viejo.id}/", {"procesador": "Otro"}, format="json").status_code, 400)

    def test_cambiar_de_categoria_conserva_los_datos(self):
        laptop = self._cat("Laptop").data["id"]
        movil = self._cat("Tablet").data["id"]
        eq = self._alta(laptop, procesador="i7", memoria_ram="16GB").data
        r = self.admin.patch(f"/api/equipos/{eq['id']}/", {"categoria": movil}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["procesador"], "i7")

    def test_linea_telefonica_se_muestra_y_el_operador_es_solo_admin(self):
        from empleados.lineas import LineaTelefonica
        cat = self._cat("Celular").data["id"]
        eq = self._alta(cat, imei="222222222222222").data
        self.assertIsNone(eq["linea_telefonica"])
        LineaTelefonica.objects.create(
            tipo="celular", numero="5512345678", nombre="Juan", equipo_id=eq["id"], operador="Telcel",
        )
        como_admin = self.admin.get(f"/api/equipos/{eq['id']}/").data["linea_telefonica"]
        como_tecnico = self.tecnico.get(f"/api/equipos/{eq['id']}/").data["linea_telefonica"]
        self.assertEqual(como_admin["numero"], "55 1234 5678")
        self.assertEqual(como_admin["operador"], "Telcel")
        self.assertEqual(como_tecnico["numero"], "55 1234 5678")
        self.assertNotIn("operador", como_tecnico)

    def test_la_lista_trae_el_tipo_de_formulario(self):
        cat = self._cat("Laptop").data["id"]
        self._alta(cat)
        self.assertEqual(self.admin.get("/api/equipos/").data[0]["categoria_perfil"], "computo")


import io
import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

_MEDIA = tempfile.mkdtemp(prefix="fenrir_media_")


def _imagen(formato="PNG", tamano=(2400, 1600), modo="RGB"):
    buf = io.BytesIO()
    Image.new(modo, tamano, (200, 30, 30) if modo == "RGB" else (200, 30, 30, 128)).save(buf, formato)
    return SimpleUploadedFile("foto." + formato.lower(), buf.getvalue(), content_type="image/" + formato.lower())


@override_settings(MEDIA_ROOT=_MEDIA)
class FotosYResponsable(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def setUp(self):
        self.cat = CategoriaEquipo.objects.create(nombre="Laptop")
        self.admin = _cliente(True)
        self.tecnico = _cliente(False)
        self.eq = self.admin.post("/api/equipos/", {"categoria": self.cat.id, "marca": "Dell", "modelo": "L"}, format="json").data

    def _subir(self, archivo, cliente=None):
        return (cliente or self.admin).post(f"/api/equipos/{self.eq['id']}/foto/", {"foto": archivo}, format="multipart")

    def test_subir_foto_la_optimiza_y_devuelve_ruta_relativa(self):
        r = self._subir(_imagen())
        self.assertEqual(r.status_code, 200)
        url = r.data["foto_url"]
        self.assertTrue(url.startswith("/media/equipos/") and url.endswith(".jpg"), url)
        archivo = Path(_MEDIA) / url.replace("/media/", "", 1)
        self.assertTrue(archivo.exists())
        with Image.open(archivo) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertLessEqual(max(img.size), 1200)

    def test_png_con_transparencia_se_acepta(self):
        self.assertEqual(self._subir(_imagen("PNG", (300, 200), "RGBA")).status_code, 200)

    def test_rechaza_lo_que_no_es_imagen(self):
        falso = SimpleUploadedFile("foto.jpg", b"esto no es una imagen", content_type="image/jpeg")
        r = self._subir(falso)
        self.assertEqual(r.status_code, 400)
        self.assertIn("imagen", r.data["error"])

    def test_rechaza_formatos_no_permitidos(self):
        r = self._subir(_imagen("GIF", (50, 50)))
        self.assertEqual(r.status_code, 400)
        self.assertIn("JPG, PNG o WEBP", r.data["error"])

    def test_sin_archivo(self):
        r = self.admin.post(f"/api/equipos/{self.eq['id']}/foto/", {}, format="multipart")
        self.assertEqual(r.status_code, 400)

    def test_reemplazar_borra_la_foto_anterior(self):
        a = self._subir(_imagen()).data["foto_url"]
        b = self._subir(_imagen(tamano=(500, 500))).data["foto_url"]
        self.assertNotEqual(a, b)
        self.assertFalse((Path(_MEDIA) / a.replace("/media/", "", 1)).exists())
        self.assertTrue((Path(_MEDIA) / b.replace("/media/", "", 1)).exists())

    def test_quitar_foto_solo_administrador(self):
        url = self._subir(_imagen()).data["foto_url"]
        self.assertEqual(self.tecnico.delete(f"/api/equipos/{self.eq['id']}/foto/").status_code, 403)
        r = self.admin.delete(f"/api/equipos/{self.eq['id']}/foto/")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.data["foto_url"])
        self.assertFalse((Path(_MEDIA) / url.replace("/media/", "", 1)).exists())

    def test_eliminar_equipo_borra_su_foto(self):
        url = self._subir(_imagen()).data["foto_url"]
        self.assertEqual(self.admin.delete(f"/api/equipos/{self.eq['id']}/").status_code, 204)
        self.assertFalse((Path(_MEDIA) / url.replace("/media/", "", 1)).exists())

    def test_la_foto_no_se_cambia_por_el_endpoint_normal(self):
        r = self.admin.patch(f"/api/equipos/{self.eq['id']}/", {"imagen": "equipos/otra.jpg", "marca": "HP"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.data["foto_url"])

    def test_sin_foto_devuelve_none(self):
        self.assertIsNone(self.admin.get(f"/api/equipos/{self.eq['id']}/").data["foto_url"])

    def test_responsable_sale_de_las_asignaciones_reales(self):
        from asignaciones.models import Asignacion
        from empleados.models import Departamento, Empleado
        self.assertIsNone(self.admin.get(f"/api/equipos/{self.eq['id']}/").data["responsable"])
        dep = Departamento.objects.create(nombre="Ventas")
        emp = Empleado.objects.create(nombre_completo="Juana Pérez", correo="juana@ejemplo.mx", departamento=dep, puesto="Ejecutiva")
        asig = Asignacion.objects.create(empleado=emp, equipo_id=self.eq["id"])
        d = self.admin.get(f"/api/equipos/{self.eq['id']}/").data
        self.assertEqual((d["responsable"], d["responsable_id"], d["estado"]), ("Juana Pérez", emp.id, "asignado"))
        asig.fecha_devolucion = asig.fecha_asignacion
        asig.save()
        d = self.admin.get(f"/api/equipos/{self.eq['id']}/").data
        self.assertEqual((d["responsable"], d["estado"]), (None, "disponible"))

    def test_la_lista_no_hace_una_consulta_por_equipo(self):
        for i in range(8):
            self.admin.post("/api/equipos/", {"categoria": self.cat.id, "marca": f"M{i}", "modelo": "x"}, format="json")
        with self.assertNumQueries(3):   # equipos+categoría, líneas, asignaciones (no crece con el número de equipos)
            self.admin.get("/api/equipos/")


class HistorialDelEquipo(TestCase):
    def setUp(self):
        from datetime import date
        from asignaciones.models import Asignacion
        from empleados.models import Departamento, Empleado
        self.admin, self.tecnico = _cliente(True), _cliente(False)
        cat = CategoriaEquipo.objects.create(nombre="Laptop")
        self.eq = Equipo.objects.create(categoria=cat, marca="Dell", modelo="L", numero_serie="S1")
        dep = Departamento.objects.create(nombre="TI")
        self.emp = Empleado.objects.create(nombre_completo="Juana Pérez", correo="j@alam.mx", departamento=dep, puesto="X")
        a = Asignacion.objects.create(empleado=self.emp, equipo=self.eq)
        Asignacion.objects.filter(pk=a.pk).update(fecha_asignacion=date(2026, 1, 10), fecha_devolucion=date(2026, 3, 1))
        from equipos.models import Mantenimiento
        Mantenimiento.objects.create(equipo=self.eq, fecha=date(2026, 2, 5), descripcion="No enciende", solucion="Cambio de fuente", costo="350.00")
        self.url = f"/api/equipos/{self.eq.id}/historial/"

    def test_linea_de_tiempo_ordenada_de_reciente_a_antiguo(self):
        ev = self.admin.get(self.url).data["eventos"]
        tipos = [e["tipo"] for e in ev]
        self.assertIn("alta", tipos)
        fechas = [str(e["fecha"]) for e in ev]
        self.assertEqual(fechas, sorted(fechas, reverse=True))
        titulos = [e["titulo"] for e in ev]
        self.assertIn("Asignado a Juana Pérez", titulos)
        self.assertIn("Devuelto por Juana Pérez", titulos)

    def test_costo_de_mantenimiento_solo_para_administrador(self):
        adm = [e for e in self.admin.get(self.url).data["eventos"] if e["tipo"] == "mantenimiento"][0]
        tec = [e for e in self.tecnico.get(self.url).data["eventos"] if e["tipo"] == "mantenimiento"][0]
        self.assertEqual(adm["costo"], "350.00")
        self.assertNotIn("costo", tec)

    def test_responsivas_solo_para_administrador(self):
        r = self.admin.post("/api/responsivas/", {"empleado": self.emp.id, "quien_entrega": "Alexis Acosta", "items": [{"equipo": self.eq.id, "cantidad": 1}]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(any(e["tipo"] == "responsiva" for e in self.admin.get(self.url).data["eventos"]))
        self.assertFalse(any(e["tipo"] == "responsiva" for e in self.tecnico.get(self.url).data["eventos"]))

    def test_equipo_inexistente(self):
        self.assertEqual(self.admin.get("/api/equipos/99999/historial/").status_code, 404)

    def test_requiere_sesion(self):
        from rest_framework.test import APIClient
        self.assertEqual(APIClient().get(self.url).status_code, 401)


class SoloAdministradoresEscriben(TestCase):
    """Consultar: cualquiera con sesión. Registrar, cambiar o eliminar: solo administradores (equipos, mantenimientos, licencias, asignaciones)."""

    RUTAS = ["equipos", "mantenimientos", "licencias", "asignaciones"]

    def setUp(self):
        self.admin, self.tecnico = _cliente(True), _cliente(False)

    def test_todos_pueden_consultar(self):
        for r in self.RUTAS:
            self.assertEqual(self.tecnico.get(f"/api/{r}/").status_code, 200, r)

    def test_un_tecnico_no_puede_escribir(self):
        for r in self.RUTAS:
            for metodo, url in (("post", f"/api/{r}/"), ("patch", f"/api/{r}/1/"), ("put", f"/api/{r}/1/"), ("delete", f"/api/{r}/1/")):
                resp = getattr(self.tecnico, metodo)(url, {}, format="json")
                self.assertEqual(resp.status_code, 403, f"{metodo} {url}")
                self.assertEqual(resp.data["detail"], "Solo un administrador puede hacer este cambio.")

    def test_un_tecnico_no_puede_importar_ni_subir_fotos(self):
        self.assertEqual(self.tecnico.post("/api/equipos/importar/", {}, format="multipart").status_code, 403)
        self.assertEqual(self.tecnico.post("/api/equipos/1/foto/", {}, format="multipart").status_code, 403)

    def test_el_administrador_si_puede(self):
        cat = CategoriaEquipo.objects.create(nombre="Laptop")
        r = self.admin.post("/api/equipos/", {"categoria": cat.id, "marca": "Dell", "modelo": "L"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.admin.patch(f"/api/equipos/{r.data['id']}/", {"marca": "HP"}, format="json").status_code, 200)
