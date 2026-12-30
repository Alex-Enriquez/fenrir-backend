from django.conf import settings
from django.db import models


class Perfil(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="perfil")
    nombre_completo = models.CharField(max_length=150, blank=True)
    puesto = models.CharField(max_length=100, blank=True)
    ha_visto_bienvenida = models.BooleanField(default=False)
    mostrar_tips = models.BooleanField(default=True)
    fecha_ultimo_tip = models.DateField(blank=True, null=True)

    def __str__(self):
        return f"Perfil de {self.user.username}"


class SolicitudAcceso(models.Model):
    """Registro de una persona que pidió acceso al sistema y de lo que se decidió. Se conserva aunque la cuenta se elimine."""
    ESTADOS = [("pendiente", "Pendiente"), ("aprobada", "Aprobada"), ("rechazada", "Rechazada")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="solicitudes_acceso")
    correo = models.EmailField()
    nombre_completo = models.CharField(max_length=150, blank=True)
    estado = models.CharField(max_length=10, choices=ESTADOS, default="pendiente")
    fecha_solicitud = models.DateTimeField(auto_now_add=True)
    resuelta_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    resuelta_por_nombre = models.CharField(max_length=150, blank=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha_solicitud"]
        constraints = [
            # una persona no puede tener dos solicitudes pendientes a la vez
            models.UniqueConstraint(fields=["user"], condition=models.Q(estado="pendiente"), name="una_solicitud_pendiente_por_usuario"),
        ]

    def __str__(self):
        return f"{self.correo} ({self.estado})"
