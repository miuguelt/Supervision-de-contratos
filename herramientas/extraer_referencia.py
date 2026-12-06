"""Extrae la referencia dorada desde el informe de supervisión real.

Produce dos archivos en ``tests/fixtures``:

* ``informe_referencia.txt``: volcado normalizado del informe real. Es lo que el informe
  generado debe reproducir.
* ``campos_informe_ejemplo.json``: los campos del informe real, leídos del propio documento.

Se ejecuta cuando cambia el informe de referencia:

    python herramientas/extraer_referencia.py
"""

from __future__ import annotations

import json
import os
import re
import sys

import docx

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from app.adaptadores.documento_docx import celdas_unicas  # noqa: E402
from app.adaptadores.serializacion import a_dict  # noqa: E402
from app.adaptadores.volcado_docx import huella, volcar_documento  # noqa: E402
from app.dominio.modelos import (  # noqa: E402
    Amparo,
    AporteSeguridadSocial,
    Campo,
    Clasificacion,
    Firma,
    Garantia,
    InformeSupervision,
    Obligacion,
    RegistroFinanciero,
)
from app.dominio.normalizacion import (  # noqa: E402
    a_decimal,
    a_fecha,
    clave_rotulo,
    colapsar_espacios,
)

ORIGEN = os.path.join(RAIZ, "GCCON-F-031InformedesupervisionUnificadoBySyPDS (1).docx")
DESTINO_VOLCADO = os.path.join(RAIZ, "tests", "fixtures", "informe_referencia.txt")
DESTINO_CAMPOS = os.path.join(RAIZ, "ejemplos", "informe_completo.json")

ATRIBUTO_POR_ROTULO = {
    "CONTRATANTE": "contratante",
    "CONTRATO NRO.": "numero_contrato",
    "FECHA DE SUSCRIPCIÓN": "fecha_suscripcion",
    "OBJETO": "objeto",
    "CONTRATISTA": "contratista",
    "CC O NIT": "documento_contratista",
    "LUGAR DE EJECUCIÓN": "lugar_ejecucion",
    "FECHA DE INICIO": "fecha_inicio",
    "PLAZO INICIAL DEL CONTRATO": "plazo_inicial",
    "VALOR INICIAL DEL CONTRATO": "valor_inicial",
    "PRÓRROGA NRO.": "prorroga",
    "FECHA DE TERMINACIÓN": "fecha_terminacion",
    "ADICIÓN NRO.": "adicion",
    "VALOR ACTUAL DEL CONTRATO": "valor_actual",
    "FORMA DE PAGO": "forma_pago",
    "INFORME DE SUPERVISIÓN NRO.": "numero_informe",
    "PERIODO DEL INFORME": "periodo_informe",
}
ROTULOS_NORMALIZADOS = {clave_rotulo(k): v for k, v in ATRIBUTO_POR_ROTULO.items()}


def _texto(parrafos, inicio: str) -> str:
    for texto in parrafos:
        if texto.startswith(inicio):
            return texto
    return ""


def leer_informe(ruta: str) -> InformeSupervision:
    documento = docx.Document(ruta)
    parrafos = [colapsar_espacios(p.text) for p in documento.paragraphs if p.text.strip()]
    informe = InformeSupervision(clasificacion=Clasificacion.NO_MARCADA)

    titulo = _texto(parrafos, "INFORME DE SUPERVISIÓN")
    if titulo:
        informe.titulo = titulo

    for tabla in documento.tables:
        claves = [clave_rotulo(c.text) for fila in tabla.rows[:2] for c in celdas_unicas(fila)]
        if "CONTRATANTE" in claves:
            _leer_aspectos(tabla, informe)
        elif "ASEGURADORA" in claves:
            informe.garantias = informe.garantias + (_leer_garantia(tabla),)
        elif "OBLIGACIONES" in claves and any("ACTIVIDADES" in c for c in claves):
            informe.obligaciones = _leer_obligaciones(tabla)
        elif any("VALOR FACTURADO" in c for c in claves):
            informe.avance_financiero = _leer_avance(tabla)
        elif len(tabla.columns) == 3 and len(tabla.rows) == 1:
            informe.seguridad_social = _leer_seguridad_social(tabla)
        elif len(tabla.columns) == 2 and len(tabla.rows) == 1:
            informe.firmas = _leer_firmas(tabla)

    informe.obligaciones_siga = tuple(
        texto
        for texto in parrafos
        if texto.startswith(("1. Presentar informe detallado", "* ", "**Nota:"))
    )
    informe.antecedentes_verificados = tuple(
        texto for texto in parrafos if texto.startswith("Certificación de ")
    )
    informe.multas_y_sanciones = _texto(parrafos, "A la fecha de presentación del presente informe, se certifica")
    informe.certificacion = _texto(parrafos, "Con la firma del presente informe")
    informe.observaciones = _texto(parrafos, "El contratista ha cumplido")
    informe.constancia_firma = _texto(parrafos, "Para constancia se firma")
    informe.elaboro = _texto(parrafos, "Elaboró:")
    informe.justificacion_modificacion = "N/A"
    return informe


