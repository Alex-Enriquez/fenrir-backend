from django.db import migrations, models

from equipos.perfiles import inferir_perfil


def deducir_perfiles(apps, schema_editor):
    """Las categorías que ya existen reciben su tipo de formulario según el nombre (se puede cambiar en Catálogos)."""
    Categoria = apps.get_model("equipos", "CategoriaEquipo")
    for c in Categoria.objects.all():
        c.perfil = inferir_perfil(c.nombre)
        c.save(update_fields=["perfil"])


class Migration(migrations.Migration):

    dependencies = [
        ("equipos", "0004_contadorinventario"),
    ]

    operations = [
        migrations.AddField(
            model_name="categoriaequipo",
            name="perfil",
            field=models.CharField(
                choices=[("computo", "Computadora"), ("movil", "Celular o tablet"), ("otro", "Otro (monitor, impresora...)")],
                default="otro", max_length=10, verbose_name="tipo de formulario",
            ),
        ),
        migrations.RunPython(deducir_perfiles, migrations.RunPython.noop),
    ]
