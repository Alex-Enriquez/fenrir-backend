import re

from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver


class CategoriaEquipo(models.Model):
    """Laptop, PC de escritorio, Monitor, Impresora, etc."""
    nombre = models.CharField(max_length=100, unique=True)
    # Qué campos muestra el formulario del equipo (ver equipos/perfiles.py)
    perfil = models.CharField(
        "tipo de formulario", max_length=10, default="otro",
        choices=[("computo", "Computadora"), ("movil", "Celular o tablet"), ("otro", "Otro (monitor, impresora...)")],
    )

    def __str__(self):
        return self.nombre


class Equipo(models.Model):
    ESTADO_CHOICES = [
        ("disponible", "Disponible"),
        ("asignado", "Asignado"),
        ("reparacion", "En reparación"),
        ("baja", "De baja"),
    ]

    categoria = models.ForeignKey(CategoriaEquipo, on_delete=models.PROTECT, related_name="equipos")
    marca = models.CharField(max_length=100)
    modelo = models.CharField(max_length=100)
    numero_serie = models.CharField(max_length=100, unique=True, blank=True, null=True)
    numero_inventario = models.CharField(max_length=50, unique=True, blank=True, null=True)
    imei = models.CharField("IMEI", max_length=20, unique=True, blank=True, null=True)

    procesador = models.CharField(max_length=150, blank=True)
    memoria_ram = models.CharField(max_length=50, blank=True)

    disco_tipo = models.CharField(
        max_length=20,
        choices=[("SSD", "SSD"), ("HDD", "HDD"), ("M2", "M.2 NVMe"), ("MIXTO", "Mixto (SSD+HDD)")],
        blank=True,
    )
    disco_capacidad = models.CharField(max_length=50, blank=True)

    sistema_operativo = models.CharField(max_length=100, blank=True)

    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default="disponible")
    ubicacion = models.CharField(max_length=100, blank=True)

    fecha_compra = models.DateField(blank=True, null=True)
    proveedor = models.CharField(max_length=150, blank=True)
    costo = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    garantia_hasta = models.DateField(blank=True, null=True)

    observaciones = models.TextField(blank=True)
    imagen = models.ImageField(upload_to="equipos/", blank=True, null=True)

    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    def __str__(self):
        identificador = self.numero_serie or self.imei or self.numero_inventario or "sin serie"
        return f"{self.marca} {self.modelo} ({identificador})"

    def save(self, *args, **kwargs):
        """Al CREAR un equipo, el servidor le da su número de inventario (si no trae uno escrito a mano).

        Todo ocurre en una sola transacción con el contador bloqueado: dos altas simultáneas no pueden
        recibir el mismo número, y si el guardado falla, el número no se gasta.
        """
        if self.pk is None:
            with transaction.atomic():
                if not self.numero_inventario:
                    self.numero_inventario = ContadorInventario.reservar()
                else:
                    ContadorInventario.registrar_manual(self.numero_inventario)
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)


class Mantenimiento(models.Model):
    equipo = models.ForeignKey(Equipo, on_delete=models.CASCADE, related_name="mantenimientos")
    fecha = models.DateField()
    descripcion = models.TextField()
    solucion = models.TextField(blank=True)
    realizado_por = models.CharField(max_length=150, blank=True)
    costo = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)

    def __str__(self):
        return f"Mantenimiento {self.equipo} - {self.fecha}"


class ContadorInventario(models.Model):
    """Contador del número de inventario (ALX-TI-0001, ALX-TI-0002...).

    Solo sube. Un número de un equipo eliminado NO se vuelve a usar. Hay una sola fila (pk=1) y se bloquea
    con SELECT ... FOR UPDATE mientras se reserva, así que es seguro con altas simultáneas.
    """
    PREFIJO = "ALX-TI-"
    PATRON = re.compile(r"^ALX-TI-(\d+)$", re.IGNORECASE)

    valor = models.PositiveIntegerField(default=0)

    @classmethod
    def formato(cls, n):
        return f"{cls.PREFIJO}{n:04d}"

    @classmethod
    def _bloqueado(cls):
        cls.objects.get_or_create(pk=1)
        return cls.objects.select_for_update().get(pk=1)

    @classmethod
    def reservar(cls):
        """Devuelve el siguiente número y avanza el contador. Debe llamarse dentro de transaction.atomic()."""
        contador = cls._bloqueado()
        n = contador.valor
        while True:
            n += 1
            # por si ya existe a mano uno igual (equipos capturados antes de este sistema)
            if not Equipo.objects.filter(numero_inventario=cls.formato(n)).exists():
                break
        contador.valor = n
        contador.save(update_fields=["valor"])
        return cls.formato(n)

    @classmethod
    def registrar_manual(cls, numero):
        """Si alguien escribe a mano un ALX-TI-#### más alto que el contador, el contador lo alcanza
        (así el automático nunca vuelve a esos números). Debe llamarse dentro de transaction.atomic()."""
        coincide = cls.PATRON.match(numero or "")
        if not coincide:
            return
        contador = cls._bloqueado()
        n = int(coincide.group(1))
        if n > contador.valor:
            contador.valor = n
            contador.save(update_fields=["valor"])

    @classmethod
    def vista_previa(cls):
        """El número que recibiría el siguiente equipo, SIN reservarlo (solo para mostrarlo en el formulario)."""
        contador = cls.objects.filter(pk=1).first()
        n = contador.valor if contador else 0
        while True:
            n += 1
            if not Equipo.objects.filter(numero_inventario=cls.formato(n)).exists():
                return cls.formato(n)


@receiver(post_delete, sender=Equipo)
def borrar_foto_al_eliminar(sender, instance, **kwargs):
    """Al eliminar un equipo se borra también su fotografía del disco."""
    if instance.imagen:
        instance.imagen.delete(save=False)
