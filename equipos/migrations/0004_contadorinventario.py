from django.db import migrations, models
import re


def poner_contador_al_maximo(apps, schema_editor):
    """Compatibilidad: si ya hay equipos ALX-TI-####, el contador arranca después del mayor."""
    Equipo = apps.get_model("equipos", "Equipo")
    Contador = apps.get_model("equipos", "ContadorInventario")
    patron = re.compile(r"^ALX-TI-(\d+)$", re.IGNORECASE)
    mayor = 0
    for numero in Equipo.objects.exclude(numero_inventario__isnull=True).values_list("numero_inventario", flat=True):
        c = patron.match(numero or "")
        if c:
            mayor = max(mayor, int(c.group(1)))
    Contador.objects.update_or_create(pk=1, defaults={"valor": mayor})


class Migration(migrations.Migration):

    dependencies = [
        ("equipos", "0003_equipo_imei_alter_equipo_numero_serie"),
    ]

    operations = [
        migrations.CreateModel(
            name="ContadorInventario",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("valor", models.PositiveIntegerField(default=0)),
            ],
        ),
        migrations.RunPython(poner_contador_al_maximo, migrations.RunPython.noop),
    ]
