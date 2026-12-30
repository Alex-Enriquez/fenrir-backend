from django.core.exceptions import ObjectDoesNotExist
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import SolicitudAcceso
from .solicitudes import SolicitudYaResuelta, resolver


def _dato(s):
    return {
        "id": s.id, "correo": s.correo, "nombre_completo": s.nombre_completo, "estado": s.estado,
        "fecha_solicitud": s.fecha_solicitud, "resuelta_por": s.resuelta_por_nombre, "fecha_resolucion": s.fecha_resolucion,
    }


class NotificacionesView(APIView):
    """Lo que el administrador debe atender (hoy: cuentas nuevas por aprobar) y lo último que se resolvió."""
    permission_classes = [IsAdminUser]

    def get(self, request):
        pendientes = list(SolicitudAcceso.objects.filter(estado="pendiente").order_by("fecha_solicitud"))
        recientes = SolicitudAcceso.objects.exclude(estado="pendiente").order_by("-fecha_resolucion")[:10]
        return Response({
            "total": len(pendientes),
            "solicitudes_pendientes": [_dato(s) for s in pendientes],
            "solicitudes_recientes": [_dato(s) for s in recientes],
        })


class ResolverSolicitudView(APIView):
    permission_classes = [IsAdminUser]

    def post(self, request, pk, accion):
        if accion not in ("aprobar", "rechazar"):
            return Response({"detail": "Acción no válida."}, status=404)
        try:
            solicitud = resolver(pk, accion == "aprobar", request.user)
        except ObjectDoesNotExist:
            return Response({"detail": "Esa solicitud ya no existe."}, status=404)
        except SolicitudYaResuelta as e:
            s = e.args[0]
            quien = f" por {s.resuelta_por_nombre}" if s.resuelta_por_nombre else ""
            return Response({"detail": f"Esta solicitud ya fue {s.estado}{quien}."}, status=409)
        return Response(_dato(solicitud))
