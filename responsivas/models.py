from django.conf import settings
from django.db import models
from empleados.models import Empleado
from equipos.models import Equipo

TECNICOS = [
    ("Irving Sammer González", "Irving Sammer González"),
    ("Alexis Acosta", "Alexis Acosta"),
    ("Celia Hernández", "Celia Hernández"),
]


class ContadorResponsiva(models.Model):
    valor = models.PositiveIntegerField(default=0)

    @classmethod
    def siguiente(cls):
        contador, _ = cls.objects.get_or_create(pk=1)
        while True:
            contador.valor += 1
            # si ese folio ya existe (responsivas creadas con la lógica anterior), se salta
            if not Responsiva.objects.filter(folio=f"ALX-RESP-{contador.valor:05d}").exists():
                break
        contador.save()
        return contador.valor

    @classmethod
    def liberar_si_es_el_ultimo(cls, numero):
        contador, _ = cls.objects.get_or_create(pk=1)
        if contador.valor == numero:
            contador.valor -= 1
            contador.save()


class Responsiva(models.Model):
    folio = models.CharField(max_length=20, unique=True, blank=True)
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="responsivas")
    fecha = models.DateField(auto_now_add=True)
    quien_entrega = models.CharField(max_length=100, choices=TECNICOS)
    observaciones = models.TextField(blank=True)

    def save(self, *args, **kwargs):
        if not self.folio:
            numero = ContadorResponsiva.siguiente()
            self.folio = f"ALX-RESP-{numero:05d}"
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        try:
            numero = int(self.folio.split("-")[-1])
        except (ValueError, AttributeError):
            numero = None
        resultado = super().delete(*args, **kwargs)
        if numero is not None:
            ContadorResponsiva.liberar_si_es_el_ultimo(numero)
        return resultado

    def __str__(self):
        return f"{self.folio} - {self.empleado}"


class ResponsivaItem(models.Model):
    responsiva = models.ForeignKey(Responsiva, on_delete=models.CASCADE, related_name="items")
    equipo = models.ForeignKey(Equipo, on_delete=models.PROTECT, related_name="responsiva_items")
    cantidad = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.equipo} x{self.cantidad}"


class FirmaResponsiva(models.Model):
    """Constancia de conformidad capturada en el sistema (firma dibujada). Se conserva aunque se anule, con quién y por qué."""
    ROLES = [("entrega", "Quien entrega"), ("recibe", "Quien recibe")]

    responsiva = models.ForeignKey(Responsiva, on_delete=models.CASCADE, related_name="firmas")
    rol = models.CharField(max_length=10, choices=ROLES)
    nombre_firmante = models.CharField(max_length=150)
    imagen = models.TextField()                                   # PNG en base64; solo se entrega por la API autenticada y en el PDF
    huella_documento = models.CharField(max_length=64)            # SHA-256 del contenido de la responsiva al momento de firmar
    huella_firma = models.CharField(max_length=64)                # SHA-256 de la imagen de la firma
    fecha_hora = models.DateTimeField(auto_now_add=True)
    capturada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    capturada_por_nombre = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    dispositivo = models.CharField(max_length=255, blank=True)
    anulada = models.BooleanField(default=False)
    anulada_motivo = models.TextField(blank=True)
    anulada_por_nombre = models.CharField(max_length=150, blank=True)
    anulada_fecha = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["fecha_hora"]
        constraints = [
            models.UniqueConstraint(fields=["responsiva", "rol"], condition=models.Q(anulada=False), name="una_firma_vigente_por_rol"),
        ]

    def __str__(self):
        return f"{self.responsiva.folio} · {self.rol} · {self.nombre_firmante}"
