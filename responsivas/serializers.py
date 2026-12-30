from rest_framework import serializers
from .models import Responsiva, ResponsivaItem


class ResponsivaItemSerializer(serializers.ModelSerializer):
    equipo_nombre = serializers.CharField(source="equipo.__str__", read_only=True)

    class Meta:
        model = ResponsivaItem
        fields = ["id", "equipo", "equipo_nombre", "cantidad"]


class ResponsivaSerializer(serializers.ModelSerializer):
    items = ResponsivaItemSerializer(many=True)
    empleado_nombre = serializers.CharField(source="empleado.nombre_completo", read_only=True)
    firmas = serializers.SerializerMethodField()
    estado_firma = serializers.SerializerMethodField()
    bloqueada = serializers.SerializerMethodField()

    class Meta:
        model = Responsiva
        fields = ["id", "folio", "empleado", "empleado_nombre", "fecha", "quien_entrega", "observaciones", "items", "firmas", "estado_firma", "bloqueada"]
        read_only_fields = ["folio", "fecha"]

    @staticmethod
    def _vigentes(obj):
        return [f for f in obj.firmas.all() if not f.anulada]      # .all() para aprovechar el prefetch

    def get_firmas(self, obj):
        # Nunca se incluye la imagen de la firma: solo quién, cuándo y si sigue vigente
        return [
            {"id": f.id, "rol": f.rol, "nombre_firmante": f.nombre_firmante, "fecha_hora": f.fecha_hora,
             "capturada_por_nombre": f.capturada_por_nombre, "anulada": f.anulada, "anulada_motivo": f.anulada_motivo,
             "anulada_por_nombre": f.anulada_por_nombre, "anulada_fecha": f.anulada_fecha}
            for f in obj.firmas.all()
        ]

    def get_estado_firma(self, obj):
        n = len(self._vigentes(obj))
        return "sin_firmar" if n == 0 else ("firmada" if n >= 2 else "parcial")

    def get_bloqueada(self, obj):
        return len(self._vigentes(obj)) > 0

    def validate_items(self, valor):
        if not valor:
            raise serializers.ValidationError("La responsiva debe incluir al menos un equipo.")
        return valor

    def create(self, validated_data):
        items_data = validated_data.pop("items")
        responsiva = Responsiva.objects.create(**validated_data)
        for item in items_data:
            ResponsivaItem.objects.create(responsiva=responsiva, **item)
        return responsiva
