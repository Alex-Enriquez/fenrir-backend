import base64
from pathlib import Path
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.template.loader import render_to_string
from django.http import HttpResponse
from rest_framework import viewsets
from rest_framework.permissions import IsAdminUser
from rest_framework.decorators import action
from rest_framework.response import Response
from xhtml2pdf import pisa
from asignaciones.models import Asignacion
from . import firmas as fz
from .models import FirmaResponsiva, Responsiva
from .serializers import ResponsivaSerializer


class ResponsivaViewSet(viewsets.ModelViewSet):
    queryset = Responsiva.objects.all().order_by("-id").prefetch_related("firmas", "items__equipo")
    serializer_class = ResponsivaSerializer
    permission_classes = [IsAdminUser]

    @transaction.atomic
    def perform_create(self, serializer):
        # Todo o nada: la responsiva, su folio y el cambio de asignaciones se guardan juntos.
        responsiva = serializer.save()

        # Sincroniza Asignaciones: cada equipo incluido queda asignado a este empleado
        for item in responsiva.items.all():
            ya_activa = Asignacion.objects.filter(
                equipo=item.equipo, fecha_devolucion__isnull=True
            ).first()
            if ya_activa and ya_activa.empleado_id != responsiva.empleado_id:
                ya_activa.fecha_devolucion = responsiva.fecha
                ya_activa.save()
                ya_activa = None
            if not ya_activa:
                Asignacion.objects.create(empleado=responsiva.empleado, equipo=item.equipo)

    def _bloqueada(self, responsiva):
        return responsiva.firmas.filter(anulada=False).exists()

    def update(self, request, *args, **kwargs):
        if self._bloqueada(self.get_object()):
            return Response({"detail": "Esta responsiva ya tiene firmas y no se puede modificar. Para corregirla, un administrador debe anular las firmas indicando el motivo."}, status=409)
        return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if self._bloqueada(self.get_object()):
            return Response({"detail": "Esta responsiva ya tiene firmas y no se puede eliminar. Para corregirla, un administrador debe anular las firmas indicando el motivo."}, status=409)
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["post"])
    def firmar(self, request, pk=None):
        """Guarda la firma dibujada de quien entrega o de quien recibe. No sobrescribe: una firma vigente solo se retira anulándola."""
        rol = request.data.get("rol")
        if rol not in ("entrega", "recibe"):
            return Response({"error": "Indica si firma quien entrega o quien recibe."}, status=400)
        if request.data.get("confirmado") is not True:
            return Response({"error": "Debes confirmar que la persona leyó la responsiva y firma de conformidad."}, status=400)
        try:
            png, huella_firma = fz.procesar_imagen(request.data.get("imagen"))
        except fz.FirmaInvalida as e:
            return Response({"error": str(e)}, status=400)
        try:
            with transaction.atomic():
                responsiva = Responsiva.objects.select_for_update().get(pk=pk)
                if responsiva.firmas.filter(rol=rol, anulada=False).exists():
                    return Response({"detail": "Esa firma ya fue capturada. Para cambiarla hay que anular las firmas con un motivo."}, status=409)
                FirmaResponsiva.objects.create(
                    responsiva=responsiva, rol=rol,
                    nombre_firmante=responsiva.quien_entrega if rol == "entrega" else responsiva.empleado.nombre_completo,
                    imagen=png, huella_firma=huella_firma, huella_documento=fz.huella_documento(responsiva),
                    capturada_por=request.user, capturada_por_nombre=fz.nombre_de(request.user),
                    ip=fz.ip_de(request), dispositivo=request.META.get("HTTP_USER_AGENT", "")[:255],
                )
        except IntegrityError:
            return Response({"detail": "Esa firma ya fue capturada."}, status=409)
        return Response(self.get_serializer(self.get_object()).data, status=201)

    @action(detail=True, methods=["post"], url_path="anular-firmas")
    def anular_firmas(self, request, pk=None):
        """Procedimiento controlado para poder corregir una responsiva firmada: exige motivo y deja constancia."""
        motivo = (request.data.get("motivo") or "").strip()
        if len(motivo) < 10:
            return Response({"error": "Escribe el motivo (al menos 10 caracteres)."}, status=400)
        with transaction.atomic():
            responsiva = Responsiva.objects.select_for_update().get(pk=pk)
            vigentes = responsiva.firmas.filter(anulada=False)
            if not vigentes.exists():
                return Response({"detail": "Esta responsiva no tiene firmas vigentes."}, status=409)
            vigentes.update(anulada=True, anulada_motivo=motivo, anulada_por_nombre=fz.nombre_de(request.user), anulada_fecha=timezone.now())
        return Response(self.get_serializer(self.get_object()).data)

    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        responsiva = self.get_object()
        items = responsiva.items.all()
        firmas_vigentes = [f for f in responsiva.firmas.all() if not f.anulada]
        huella_actual = fz.huella_documento(responsiva) if firmas_vigentes else ""

        ruta_logo = Path(settings.BASE_DIR) / "alamex_logo.png"
        logo_base64 = base64.b64encode(ruta_logo.read_bytes()).decode() if ruta_logo.exists() else ""

        html = render_to_string("responsivas/responsiva_pdf.html", {
            "responsiva": responsiva,
            "items": items,
            "logo_base64": logo_base64,
            "firmas": firmas_vigentes,
            "firma_entrega": next((f for f in firmas_vigentes if f.rol == "entrega"), None),
            "firma_recibe": next((f for f in firmas_vigentes if f.rol == "recibe"), None),
            "huella_corta": (firmas_vigentes[0].huella_documento[:16].upper() if firmas_vigentes else ""),
            "cambio_tras_firma": any(f.huella_documento != huella_actual for f in firmas_vigentes),
        })

        response = HttpResponse(content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{responsiva.folio}.pdf"'

        pisa_status = pisa.CreatePDF(html, dest=response)
        if pisa_status.err:
            return Response({"error": "No se pudo generar el PDF."}, status=500)

        return response