def _leer_aspectos(tabla, informe: InformeSupervision) -> None:
    for fila in tabla.rows:
        celdas = celdas_unicas(fila)
        if len(celdas) < 2:
            continue
        atributo = ROTULOS_NORMALIZADOS.get(clave_rotulo(celdas[0].text))
        if atributo is None:
            continue
        setattr(informe, atributo, Campo(colapsar_espacios(celdas[1].text)))


def _leer_garantia(tabla) -> Garantia:
    garantia = Garantia(titulo=colapsar_espacios(celdas_unicas(tabla.rows[0])[0].text))
    amparos: list[Amparo] = []
    en_amparos = False
    for fila in tabla.rows[1:]:
        celdas = celdas_unicas(fila)
        clave = clave_rotulo(celdas[0].text)
        if clave == "AMPARO":
            en_amparos = True
            continue
        if not en_amparos:
            valor = colapsar_espacios(celdas[1].text) if len(celdas) > 1 else ""
            if clave == "ASEGURADORA":
                garantia.aseguradora = valor
            elif clave == "NRO. DE POLIZA":
                garantia.numero_poliza = valor
            elif clave.startswith("CERTIFICADO O"):
                garantia.certificado = valor
            elif clave == "FECHA EXPEDICION":
                garantia.fecha_expedicion = a_fecha(valor)
            elif clave == "FECHA APROBACION":
                garantia.fecha_aprobacion = a_fecha(valor)
            continue
        if len(celdas) < 4:
            continue
        amparos.append(
            Amparo(
                nombre=colapsar_espacios(celdas[0].text),
                desde=a_fecha(celdas[1].text),
                hasta=a_fecha(celdas[2].text),
                valor=a_decimal(celdas[3].text),
            )
        )
    garantia.amparos = tuple(amparos)
    return garantia


def _leer_obligaciones(tabla) -> tuple[Obligacion, ...]:
    obligaciones: list[Obligacion] = []
    for indice, fila in enumerate(tabla.rows[1:], start=1):
        celdas = celdas_unicas(fila)
        if len(celdas) < 3:
            continue
        texto = colapsar_espacios(celdas[0].text)
        if not texto:
            continue
        obligaciones.append(
            Obligacion(
                numero=indice,
                texto=texto,
                actividad=colapsar_espacios(celdas[1].text),
                evidencia=colapsar_espacios(celdas[2].text),
            )
        )
    return tuple(obligaciones)


def _leer_avance(tabla) -> tuple[RegistroFinanciero, ...]:
    registros: list[RegistroFinanciero] = []
    for fila in tabla.rows:
        celdas = celdas_unicas(fila)
        if len(celdas) < 6 or clave_rotulo(celdas[0].text) == "FECHA DEL INFORME":
            continue
        registros.append(
            RegistroFinanciero(
                fecha=a_fecha(celdas[0].text),
                numero_factura=colapsar_espacios(celdas[1].text),
                valor_facturado=a_decimal(celdas[2].text),
                valor_ejecutado=a_decimal(celdas[3].text),
                saldo=a_decimal(celdas[4].text),
                porcentaje=a_decimal(celdas[5].text),
            )
        )
    return tuple(registros)


def _leer_seguridad_social(tabla) -> tuple[AporteSeguridadSocial, ...]:
    aportes: list[AporteSeguridadSocial] = []
    for fila in tabla.rows:
        celdas = celdas_unicas(fila)
        if len(celdas) < 3:
            continue
        periodo = re.sub(r"^\s*Periodo reportado:\s*", "", celdas[1].text, flags=re.IGNORECASE)
        planilla = re.sub(r"^\s*Planilla nro\.?\s*", "", celdas[2].text, flags=re.IGNORECASE)
        aportes.append(
            AporteSeguridadSocial(
                conceptos=colapsar_espacios(celdas[0].text),
                periodo=colapsar_espacios(periodo),
                planilla=colapsar_espacios(planilla),
            )
        )
    return tuple(aportes)


def _leer_firmas(tabla) -> tuple[Firma, ...]:
    firmas: list[Firma] = []
    for celda in celdas_unicas(tabla.rows[0]):
        partes = [colapsar_espacios(p) for p in celda.text.split("\n") if p.strip()]
        if not partes:
            continue
        firmas.append(Firma(nombre=partes[0], rol=partes[1] if len(partes) > 1 else ""))
    return tuple(firmas)


def main() -> None:
    os.makedirs(os.path.dirname(DESTINO_VOLCADO), exist_ok=True)
    volcado = volcar_documento(ORIGEN)
    with open(DESTINO_VOLCADO, "w", encoding="utf-8", newline="\n") as archivo:
        archivo.write(volcado)

    informe = leer_informe(ORIGEN)
    with open(DESTINO_CAMPOS, "w", encoding="utf-8", newline="\n") as archivo:
        json.dump(a_dict(informe), archivo, ensure_ascii=False, indent=2)
        archivo.write("\n")

    print(f"Volcado de referencia: {DESTINO_VOLCADO}")
    print(f"Huella SHA-256: {huella(volcado)}")
    print(f"Campos del informe: {DESTINO_CAMPOS}")


if __name__ == "__main__":
    main()
