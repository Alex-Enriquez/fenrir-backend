"""Lógica de las solicitudes de acceso (aprobar / rechazar) en un solo lugar."""
from django.db import transaction
from django.utils import timezone

from .models import SolicitudAcceso


class SolicitudYaResuelta(Exception):
    pass


def _nombre_admin(admin):
    if admin is None:
        return ""
    perfil = getattr(admin, "perfil", None)
    return (perfil.nombre_completo if perfil and perfil.nombre_completo else admin.username)[:150]


def _cerrar(solicitud, estado, admin):
    solicitud.estado = estado
    solicitud.resuelta_por = admin
    solicitud.resuelta_por_nombre = _nombre_admin(admin)
    solicitud.fecha_resolucion = timezone.now()
    solicitud.save()


def resolver(solicitud_id, aprobar, admin):
    """Aprueba o rechaza una solicitud pendiente. Lanza SolicitudYaResuelta si otra persona ya la resolvió."""
    with transaction.atomic():
        solicitud = SolicitudAcceso.objects.select_for_update().get(pk=solicitud_id)
        if solicitud.estado != "pendiente":
            raise SolicitudYaResuelta(solicitud)
        usuario = solicitud.user
        if aprobar:
            if usuario is not None:
                usuario.is_active = True
                usuario.save(update_fields=["is_active"])
            _cerrar(solicitud, "aprobada", admin)
        else:
            _cerrar(solicitud, "rechazada", admin)          # se guarda antes: al borrar la cuenta el vínculo queda vacío
            if usuario is not None and not usuario.is_active:
                usuario.delete()
        return solicitud


def cerrar_pendientes_de(usuario, aprobada, admin):
    """Cuando la decisión se toma desde la pantalla de Usuarios (activar o eliminar la cuenta)."""
    with transaction.atomic():
        for s in SolicitudAcceso.objects.select_for_update().filter(user=usuario, estado="pendiente"):
            _cerrar(s, "aprobada" if aprobada else "rechazada", admin)
