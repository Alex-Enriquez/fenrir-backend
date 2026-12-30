import base64
import io

from django.contrib.auth.models import User
from django.test import TestCase
from PIL import Image, ImageDraw
from rest_framework.test import APIClient

from empleados.models import Departamento, Empleado
from equipos.models import CategoriaEquipo, Equipo
from perfil.models import Perfil

from .models import FirmaResponsiva, Responsiva


def _png(rayas=True, tamano=(400, 150), formato="PNG"):
    img = Image.new("RGB", tamano, (255, 255, 255))
    if rayas:
        d = ImageDraw.Draw(img)
        d.line([(20, 100), (120, 30), (200, 110), (320, 40)], fill=(10, 10, 80), width=5)
    buf = io.BytesIO()
    img.save(buf, formato)
    return "data:image/%s;base64,%s" % (formato.lower(), base64.b64encode(buf.getvalue()).decode())


class FirmasDeResponsivas(TestCase):
    def setUp(self):
        u = User.objects.create_user(username="admin@alam.mx", password="Clave1234", is_staff=True)
        Perfil.objects.create(user=u, nombre_completo="Ana Administradora")
        self.c = APIClient()
        self.c.force_authenticate(u)
        dep = Departamento.objects.create(nombre="Ventas")
        self.emp = Empleado.objects.create(nombre_completo="Juana Pérez", correo="j@alam.mx", departamento=dep, puesto="Ejecutiva")
        cat = CategoriaEquipo.objects.create(nombre="Laptop")
        self.eq = Equipo.objects.create(categoria=cat, marca="Dell", modelo="L", numero_serie="S1")
        r = self.c.post("/api/responsivas/", {"empleado": self.emp.id, "quien_entrega": "Alexis Acosta", "items": [{"equipo": self.eq.id, "cantidad": 1}]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.id = r.data["id"]
        self.url = f"/api/responsivas/{self.id}/"

    def firmar(self, rol="recibe", imagen=None, confirmado=True):
        return self.c.post(self.url + "firmar/", {"rol": rol, "imagen": _png() if imagen is None else imagen, "confirmado": confirmado}, format="json")

    def test_sin_firmas_todo_funciona_como_antes(self):
        d = self.c.get(self.url).data
        self.assertEqual((d["estado_firma"], d["bloqueada"], d["firmas"]), ("sin_firmar", False, []))
        pdf = self.c.get(self.url + "pdf/")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_firmar_guarda_evidencia_y_no_expone_la_imagen(self):
        r = self.firmar("recibe")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["estado_firma"], "parcial")
        f = r.data["firmas"][0]
        self.assertEqual((f["rol"], f["nombre_firmante"], f["capturada_por_nombre"]), ("recibe", "Juana Pérez", "Ana Administradora"))
        self.assertNotIn("imagen", f)
        reg = FirmaResponsiva.objects.get()
        self.assertEqual(len(reg.huella_documento), 64)
        self.assertEqual(len(reg.huella_firma), 64)
        self.assertEqual(self.firmar("entrega").data["estado_firma"], "firmada")
        self.assertEqual(FirmaResponsiva.objects.get(rol="entrega").nombre_firmante, "Alexis Acosta")

    def test_requiere_confirmacion_y_rol(self):
        self.assertEqual(self.firmar(confirmado=False).status_code, 400)
        self.assertEqual(self.firmar(rol="otro").status_code, 400)

    def test_rechaza_firma_en_blanco_o_archivo_invalido(self):
        self.assertEqual(self.firmar(imagen=_png(rayas=False)).status_code, 400)
        self.assertEqual(self.firmar(imagen="data:image/png;base64,AAAA").status_code, 400)
        self.assertEqual(self.firmar(imagen=_png(formato="JPEG")).status_code, 400)
        self.assertEqual(self.firmar(imagen="").status_code, 400)
        self.assertEqual(FirmaResponsiva.objects.count(), 0)

    def test_no_se_sobrescribe_una_firma_vigente(self):
        self.firmar("recibe")
        r = self.firmar("recibe")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(FirmaResponsiva.objects.count(), 1)

    def test_con_firmas_no_se_puede_modificar_ni_eliminar(self):
        self.firmar("recibe")
        self.assertEqual(self.c.patch(self.url, {"observaciones": "x"}, format="json").status_code, 409)
        self.assertEqual(self.c.delete(self.url).status_code, 409)
        self.assertTrue(Responsiva.objects.filter(pk=self.id).exists())

    def test_anular_exige_motivo_deja_constancia_y_permite_firmar_de_nuevo(self):
        self.firmar("recibe")
        self.assertEqual(self.c.post(self.url + "anular-firmas/", {"motivo": "corto"}, format="json").status_code, 400)
        r = self.c.post(self.url + "anular-firmas/", {"motivo": "Se capturó en el equipo equivocado"}, format="json")
        self.assertEqual((r.status_code, r.data["estado_firma"], r.data["bloqueada"]), (200, "sin_firmar", False))
        a = FirmaResponsiva.objects.get()
        self.assertEqual((a.anulada, a.anulada_por_nombre, a.anulada_motivo), (True, "Ana Administradora", "Se capturó en el equipo equivocado"))
        self.assertEqual(r.data["firmas"][0]["anulada"], True)           # el historial se conserva
        self.assertEqual(self.firmar("recibe").status_code, 201)         # y se puede firmar de nuevo
        self.assertEqual(FirmaResponsiva.objects.count(), 2)
        self.assertEqual(self.c.post(self.url + "anular-firmas/", {"motivo": "Otro motivo válido"}, format="json").status_code, 200)
        self.assertEqual(self.c.post(self.url + "anular-firmas/", {"motivo": "Otro motivo válido"}, format="json").status_code, 409)

    def test_despues_de_anular_se_puede_eliminar(self):
        self.firmar("recibe")
        self.c.post(self.url + "anular-firmas/", {"motivo": "Responsiva de prueba"}, format="json")
        self.assertEqual(self.c.delete(self.url).status_code, 204)

    def test_solo_administradores(self):
        t = User.objects.create_user(username="t@alam.mx", password="Clave1234")
        c = APIClient()
        c.force_authenticate(t)
        self.assertEqual(c.post(self.url + "firmar/", {"rol": "recibe", "imagen": _png(), "confirmado": True}, format="json").status_code, 403)
        self.assertEqual(c.post(self.url + "anular-firmas/", {"motivo": "No debería poder"}, format="json").status_code, 403)

    def test_pdf_con_firmas_incluye_las_imagenes(self):
        sin = len(self.c.get(self.url + "pdf/").content)
        self.firmar("recibe")
        self.firmar("entrega")
        con = self.c.get(self.url + "pdf/")
        self.assertEqual(con.status_code, 200)
        self.assertGreater(len(con.content), sin)

    def test_la_huella_cambia_si_cambia_el_contenido(self):
        from .firmas import huella_documento
        r = Responsiva.objects.get(pk=self.id)
        antes = huella_documento(r)
        self.assertEqual(antes, huella_documento(r))
        Equipo.objects.filter(pk=self.eq.id).update(numero_serie="OTRA")
        self.assertNotEqual(antes, huella_documento(Responsiva.objects.get(pk=self.id)))

    def test_la_firma_no_se_puede_enviar_al_crear(self):
        r = self.c.post("/api/responsivas/", {"empleado": self.emp.id, "quien_entrega": "Alexis Acosta", "items": [{"equipo": self.eq.id, "cantidad": 1}],
                                              "firmas": [{"rol": "recibe"}], "bloqueada": True}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["estado_firma"], r.data["bloqueada"]), ("sin_firmar", False))
