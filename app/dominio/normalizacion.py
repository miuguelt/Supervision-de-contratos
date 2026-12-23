"""Normalización de montos, fechas, porcentajes y documentos de identidad.

Todo el expediente llega como texto extraído de PDF, con mezclas de formato: ``$ 196.000``,
``200.500,00$``, ``12.139.050 COP``, ``19/06/2026``, ``6/05/2027 6:00:00 PM``. Este módulo
convierte ese texto a tipos exactos y lo devuelve al formato colombiano cuando toca escribir
el informe. Es dominio puro: no conoce archivos ni red.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

_UNIDADES = (
    "cero",
    "uno",
    "dos",
    "tres",
    "cuatro",
    "cinco",
    "seis",
    "siete",
    "ocho",
    "nueve",
    "diez",
    "once",
    "doce",
    "trece",
    "catorce",
    "quince",
    "dieciséis",
    "diecisiete",
    "dieciocho",
    "diecinueve",
    "veinte",
    "veintiuno",
    "veintidós",
    "veintitrés",
    "veinticuatro",
    "veinticinco",
    "veintiséis",
    "veintisiete",
    "veintiocho",
    "veintinueve",
    "treinta",
    "treinta y uno",
)

_RE_MONTO = re.compile(r"-?\d[\d.,\s]*\d|-?\d")
_RE_FECHA_NUMERICA = re.compile(r"\b(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})\b")
_RE_FECHA_ISO = re.compile(r"\b(\d{4})[-/](\d{2})[-/](\d{2})\b")
_RE_FECHA_LETRAS = re.compile(
    r"\b(\d{1,2})\s+de\s+([a-záéíóúñ]+)\s+(?:del?\s+)?(\d{4})\b", re.IGNORECASE
)
_RE_ESPACIOS = re.compile(r"\s+")
_RE_CONSONANTE_AISLADA = re.compile(
    r"\b([a-záéíóúñ]{3,})\s+([dlnrsz])(?=[,;:\s\)]|$)"
)
_RE_ESPACIO_PUNTUACION = re.compile(r"\s+([,;:])")
_RE_GUION_NUMERICO = re.compile(r"(\d)\s+-\s*(\d)")
_CORTES_PDF_FRECUENTES: tuple[tuple[str, str], ...] = (
    (r"\bmarc\s+o\b", "marco"),
    (r"\bv\s+iolencia\b", "violencia"),
    (r"\bautor\s+idades\b", "autoridades"),
    (r"\bp\s+roceso\b", "proceso"),
    (r"\bp\s+ropuesta\b", "propuesta"),
    (r"\bofert\s+a\b", "oferta"),
    (r"\bconfo\s+rmidad\b", "conformidad"),
    (r"\binstit\s+uto\b", "instituto"),
    (r"\bdocumen\s+to\b", "documento"),
    (r"\bconstit\s+utivo\b", "constitutivo"),
    (r"\bpodr\s+án\b", "podrán"),
    (r"\bejecuc\s+ión\b", "ejecución"),
)
_PATRONES_CORTES_PDF: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(patron, re.IGNORECASE), reemplazo)
    for patron, reemplazo in _CORTES_PDF_FRECUENTES
)


# --------------------------------------------------------------------------------------
# Texto
# --------------------------------------------------------------------------------------


def sin_tildes(texto: str) -> str:
    """Devuelve el texto sin marcas diacríticas, conservando la letra base."""
    descompuesto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


def clave_rotulo(texto: str) -> str:
    """Clave comparable de un rótulo de tabla.

    Quita tildes, pasa a mayúsculas, colapsa espacios y elimina los dos puntos finales.
    Permite emparejar ``FECHA DE SUSCRIPCIÓN`` con ``Fecha de suscripcion :``.
    """
    limpio = sin_tildes(texto or "").upper().replace(" ", " ")
    limpio = limpio.replace(":", " ")
    limpio = _RE_ESPACIOS.sub(" ", limpio).strip()
    return limpio


def colapsar_espacios(texto: str) -> str:
    """Convierte cualquier secuencia de espacios o saltos de línea en un solo espacio."""
    return _RE_ESPACIOS.sub(" ", (texto or "").replace(" ", " ")).strip()


def limpiar_cortes_pdf(texto: str) -> str:
    """Corrige cortes de letras por kerning propios de la extracción de PDF.

    No altera palabras válidas de una letra (``a``, ``e``, ``o``, ``u``, ``y``).
    """
    limpio = colapsar_espacios(texto)
    for patron, reemplazo in _PATRONES_CORTES_PDF:
        limpio = patron.sub(reemplazo, limpio)
    limpio = _RE_CONSONANTE_AISLADA.sub(r"\1\2", limpio)
    limpio = _RE_GUION_NUMERICO.sub(r"\1-\2", limpio)
    limpio = _RE_ESPACIO_PUNTUACION.sub(r"\1", limpio)
    return limpio


# --------------------------------------------------------------------------------------
# Montos
# --------------------------------------------------------------------------------------


def a_decimal(texto: str | int | float | Decimal | None) -> Decimal | None:
    """Convierte a ``Decimal`` un monto escrito en formato colombiano.

    Reconoce el punto como separador de miles y la coma como separador decimal, y tolera
    el símbolo de peso, el sufijo ``COP`` y los espacios intercalados. Devuelve ``None``
    cuando el texto no contiene un número.
    """
    if texto is None or isinstance(texto, bool):
        return None
    if isinstance(texto, Decimal):
        return texto
    if isinstance(texto, (int, float)):
        return Decimal(str(texto))

    coincidencia = _RE_MONTO.search(texto)
    if coincidencia is None:
        return None

    crudo = coincidencia.group(0).replace(" ", "")
    negativo = crudo.startswith("-")
    crudo = crudo.lstrip("-")

    tiene_punto = "." in crudo
    tiene_coma = "," in crudo

    if tiene_punto and tiene_coma:
        # El separador decimal es el que aparece más a la derecha.
        if crudo.rfind(",") > crudo.rfind("."):
            crudo = crudo.replace(".", "").replace(",", ".")
        else:
            crudo = crudo.replace(",", "")
    elif tiene_coma:
        entero, _, decimales = crudo.rpartition(",")
        if len(decimales) in (1, 2) and entero:
            crudo = f"{entero.replace(',', '')}.{decimales}"
        else:
            crudo = crudo.replace(",", "")
    elif tiene_punto:
        entero, _, decimales = crudo.rpartition(".")
        # Tres dígitos a la derecha con parte entera significan separador de miles.
        if len(decimales) == 3 and entero:
            crudo = crudo.replace(".", "")
        elif len(decimales) not in (1, 2):
            crudo = crudo.replace(".", "")

    # La expresion regular garantiza al menos un digito, asi que aqui siempre queda numero.
    crudo = crudo.rstrip(".")
    try:
        valor = Decimal(crudo)
    except InvalidOperation:
        return None
    return -valor if negativo else valor


def formatear_pesos(valor: Decimal | int | float | None) -> str:
    """Escribe un monto en pesos con separador de miles, como lo hace el formato del SENA."""
    if valor is None:
        return ""
    monto = valor if isinstance(valor, Decimal) else Decimal(str(valor))
    negativo = monto < 0
    monto = abs(monto)
    entero = int(monto)
    centavos = (monto - entero).quantize(Decimal("0.01"))
    cuerpo = f"{entero:,}".replace(",", ".")
    if centavos:
        cuerpo = f"{cuerpo},{str(centavos).split('.')[1]}"
    signo = "-" if negativo else ""
    return f"{signo}${cuerpo}"


def formatear_pesos_oo(valor: Decimal | int | float | None) -> str:
    """Escribe un monto en pesos con sufijo ``.oo`` cuando no tiene centavos, estilo SENA."""
    base = formatear_pesos(valor)
    if not base or "," in base:
        return base
    return f"{base}.oo"


_ESPECIALES_LETRAS: dict[int, str] = {
    0: "cero",
    1: "uno",
    2: "dos",
    3: "tres",
    4: "cuatro",
    5: "cinco",
    6: "seis",
    7: "siete",
    8: "ocho",
    9: "nueve",
    10: "diez",
    11: "once",
    12: "doce",
    13: "trece",
    14: "catorce",
    15: "quince",
    16: "dieciséis",
    17: "diecisiete",
    18: "dieciocho",
    19: "diecinueve",
    20: "veinte",
    21: "veintiuno",
    22: "veintidós",
    23: "veintitrés",
    24: "veinticuatro",
    25: "veinticinco",
    26: "veintiséis",
    27: "veintisiete",
    28: "veintiocho",
    29: "veintinueve",
}

_DECENAS_LETRAS: dict[int, str] = {
    3: "treinta",
    4: "cuarenta",
    5: "cincuenta",
    6: "sesenta",
    7: "setenta",
    8: "ochenta",
    9: "noventa",
}

_CENTENAS_LETRAS: dict[int, str] = {
    1: "ciento",
    2: "doscientos",
    3: "trescientos",
    4: "cuatrocientos",
    5: "quinientos",
    6: "seiscientos",
    7: "setecientos",
    8: "ochocientos",
    9: "novecientos",
}


def _grupo_menor_mil(numero: int, apocope_uno: bool = False) -> str:
    if numero == 100:
        return "cien"
    centena, resto = divmod(numero, 100)
    partes: list[str] = []
    if centena:
        partes.append(_CENTENAS_LETRAS[centena])
    if resto:
        if resto == 1 and apocope_uno:
            partes.append("un")
        elif resto == 21 and apocope_uno:
            partes.append("veintiún")
        elif resto in _ESPECIALES_LETRAS:
            partes.append(_ESPECIALES_LETRAS[resto])
        else:
            decena, unidad = divmod(resto, 10)
            if unidad == 0:
                partes.append(_DECENAS_LETRAS[decena])
            else:
                unidad_txt = "un" if (unidad == 1 and apocope_uno) else _ESPECIALES_LETRAS[unidad]
                partes.append(f"{_DECENAS_LETRAS[decena]} y {unidad_txt}")
    return " ".join(partes)


def _seccion_millones(numero: int, apocope_final: bool = False) -> str:
    if numero == 0:
        return "cero"
    millones, resto = divmod(numero, 1_000_000)
    miles, unidades = divmod(resto, 1_000)
    partes: list[str] = []
    if millones:
        if millones == 1:
            partes.append("un millón")
        else:
            partes.append(f"{_seccion_millones(millones, apocope_final=True)} millones")
    if miles:
        if miles == 1:
            partes.append("mil")
        else:
            partes.append(f"{_grupo_menor_mil(miles, apocope_uno=True)} mil")
    if unidades:
        partes.append(_grupo_menor_mil(unidades, apocope_uno=apocope_final))
    return " ".join(partes)


def numero_en_letras(valor: int) -> str:
    """Convierte un entero no negativo a palabras en español de Colombia."""
    if valor < 0:
        return f"menos {numero_en_letras(abs(valor))}"
    return _seccion_millones(valor)


def pesos_en_letras(valor: Decimal | int | None) -> str:
    """Convierte un valor monetario a palabras estilo SENA con capitalización de título."""
    if valor is None:
        return ""
    monto = Decimal(valor) if not isinstance(valor, Decimal) else valor
    negativo = monto < 0
    monto = abs(monto)
    entero = int(monto)
    centavos = int(((monto - entero) * Decimal("100")).quantize(Decimal("1")))
    texto = _seccion_millones(entero, apocope_final=True)
    if entero >= 1_000_000 and entero % 1_000_000 == 0:
        sufijo = "de pesos"
    elif entero == 1:
        sufijo = "peso"
    else:
        sufijo = "pesos"
    frase = f"{texto} {sufijo}"
    if centavos:
        frase = f"{frase} con {numero_en_letras(centavos)} centavos"
    if negativo:
        frase = f"menos {frase}"
    palabras = frase.split()
    minusculas = {"y", "de", "con"}
    return " ".join(
        p if (i > 0 and p in minusculas) else p.capitalize() for i, p in enumerate(palabras)
    )


def a_porcentaje(texto: str | Decimal | None) -> Decimal | None:
    """Lee un porcentaje escrito como ``10,00`` o ``10 %`` y lo devuelve como ``Decimal``."""
    return a_decimal(texto)


def formatear_porcentaje(valor: Decimal | None, decimales: int = 2) -> str:
    """Escribe un porcentaje con coma decimal, como ``51,53%``."""
    if valor is None:
        return ""
    cuantizado = Decimal(valor).quantize(Decimal(10) ** -decimales)
    return f"{cuantizado}".replace(".", ",") + "%"


# --------------------------------------------------------------------------------------
# Fechas
# --------------------------------------------------------------------------------------


def a_fecha(texto: str | date | datetime | None) -> date | None:
    """Convierte a ``date`` una fecha escrita en cualquiera de los formatos del expediente.

    Admite ``19/06/2026``, ``2026-06-19``, ``19 de junio de 2026`` y las marcas de tiempo de
    SECOP II del tipo ``6/05/2027 6:00:00 PM``. Devuelve ``None`` si no hay fecha válida.
    """
    if texto is None:
        return None
    if isinstance(texto, datetime):
        return texto.date()
    if isinstance(texto, date):
        return texto

    cadena = colapsar_espacios(texto)

    iso = _RE_FECHA_ISO.search(cadena)
    if iso:
        return _construir(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))

    letras = _RE_FECHA_LETRAS.search(cadena)
    if letras:
        nombre = sin_tildes(letras.group(2)).lower()
        for indice, mes in enumerate(MESES, start=1):
            if sin_tildes(mes) == nombre:
                return _construir(int(letras.group(3)), indice, int(letras.group(1)))

    numerica = _RE_FECHA_NUMERICA.search(cadena)
    if numerica:
        return _construir(int(numerica.group(3)), int(numerica.group(2)), int(numerica.group(1)))

    return None


def _construir(anio: int, mes: int, dia: int) -> date | None:
    try:
        return date(anio, mes, dia)
    except ValueError:
        return None


def formatear_fecha(valor: date | None) -> str:
    """Escribe la fecha como ``dd/mm/aaaa``, el formato que usa el GCCON-F-031."""
    if valor is None:
        return ""
    return f"{valor.day:02d}/{valor.month:02d}/{valor.year}"


def fecha_en_palabras(valor: date | None) -> str:
    """Escribe la fecha en letras, como la constancia de firma del formato.

    Devuelve, por ejemplo, ``treinta (30) días del mes de julio de 2026``.
    """
    if valor is None:
        return ""
    dia = _UNIDADES[valor.day] if valor.day < len(_UNIDADES) else str(valor.day)
    plural = "día" if valor.day == 1 else "días"
    return f"{dia} ({valor.day}) {plural} del mes de {MESES[valor.month - 1]} de {valor.year}"


def periodo_en_texto(desde: date | None, hasta: date | None) -> str:
    """Escribe el periodo del informe como lo exige el formato."""
    if desde is None or hasta is None:
        return ""
    return f"Desde el {formatear_fecha(desde)} al {formatear_fecha(hasta)}"


def meses_entre(desde: date, hasta: date) -> int:
    """Meses completos transcurridos entre dos fechas."""
    meses = (hasta.year - desde.year) * 12 + (hasta.month - desde.month)
    if hasta.day < desde.day:
        meses -= 1
    return max(meses, 0)


# --------------------------------------------------------------------------------------
# Documentos de identidad
# --------------------------------------------------------------------------------------


_PESOS_NIT = (3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71)


def solo_digitos(texto: str | None) -> str:
    """Conserva únicamente los dígitos del texto."""
    return re.sub(r"\D", "", texto or "")


def digito_verificacion_nit(nit: str) -> int | None:
    """Calcula el dígito de verificación de un NIT según la fórmula de la DIAN."""
    base = solo_digitos(nit)
    if not base or len(base) > len(_PESOS_NIT):
        return None
    total = sum(int(d) * p for d, p in zip(reversed(base), _PESOS_NIT))
    residuo = total % 11
    if residuo in (0, 1):
        return residuo
    return 11 - residuo


def nit_coherente(nit_con_digito: str) -> bool:
    """Verifica un NIT escrito como ``901498034-6``.

    Devuelve ``False`` cuando el texto no trae dígito de verificación, porque en ese caso no
    hay nada que comprobar y afirmar lo contrario sería inventar una validación.
    """
    texto = colapsar_espacios(nit_con_digito).replace(" ", "")
    if "-" not in texto:
        return False
    cuerpo, _, digito = texto.rpartition("-")
    cuerpo_digitos = solo_digitos(cuerpo)
    digito_digitos = solo_digitos(digito)
    if not cuerpo_digitos or len(digito_digitos) != 1:
        return False
    esperado = digito_verificacion_nit(cuerpo_digitos)
    return esperado is not None and esperado == int(digito_digitos)
