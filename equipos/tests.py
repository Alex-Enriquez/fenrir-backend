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

    def test_tecnico_no_puede_escribir_numero_a_mano(self):
        r = self._alta(self.tecnico, numero_inventario="ALX-TI-0099")
        self.assertEqual(r.status_code, 400)
        self.assertIn("administrador", str(r.data["numero_inventario"]))

    def test_tecnico_puede_dar_de_alta_sin_numero(self):
        self.assertEqual(self._alta(self.tecnico).data["numero_inventario"], "ALX-TI-0001")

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

    def test_editar_no_cambia_el_numero_ni_estorba_al_tecnico(self):
        eq = self._alta(self.admin).data
        r = self.tecnico.patch(f"/api/equipos/{eq['id']}/", {"marca": "Lenovo", "numero_inventario": eq["numero_inventario"]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["numero_inventario"], "ALX-TI-0001")

    def test_tecnico_no_cambia_el_numero_de_uno_existente(self):
        eq = self._alta(self.admin).data
        r = self.tecnico.patch(f"/api/equipos/{eq['id']}/", {"numero_inventario": "OTRO-1"}, format="json")
        self.assertEqual(r.status_code, 400)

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
        r = self.tecnico.patch(f"/api/equipos/{viejo.id}/", {"marca": "HP2", "procesador": "Intel raro"}, format="json")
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
