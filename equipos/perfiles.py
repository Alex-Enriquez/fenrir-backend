"""Tipo de formulario de cada categoría de equipo."""
import re
import unicodedata

PERFILES = [("computo", "Computadora"), ("movil", "Celular o tablet"), ("otro", "Otro (monitor, impresora...)")]

_MOVIL = re.compile(r"\bcel|celular|telefono|tablet|smartphone|movil|ipad|iphone")
_COMPUTO = re.compile(r"laptop|portatil|notebook|netbook|\bpc\b|desktop|escritorio|computadora|computador|\bcpu\b|servidor|workstation|all.?in.?one|mini.?pc|\bnuc\b")


def inferir_perfil(nombre):
    """Adivina el tipo de formulario por el nombre de la categoría («Laptop» -> computo, «Celular» -> movil)."""
    texto = unicodedata.normalize("NFD", str(nombre or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    if _MOVIL.search(texto):
        return "movil"
    if _COMPUTO.search(texto):
        return "computo"
    return "otro"
