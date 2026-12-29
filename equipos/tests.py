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
