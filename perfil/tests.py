from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Perfil, SolicitudAcceso

CLAVE = "Clave1234"


def _admin():
    u = User.objects.create_user(username="admin@alam.mx", password=CLAVE, is_staff=True)
    Perfil.objects.create(user=u, nombre_completo="Ana Administradora")
    c = APIClient()
    c.force_authenticate(u)
    return u, c


def _registrar(correo="nuevo@alam.mx", nombre="Nuevo Usuario"):
    return APIClient().post("/api/auth/registro/", {"nombre_completo": nombre, "correo": correo, "password": CLAVE}, format="json")


class SolicitudesDeAcceso(TestCase):
    def setUp(self):
        self.admin, self.c = _admin()

    def test_registro_crea_una_solicitud_pendiente(self):
        self.assertEqual(_registrar().status_code, 201)
        s = SolicitudAcceso.objects.get()
        self.assertEqual((s.estado, s.correo, s.nombre_completo), ("pendiente", "nuevo@alam.mx", "Nuevo Usuario"))
        self.assertFalse(s.user.is_active)

    def test_no_se_duplica_una_solicitud(self):
        _registrar()
        self.assertEqual(_registrar().status_code, 400)
        self.assertEqual(SolicitudAcceso.objects.count(), 1)

    def test_notificaciones_solo_para_administradores(self):
        self.assertEqual(APIClient().get("/api/notificaciones/").status_code, 401)
        tecnico = User.objects.create_user(username="t@alam.mx", password=CLAVE)
        c = APIClient()
        c.force_authenticate(tecnico)
        self.assertEqual(c.get("/api/notificaciones/").status_code, 403)
        self.assertEqual(c.post("/api/solicitudes-acceso/1/aprobar/").status_code, 403)

    def test_notificaciones_listan_pendientes(self):
        _registrar("a@alam.mx", "Ana Uno")
        _registrar("b@alam.mx", "Beto Dos")
        d = self.c.get("/api/notificaciones/").data
        self.assertEqual(d["total"], 2)
        self.assertEqual([s["correo"] for s in d["solicitudes_pendientes"]], ["a@alam.mx", "b@alam.mx"])

    def test_aprobar_activa_la_cuenta_y_permite_entrar(self):
        _registrar()
        s = SolicitudAcceso.objects.get()
        r = self.c.post(f"/api/solicitudes-acceso/{s.id}/aprobar/")
        self.assertEqual((r.status_code, r.data["estado"], r.data["resuelta_por"]), (200, "aprobada", "Ana Administradora"))
        s.user.refresh_from_db()
        self.assertTrue(s.user.is_active)
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "nuevo@alam.mx", "password": CLAVE}, format="json").status_code, 200)
        d = self.c.get("/api/notificaciones/").data
        self.assertEqual(d["total"], 0)
        self.assertEqual(d["solicitudes_recientes"][0]["estado"], "aprobada")

    def test_rechazar_conserva_el_registro_y_libera_el_correo(self):
        _registrar()
        s = SolicitudAcceso.objects.get()
        r = self.c.post(f"/api/solicitudes-acceso/{s.id}/rechazar/")
        self.assertEqual((r.status_code, r.data["estado"]), (200, "rechazada"))
        self.assertFalse(User.objects.filter(username="nuevo@alam.mx").exists())
        s.refresh_from_db()
        self.assertEqual((s.estado, s.correo, s.user), ("rechazada", "nuevo@alam.mx", None))
        self.assertEqual(_registrar().status_code, 201)            # puede volver a pedirlo
        self.assertEqual(SolicitudAcceso.objects.count(), 2)

    def test_resolver_dos_veces_avisa_quien_la_resolvio(self):
        _registrar()
        s = SolicitudAcceso.objects.get()
        self.c.post(f"/api/solicitudes-acceso/{s.id}/aprobar/")
        r = self.c.post(f"/api/solicitudes-acceso/{s.id}/rechazar/")
        self.assertEqual(r.status_code, 409)
        self.assertIn("aprobada por Ana Administradora", r.data["detail"])
        self.assertTrue(User.objects.get(username="nuevo@alam.mx").is_active)   # el rechazo tardío no borró nada

    def test_solicitud_inexistente_y_accion_invalida(self):
        self.assertEqual(self.c.post("/api/solicitudes-acceso/999/aprobar/").status_code, 404)
        self.assertEqual(self.c.post("/api/solicitudes-acceso/1/borrar/").status_code, 404)

    def test_activar_desde_usuarios_marca_la_solicitud_aprobada(self):
        _registrar()
        u = User.objects.get(username="nuevo@alam.mx")
        r = self.c.patch(f"/api/usuarios-sistema/{u.id}/", {"is_active": True}, format="json")
        self.assertEqual(r.status_code, 200)
        s = SolicitudAcceso.objects.get()
        self.assertEqual((s.estado, s.resuelta_por_id), ("aprobada", self.admin.id))

    def test_eliminar_desde_usuarios_marca_la_solicitud_rechazada(self):
        _registrar()
        u = User.objects.get(username="nuevo@alam.mx")
        self.assertEqual(self.c.delete(f"/api/usuarios-sistema/{u.id}/").status_code, 204)
        s = SolicitudAcceso.objects.get()
        self.assertEqual((s.estado, s.user), ("rechazada", None))

    def test_solo_una_pendiente_por_usuario_a_nivel_de_base_de_datos(self):
        from django.db import IntegrityError, transaction
        _registrar()
        u = User.objects.get(username="nuevo@alam.mx")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SolicitudAcceso.objects.create(user=u, correo=u.username)
