"""Firmas dibujadas de las responsivas: validación de la imagen, huella del documento y datos de evidencia.

Importante: una firma dibujada en pantalla es una constancia de conformidad capturada en el sistema; por sí sola
no equivale a una firma electrónica avanzada o certificada.
"""
import base64
import binascii
import hashlib
import io
import json

from PIL import Image, UnidentifiedImageError

MAX_BYTES = 400 * 1024          # lo que se acepta recibir
LADO_MAX = 900                  # se reduce a este ancho máximo al guardar
TINTA_MINIMA = 150              # píxeles «con tinta» mínimos para considerar que sí se firmó


class FirmaInvalida(Exception):
    pass


def huella_documento(responsiva):
    """SHA-256 del contenido de la responsiva (y de sus equipos) tal como se imprime. Si algo cambia, la huella cambia."""
    items = sorted(
        (
            {
                "equipo": i.equipo_id, "marca": i.equipo.marca, "modelo": i.equipo.modelo,
                "serie": i.equipo.numero_serie, "inventario": i.equipo.numero_inventario or "", "cantidad": i.cantidad,
            }
            for i in responsiva.items.select_related("equipo")
        ),
        key=lambda d: d["equipo"],
    )
    contenido = {
        "folio": responsiva.folio, "empleado": responsiva.empleado_id, "empleado_nombre": responsiva.empleado.nombre_completo,
        "fecha": responsiva.fecha.isoformat(), "quien_entrega": responsiva.quien_entrega,
        "observaciones": responsiva.observaciones, "items": items,
    }
    return hashlib.sha256(json.dumps(contenido, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def procesar_imagen(data_url):
    """Valida la firma recibida (PNG en base64) y devuelve (png_base64, huella). Lanza FirmaInvalida con un mensaje claro."""
    if not isinstance(data_url, str) or not data_url:
        raise FirmaInvalida("No se recibió la firma.")
    cuerpo = data_url.split(",", 1)[1] if data_url.startswith("data:") and "," in data_url else data_url
    if len(cuerpo) > MAX_BYTES * 4 // 3 + 8:
        raise FirmaInvalida("La firma es demasiado pesada.")
    try:
        crudo = base64.b64decode(cuerpo, validate=True)
    except (binascii.Error, ValueError):
        raise FirmaInvalida("La firma no tiene un formato válido.")
    try:
        imagen = Image.open(io.BytesIO(crudo))
        if imagen.format != "PNG":
            raise FirmaInvalida("La firma debe ser una imagen PNG.")
        imagen.load()
    except FirmaInvalida:
        raise
    except (UnidentifiedImageError, OSError, ValueError):
        raise FirmaInvalida("La firma no es una imagen válida.")
    if not (80 <= imagen.width <= 4000 and 40 <= imagen.height <= 4000):
        raise FirmaInvalida("La firma tiene un tamaño no válido.")

    rgba = imagen.convert("RGBA")                      # se pone sobre fondo blanco (el PDF imprime sobre blanco)
    fondo = Image.new("RGB", rgba.size, (255, 255, 255))
    fondo.paste(rgba, mask=rgba.split()[-1])
    gris = fondo.convert("L")
    tinta = sum(gris.histogram()[:200])
    if tinta < TINTA_MINIMA:
        raise FirmaInvalida("La firma está en blanco o es demasiado pequeña. Dibújala de nuevo.")
    if fondo.width > LADO_MAX:
        fondo = fondo.resize((LADO_MAX, round(fondo.height * LADO_MAX / fondo.width)), Image.LANCZOS)

    salida = io.BytesIO()
    fondo.save(salida, "PNG", optimize=True)           # se vuelve a codificar: no se guarda nada más que los píxeles
    png = salida.getvalue()
    return base64.b64encode(png).decode(), hashlib.sha256(png).hexdigest()


def nombre_de(usuario):
    perfil = getattr(usuario, "perfil", None)
    return ((perfil.nombre_completo if perfil and perfil.nombre_completo else usuario.username) or "")[:150]


def ip_de(request):
    reenviada = request.META.get("HTTP_X_FORWARDED_FOR", "")
    candidata = (reenviada.split(",")[0].strip() if reenviada else request.META.get("REMOTE_ADDR", "")) or None
    return candidata   # dato informativo (puede no ser confiable): la validez no depende de él
