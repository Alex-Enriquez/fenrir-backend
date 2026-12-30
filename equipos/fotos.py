"""Fotografías de los equipos: validación y optimización."""
import io
import secrets

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 10 * 1024 * 1024        # lo que se acepta subir
MAX_PIXELES = 40_000_000            # contra imágenes «bomba»
LADO_MAX = 1200                     # tamaño guardado
FORMATOS = {"JPEG", "PNG", "WEBP"}


class FotoInvalida(Exception):
    pass


def procesar_foto(archivo, equipo_id):
    """Devuelve (nombre, ContentFile) con la foto endereza, reducida y en JPG optimizado. Lanza FotoInvalida con un mensaje claro."""
    if archivo.size > MAX_BYTES:
        raise FotoInvalida("La foto pesa más de 10 MB. Elige una más pequeña.")
    try:
        imagen = Image.open(archivo)
        formato = imagen.format
        if formato not in FORMATOS:
            raise FotoInvalida("Solo se aceptan fotos JPG, PNG o WEBP.")
        if imagen.width * imagen.height > MAX_PIXELES:
            raise FotoInvalida("La imagen es demasiado grande (más de 40 megapíxeles).")
        imagen.load()
    except FotoInvalida:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise FotoInvalida("El archivo no es una imagen válida.")

    imagen = ImageOps.exif_transpose(imagen)      # fotos de celular: respeta la orientación
    if imagen.mode in ("RGBA", "LA", "P"):
        imagen = imagen.convert("RGBA")
        fondo = Image.new("RGB", imagen.size, (255, 255, 255))
        fondo.paste(imagen, mask=imagen.split()[-1])
        imagen = fondo
    else:
        imagen = imagen.convert("RGB")
    imagen.thumbnail((LADO_MAX, LADO_MAX))

    salida = io.BytesIO()
    imagen.save(salida, "JPEG", quality=82, optimize=True)   # no se conservan metadatos (ubicación GPS, etc.)
    return f"equipos/{equipo_id}_{secrets.token_hex(6)}.jpg", ContentFile(salida.getvalue())
