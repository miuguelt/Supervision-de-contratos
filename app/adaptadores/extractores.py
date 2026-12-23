"""Adaptadores de extracción de documentos.

El texto se saca con ``pypdf``, que es rápido, y las tablas con ``pdfplumber``, que es más
lento pero reconstruye la retícula. La detección de tablas solo se pide para los documentos
que la necesitan, como el estudio de mercado o la exportación del SECOP II.

Ninguna función de este módulo lanza excepciones hacia arriba por un archivo defectuoso:
devuelve el documento con el campo ``error`` diligenciado, porque un PDF dañado es un dato
del expediente y no una falla del programa.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
import hashlib
from importlib.metadata import PackageNotFoundError, version
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
from typing import TYPE_CHECKING, Any, Protocol
import xml.etree.ElementTree as ET

from app.adaptadores.memoria_ocr import guardar_texto, recordar_texto
from app.puertos.extraccion import DocumentoLeido, Fila, Tabla

if TYPE_CHECKING:
    from app.dominio.modelos import ItemModificacion

ESCALA_OCR_PDF = 2.8
_TIEMPO_MAX_OCR_SEGUNDOS = 60
_BLOQUEO_PDFIUM = threading.Lock()
_BLOQUEO_RAPIDOCR = threading.Lock()
# RapidOCR guarda estado de cada imagen en la instancia: dos hilos a la vez lo mezclarían.
_BLOQUEO_RECONOCIMIENTO = threading.Lock()
_INSTANCIA_RAPIDOCR: Any | None = None
_RAPIDOCR_INTENTADO = False

_SCRIPT_OCR_WINDOWS = """
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
if ($null -eq $asTaskGeneric) { exit 2 }

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    $es = $langs | Where-Object { $_.LanguageTag -like 'es*' } | Select-Object -First 1
    if ($null -ne $es) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($es)
    } elseif ($langs.Count -gt 0) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0])
    }
}
if ($null -eq $engine) { exit 3 }

$salida = @()
foreach ($path in $args) {
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $lines = @($res.Lines | ForEach-Object { $_.Text })
            $salida += ($lines -join "`n")
        } finally {
            $stream.Dispose()
        }
    } catch {
        $salida += ''
    }
}
ConvertTo-Json -InputObject @($salida) -Compress
""".strip()


class MotorOcr(Protocol):
    """Puerto interno para desacoplar el motor OCR de los extractores."""

    def reconocer(self, imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
        """Devuelve un texto por cada imagen PNG recibida, sin lanzar excepciones."""
        ...


def reconocer_imagenes_windows(imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
    """Ejecuta reconocimiento óptico nativo de Windows (Windows.Media.Ocr) sobre PNGs.

    Si el sistema operativo no es Windows, no hay PowerShell o el motor OCR falla, degrada
    devolviendo cadenas vacías sin propagar excepciones.
    """
    total = len(imagenes_png)
    if total == 0:
        return ()
    vacio = ("",) * total
    if os.name != "nt":
        return vacio
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        return vacio

    try:
        with tempfile.TemporaryDirectory(prefix="cgao_ocr_") as carpeta:
            rutas_png: list[str] = []
            for indice, contenido in enumerate(imagenes_png):
                ruta_png = os.path.join(carpeta, f"pag_{indice:03d}.png")
                with open(ruta_png, "wb") as archivo:
                    archivo.write(contenido)
                rutas_png.append(ruta_png)

            ruta_script = os.path.join(carpeta, "ocr.ps1")
            with open(ruta_script, "w", encoding="utf-8-sig") as archivo_ps:
                archivo_ps.write(_SCRIPT_OCR_WINDOWS)

            resultado = subprocess.run(
                [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ruta_script, *rutas_png],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIEMPO_MAX_OCR_SEGUNDOS,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
    except (OSError, subprocess.SubprocessError):
        return vacio

    if resultado.returncode != 0 or not resultado.stdout.strip():
        return vacio

    try:
        datos = json.loads(resultado.stdout.strip())
    except json.JSONDecodeError:
        return vacio

    if isinstance(datos, str):
        textos = [datos]
    elif isinstance(datos, list):
        textos = [str(item) if item is not None else "" for item in datos]
    else:
        return vacio

    if len(textos) < total:
        textos.extend([""] * (total - len(textos)))
    return tuple(textos[:total])


class MotorOcrWindows:
    """Adaptador predeterminado de OCR nativo usando Windows.Media.Ocr."""

    nombre_motor: str = "windows_ocr"

    def reconocer(self, imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
        textos = [recordar_texto(self.nombre_motor, imagen) or "" for imagen in imagenes_png]
        pendientes = [i for i, texto in enumerate(textos) if not texto]
        nuevos = reconocer_imagenes_windows([imagenes_png[i] for i in pendientes])
        for i, texto in zip(pendientes, nuevos):
            textos[i] = texto
            # Un vacío puede ser una falla pasajera del sistema: no se recuerda.
            if texto:
                guardar_texto(self.nombre_motor, imagenes_png[i], texto)
        return tuple(textos)


def _obtener_rapidocr() -> Any | None:
    """Inicializa una instancia compartida de RapidOCR de forma perezosa y segura."""
    global _INSTANCIA_RAPIDOCR, _RAPIDOCR_INTENTADO
    if _INSTANCIA_RAPIDOCR is not None:
        return _INSTANCIA_RAPIDOCR
    with _BLOQUEO_RAPIDOCR:
        if _INSTANCIA_RAPIDOCR is not None:
            return _INSTANCIA_RAPIDOCR
        if _RAPIDOCR_INTENTADO:
            return None
        _RAPIDOCR_INTENTADO = True
        try:
            from rapidocr_onnxruntime import RapidOCR

            _INSTANCIA_RAPIDOCR = RapidOCR(
                use_cls=False,
                intra_op_num_threads=4,
                inter_op_num_threads=1,
            )
        except Exception:
            _INSTANCIA_RAPIDOCR = None
        return _INSTANCIA_RAPIDOCR


def _reconstruir_lineas_rapidocr(detecciones: Sequence[Any] | None) -> str:
    """Agrupa cajas OCR por renglón visual y separa columnas anchas con `` | ``."""
    if not detecciones:
        return ""
    cajas: list[tuple[float, float, float, float, str]] = []
    alturas: list[float] = []
    for item in detecciones:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        bbox, texto = item[0], str(item[1] or "").strip()
        if not texto or not bbox:
            continue
        try:
            xs = [float(pt[0]) for pt in bbox]
            ys = [float(pt[1]) for pt in bbox]
        except (TypeError, ValueError, IndexError):
            continue
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        alto = max(4.0, y_max - y_min)
        alturas.append(alto)
        cajas.append((x_min, x_max, (y_min + y_max) / 2.0, alto, texto))

    if not cajas:
        return ""

    alturas_ord = sorted(alturas)
    altura_ref = max(10.0, alturas_ord[len(alturas_ord) // 2])
    tolerancia_y = max(8.0, 0.6 * altura_ref)
    hueco_columna = max(12.0, 0.8 * altura_ref)

    cajas.sort(key=lambda c: (c[2], c[0]))
    renglones: list[list[tuple[float, float, float, float, str]]] = []
    centros_y: list[float] = []
    for caja in cajas:
        if not renglones or abs(caja[2] - centros_y[-1]) > tolerancia_y:
            renglones.append([caja])
            centros_y.append(caja[2])
        else:
            renglones[-1].append(caja)
            centros_y[-1] = sum(c[2] for c in renglones[-1]) / len(renglones[-1])

    lineas: list[str] = []
    for renglon in renglones:
        renglon.sort(key=lambda c: c[0])
        partes: list[str] = [renglon[0][4]]
        x_prev = renglon[0][1]
        for x_min, x_max, _, _, texto in renglon[1:]:
            separador = " | " if (x_min - x_prev) > hueco_columna else " "
            partes.append(separador + texto)
            x_prev = max(x_prev, x_max)
        lineas.append("".join(partes))
    return "\n".join(lineas)


def _version_rapidocr() -> str:
    try:
        return version("rapidocr-onnxruntime")
    except PackageNotFoundError:
        return "desconocida"


class MotorOcrRapid:
    """Motor OCR neuronal offline basado en RapidOCR (ONNX Runtime)."""

    nombre_motor: str = "rapidocr"

    def __init__(self, suavizar_puntos: bool = False) -> None:
        self._suavizar_puntos = suavizar_puntos

    def reconocer(self, imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
        total = len(imagenes_png)
        if total == 0:
            return ()
        motor = _obtener_rapidocr()
        if motor is None:
            return ("",) * total
        try:
            from PIL import Image, ImageFilter
        except ImportError:
            return ("",) * total

        clave = f"{self.nombre_motor}-{_version_rapidocr()}-suavizar={self._suavizar_puntos}"

        def leer(contenido: bytes) -> str:
            # Dentro del candado se mira la memoria otra vez: otro hilo pudo leer esta página.
            with _BLOQUEO_RECONOCIMIENTO:
                guardado = recordar_texto(clave, contenido)
                if guardado is not None:
                    return guardado
                with Image.open(io.BytesIO(contenido)) as img:
                    if self._suavizar_puntos:
                        # Elimina el punto interior de ceros punteados (p. ej. 2.063.638,60 vs 2.863.638,60).
                        procesada = img.convert("L").filter(ImageFilter.MedianFilter(size=3))
                    else:
                        procesada = img.convert("RGB")
                    detecciones, _ = motor(procesada)
                texto = _reconstruir_lineas_rapidocr(detecciones)
                guardar_texto(clave, contenido, texto)
                return texto

        textos: list[str] = []
        for contenido in imagenes_png:
            guardado = recordar_texto(clave, contenido)
            if guardado is not None:
                textos.append(guardado)
                continue
            try:
                textos.append(leer(contenido))
            except Exception:
                textos.append("")
        return tuple(textos)


class MotorOcrCompuesto:
    """Ejecuta un motor principal y recurre al secundario solo en páginas vacías."""

    nombre_motor: str = "compuesto"

    def __init__(self, motores: Sequence[MotorOcr] | None = None) -> None:
        self._motores: tuple[MotorOcr, ...] = (
            tuple(motores)
            if motores is not None
            else (MotorOcrRapid(), MotorOcrWindows())
        )
        self.ultimo_motor_usado: str = ""

    def reconocer(self, imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
        total = len(imagenes_png)
        if total == 0:
            self.ultimo_motor_usado = ""
            return ()
        salida = [""] * total
        usados: list[str] = []
        pendientes = list(range(total))
        for motor in self._motores:
            if not pendientes:
                break
            sub_imgs = [imagenes_png[i] for i in pendientes]
            resultados = _reconocer_seguro(motor, sub_imgs)
            aporto = False
            nuevos_pendientes: list[int] = []
            for idx_orig, texto in zip(pendientes, resultados):
                limpio = (texto or "").strip()
                if limpio:
                    salida[idx_orig] = limpio
                    aporto = True
                else:
                    nuevos_pendientes.append(idx_orig)
            if aporto:
                nombre = getattr(motor, "nombre_motor", type(motor).__name__.lower())
                if nombre not in usados:
                    usados.append(nombre)
            pendientes = nuevos_pendientes
        self.ultimo_motor_usado = "+".join(usados)
        return tuple(salida)


def decodificar_qr_imagenes(imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
    """Decodifica códigos QR o de barras presentes en imágenes PNG sin lanzar excepciones."""
    if not imagenes_png:
        return ()
    try:
        import zxingcpp
        from PIL import Image
    except ImportError:
        return ()

    encontrados: list[str] = []
    vistos: set[str] = set()
    for contenido in imagenes_png:
        try:
            with Image.open(io.BytesIO(contenido)) as img:
                for codigo in zxingcpp.read_barcodes(img):
                    texto = (getattr(codigo, "text", "") or "").strip()
                    if texto and texto not in vistos:
                        vistos.add(texto)
                        encontrados.append(texto)
        except Exception:
            continue
    return tuple(encontrados)


def _detectar_angulo_inclinacion_cv2(gris: Any) -> float:
    """Estima el ángulo de corrección horizontal en [-8°, +8°] por perfil de proyección."""
    import cv2
    import numpy as np

    alto, ancho = gris.shape[:2]
    if min(alto, ancho) < 40:
        return 0.0
    escala = min(1.0, 700.0 / max(alto, ancho))
    reducida = cv2.resize(
        gris,
        (max(1, int(round(ancho * escala))), max(1, int(round(alto * escala)))),
    )
    _, bin_inv = cv2.threshold(
        reducida, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
    )
    s_alto, s_ancho = bin_inv.shape[:2]
    centro = (s_ancho / 2.0, s_alto / 2.0)
    mejor_ang = 0.0
    mejor_puntaje = -1.0
    for angulo in np.arange(-8.0, 8.25, 0.5):
        matriz = cv2.getRotationMatrix2D(centro, float(angulo), 1.0)
        rotada = cv2.warpAffine(
            bin_inv, matriz, (s_ancho, s_alto), flags=cv2.INTER_NEAREST, borderValue=0
        )
        perfil = rotada.sum(axis=1, dtype=np.float64)
        puntaje = float(np.sum((perfil[1:] - perfil[:-1]) ** 2))
        if puntaje > mejor_puntaje:
            mejor_puntaje = puntaje
            mejor_ang = float(angulo)
    return mejor_ang


def preprocesar_imagen_poliza_cv2(
    contenido_png: bytes,
    *,
    corregir_inclinacion: bool = True,
    modo: str = "clahe",
) -> bytes:
    """Preprocesa localmente una carátula con OpenCV (deskew, CLAHE y umbral adaptativo)."""
    if not contenido_png:
        return contenido_png
    try:
        import cv2
        import numpy as np
    except ImportError:
        return contenido_png

    try:
        arreglo = np.frombuffer(contenido_png, np.uint8)
        gris = cv2.imdecode(arreglo, cv2.IMREAD_GRAYSCALE)
        if gris is None or min(gris.shape[:2]) < 20:
            return contenido_png

        if corregir_inclinacion:
            angulo = _detectar_angulo_inclinacion_cv2(gris)
            if 0.4 <= abs(angulo) <= 12.0:
                alto, ancho = gris.shape[:2]
                matriz = cv2.getRotationMatrix2D((ancho / 2.0, alto / 2.0), angulo, 1.0)
                gris = cv2.warpAffine(
                    gris,
                    matriz,
                    (ancho, alto),
                    flags=cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE,
                )

        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(gris)
        if modo == "adaptativo":
            suave = cv2.medianBlur(clahe, 3)
            procesada = cv2.adaptiveThreshold(
                suave,
                255,
                cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                cv2.THRESH_BINARY,
                31,
                11,
            )
        else:
            procesada = clahe

        ok, codificado = cv2.imencode(".png", procesada)
        return codificado.tobytes() if ok else contenido_png
    except Exception:
        return contenido_png


def decodificar_qr_multiescala(imagenes_png: Sequence[bytes]) -> tuple[str, ...]:
    """Busca códigos QR en imagen completa, cuadrantes ampliados y contraste mejorado."""
    directos = decodificar_qr_imagenes(imagenes_png)
    if any(u.lower().startswith(("http://", "https://")) for u in directos):
        return directos
    if not imagenes_png:
        return ()

    try:
        import cv2
        import numpy as np
    except ImportError:
        return directos

    encontrados = list(directos)
    vistos = set(directos)

    def _agregar_desde(lote: Sequence[bytes]) -> bool:
        hallados = decodificar_qr_imagenes(lote)
        for item in hallados:
            if item not in vistos:
                vistos.add(item)
                encontrados.append(item)
        return any(u.lower().startswith(("http://", "https://")) for u in encontrados)

    for contenido in imagenes_png[:2]:
        try:
            gris = cv2.imdecode(np.frombuffer(contenido, np.uint8), cv2.IMREAD_GRAYSCALE)
        except Exception:
            continue
        if gris is None or min(gris.shape[:2]) < 40:
            continue
        alto, ancho = gris.shape[:2]
        recortes = (
            gris[0 : int(alto * 0.58), 0 : int(ancho * 0.58)],
            gris[0 : int(alto * 0.58), int(ancho * 0.42) : ancho],
            gris[int(alto * 0.42) : alto, 0 : int(ancho * 0.58)],
            gris[int(alto * 0.42) : alto, int(ancho * 0.42) : ancho],
        )
        candidatos_png: list[bytes] = []
        for recorte in recortes:
            ampliado = cv2.resize(
                recorte, None, fx=1.8, fy=1.8, interpolation=cv2.INTER_CUBIC
            )
            _, otsu = cv2.threshold(ampliado, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            for mat in (ampliado, otsu):
                ok, buf = cv2.imencode(".png", mat)
                if ok:
                    candidatos_png.append(buf.tobytes())
        if _agregar_desde(candidatos_png):
            return tuple(encontrados)

        rotaciones_png: list[bytes] = []
        for codigo_rot in (
            cv2.ROTATE_90_CLOCKWISE,
            cv2.ROTATE_180,
            cv2.ROTATE_90_COUNTERCLOCKWISE,
        ):
            ok, buf = cv2.imencode(".png", cv2.rotate(gris, codigo_rot))
            if ok:
                rotaciones_png.append(buf.tobytes())
        if _agregar_desde(rotaciones_png):
            return tuple(encontrados)

    return tuple(encontrados)


def _recortar_regiones_poliza_cv2(contenido_png: bytes) -> tuple[bytes, ...]:
    """Recorta regiones críticas de la carátula (cabecera, código de seguridad y amparos)."""
    if not contenido_png:
        return ()
    try:
        import cv2
        import numpy as np
    except ImportError:
        return ()

    try:
        arreglo = np.frombuffer(contenido_png, np.uint8)
        color = cv2.imdecode(arreglo, cv2.IMREAD_COLOR)
        if color is None:
            return ()
        alto, ancho = color.shape[:2]
        if min(alto, ancho) < 80:
            return ()
        regiones = (
            color[0 : int(alto * 0.34), 0:ancho],
            color[int(alto * 0.05) : int(alto * 0.22), int(ancho * 0.15) : int(ancho * 0.78)],
            color[int(alto * 0.34) : int(alto * 0.68), 0:ancho],
        )
        recortes: list[bytes] = []
        for region in regiones:
            if min(region.shape[:2]) < 20:
                continue
            ok, buf = cv2.imencode(".png", region)
            if ok:
                recortes.append(buf.tobytes())
        return tuple(recortes)
    except Exception:
        return ()


def reforzar_lectura_poliza_local(
    ruta: str,
    paginas: Sequence[int] = (1, 2),
) -> dict[str, Any]:
    """Ejecuta una segunda pasada 100 % local (OpenCV + recortes ROI 4x + RapidOCR + Windows OCR + QR)."""
    imagenes: tuple[bytes, ...] = ()
    imagenes_roi: tuple[bytes, ...] = ()
    ruta_lower = (ruta or "").lower()
    if ruta_lower.endswith(".pdf"):
        imagenes = _renderizar_paginas_pdf_png(ruta, paginas, escala=3.6)
        primera_4x = _renderizar_paginas_pdf_png(ruta, (paginas[0],) if paginas else (1,), escala=4.0)
        if primera_4x:
            imagenes_roi = _recortar_regiones_poliza_cv2(primera_4x[0])
    elif ruta_lower.endswith((".png", ".jpg", ".jpeg")):
        try:
            imagenes = (_renderizar_imagen_ocr_png(ruta),)
            imagenes_roi = _recortar_regiones_poliza_cv2(imagenes[0])
        except Exception:
            imagenes = ()

    if not imagenes:
        return {"variantes": [], "urls_qr": ()}

    urls_qr = decodificar_qr_multiescala(imagenes)
    imgs_clahe = tuple(
        preprocesar_imagen_poliza_cv2(img, corregir_inclinacion=True, modo="clahe")
        for img in imagenes
    )
    imgs_adapt = tuple(
        preprocesar_imagen_poliza_cv2(img, corregir_inclinacion=True, modo="adaptativo")
        for img in imagenes
    )

    motores: list[tuple[str, MotorOcr, tuple[bytes, ...]]] = []
    if imagenes_roi:
        motores.append(("opencv_roi_4x_rapidocr", MotorOcrRapid(suavizar_puntos=False), imagenes_roi))
    motores.extend(
        (
            ("opencv_clahe_rapidocr", MotorOcrRapid(suavizar_puntos=False), imgs_clahe),
            ("opencv_clahe_suavizado_rapidocr", MotorOcrRapid(suavizar_puntos=True), imgs_clahe),
            ("opencv_adaptativo_rapidocr", MotorOcrRapid(suavizar_puntos=False), imgs_adapt),
            ("opencv_clahe_windows_ocr", MotorOcrWindows(), imgs_clahe),
        )
    )
    variantes: list[tuple[str, str]] = []
    for nombre_var, motor, lote in motores:
        textos = _reconocer_seguro(motor, lote)
        unido = "\n".join(t.strip() for t in textos if (t or "").strip())
        if unido:
            variantes.append((nombre_var, unido))

    return {"variantes": variantes, "urls_qr": urls_qr}


def _reconocer_seguro(
    motor: MotorOcr, imagenes_png: Sequence[bytes]
) -> tuple[str, ...]:
    if not imagenes_png:
        return ()
    try:
        textos = tuple(motor.reconocer(imagenes_png))
    except Exception:
        return ("",) * len(imagenes_png)
    if len(textos) < len(imagenes_png):
        return textos + ("",) * (len(imagenes_png) - len(textos))
    return textos[: len(imagenes_png)]


def _nombre(ruta: str) -> str:
    return os.path.basename(ruta)


def _normalizar_filas(filas: list[list[str | None]]) -> tuple[Fila, ...]:
    limpias: list[Fila] = []
    for fila in filas:
        celdas = tuple((celda or "").replace("\n", " ").strip() for celda in fila)
        if any(celdas):
            limpias.append(celdas)
    return tuple(limpias)


class ExtractorPdf:
    """Lee documentos PDF con capa de texto y aplica OCR en páginas escaneadas."""

    extensiones = (".pdf",)

    def __init__(
        self,
        motor_ocr: MotorOcr | None = None,
        escala_ocr: float = ESCALA_OCR_PDF,
    ) -> None:
        self._motor_ocr: MotorOcr = motor_ocr or MotorOcrCompuesto()
        self._escala_ocr = escala_ocr

    def admite(self, ruta: str) -> bool:
        return ruta.lower().endswith(self.extensiones)

    def leer(self, ruta: str, con_tablas: bool = True) -> DocumentoLeido:
        documento = DocumentoLeido(nombre=_nombre(ruta), ruta=ruta)
        try:
            from pypdf import PdfReader

            lector = PdfReader(ruta)
            paginas = [(pagina.extract_text() or "") for pagina in lector.pages]
        except Exception as error:  # pragma: no cover - depende del archivo cargado
            documento.error = f"No se pudo leer el PDF: {error}"
            return documento

        indices_sin_texto = [i for i, texto in enumerate(paginas) if not texto.strip()]
        if indices_sin_texto:
            paginas_imagen = ",".join(str(i + 1) for i in indices_sin_texto)
            documento.metadatos["paginas_en_imagen"] = paginas_imagen
            documento.metadatos["paginas_sin_texto"] = paginas_imagen
            paginas_ocr, urls_qr = self._aplicar_ocr_paginas(
                ruta, paginas, indices_sin_texto
            )
            if urls_qr:
                documento.metadatos["urls_qr"] = "\n".join(urls_qr)
            if paginas_ocr:
                documento.metadatos["paginas_ocr"] = ",".join(str(p) for p in paginas_ocr)
                documento.metadatos["ocr_aplicado"] = "true"
                motor_usado = getattr(self._motor_ocr, "ultimo_motor_usado", "") or getattr(
                    self._motor_ocr, "nombre_motor", "personalizado"
                )
                if motor_usado:
                    documento.metadatos["motor_ocr"] = motor_usado

        documento.paginas = tuple(paginas)
        if not any(texto.strip() for texto in documento.paginas):
            documento.metadatos["sin_capa_texto"] = "true"
            documento.error = (
                "El PDF no tiene capa de texto y el reconocimiento óptico de "
                "caracteres no pudo extraer texto legible."
            )
            return documento

        documento.error = ""
        if con_tablas:
            documento.tablas = self._tablas(ruta)
        return documento

    def _aplicar_ocr_paginas(
        self, ruta: str, paginas: list[str], indices_sin_texto: list[int]
    ) -> tuple[list[int], tuple[str, ...]]:
        imagenes = _renderizar_paginas_pdf_png(
            ruta, [i + 1 for i in indices_sin_texto], escala=self._escala_ocr
        )
        if not imagenes:
            return [], ()
        urls_qr = decodificar_qr_imagenes(imagenes)
        textos = _reconocer_seguro(self._motor_ocr, imagenes)
        legibles: list[int] = []
        for indice, texto_ocr in zip(indices_sin_texto, textos):
            limpio = texto_ocr.strip()
            if limpio:
                paginas[indice] = limpio
                legibles.append(indice + 1)
        return legibles, urls_qr

    def _tablas(self, ruta: str) -> tuple[Tabla, ...]:
        try:
            import pdfplumber
        except ImportError:  # pragma: no cover - dependencia declarada en requirements
            return ()
        encontradas: list[Tabla] = []
        try:
            with pdfplumber.open(ruta) as pdf:
                for numero, pagina in enumerate(pdf.pages, start=1):
                    for cruda in pagina.extract_tables():
                        filas = _normalizar_filas(cruda)
                        if filas:
                            encontradas.append(Tabla(pagina=numero, filas=filas))
        except Exception:  # pragma: no cover - depende del archivo cargado
            return tuple(encontradas)
        return tuple(encontradas)


class ExtractorDocx:
    """Lee documentos de Word, incluidas sus tablas."""

    extensiones = (".docx", ".dotx")

    def admite(self, ruta: str) -> bool:
        return ruta.lower().endswith(self.extensiones)

    def leer(self, ruta: str, con_tablas: bool = True) -> DocumentoLeido:
        documento = DocumentoLeido(nombre=_nombre(ruta), ruta=ruta)
        try:
            import docx

            archivo = docx.Document(ruta)
        except Exception as error:  # pragma: no cover - depende del archivo cargado
            documento.error = f"No se pudo leer el documento de Word: {error}"
            return documento

        parrafos = [p.text for p in archivo.paragraphs if p.text.strip()]
        tablas: list[Tabla] = []
        for tabla in archivo.tables:
            filas = _normalizar_filas([[celda.text for celda in fila.cells] for fila in tabla.rows])
            if filas:
                tablas.append(Tabla(pagina=1, filas=filas))
                parrafos.extend(" | ".join(fila) for fila in filas)

        documento.paginas = ("\n".join(parrafos),)
        documento.tablas = tuple(tablas) if con_tablas else ()
        return documento


class ExtractorXlsx:
    """Lee libros de cálculo, tratando cada hoja como una tabla."""

    extensiones = (".xlsx", ".xlsm")

    def admite(self, ruta: str) -> bool:
        return ruta.lower().endswith(self.extensiones)

    def leer(self, ruta: str, con_tablas: bool = True) -> DocumentoLeido:
        documento = DocumentoLeido(nombre=_nombre(ruta), ruta=ruta)
        try:
            from openpyxl import load_workbook

            libro = load_workbook(ruta, data_only=True, read_only=True)
        except Exception as error:  # pragma: no cover - depende del archivo cargado
            documento.error = f"No se pudo leer el libro de cálculo: {error}"
            return documento

        paginas: list[str] = []
        tablas: list[Tabla] = []
        nombres_hojas: list[str] = []
        for indice, hoja in enumerate(libro.worksheets, start=1):
            nombres_hojas.append(hoja.title or f"Hoja {indice}")
            filas_crudas = [
                [("" if celda is None else str(celda)) for celda in fila]
                for fila in hoja.iter_rows(values_only=True)
            ]
            filas = _normalizar_filas(filas_crudas)
            if filas:
                tablas.append(Tabla(pagina=indice, filas=filas))
            paginas.append("\n".join(" | ".join(fila) for fila in filas))
        libro.close()

        documento.metadatos["nombres_hojas"] = json.dumps(nombres_hojas, ensure_ascii=False)
        documento.paginas = tuple(paginas)
        documento.tablas = tuple(tablas) if con_tablas else ()
        return documento


def _nombre_local_xml(etiqueta: str) -> str:
    return etiqueta.rsplit("}", 1)[-1] if "}" in etiqueta else etiqueta


def _hijos_locales(elemento: ET.Element, nombre: str) -> list[ET.Element]:
    return [hijo for hijo in elemento if _nombre_local_xml(hijo.tag) == nombre]


def _primer_hijo(elemento: ET.Element, *ruta: str) -> ET.Element | None:
    actual: ET.Element | None = elemento
    for nombre in ruta:
        if actual is None:
            return None
        coincidencias = _hijos_locales(actual, nombre)
        actual = coincidencias[0] if coincidencias else None
    return actual


def _texto_ruta(elemento: ET.Element, *ruta: str) -> str:
    objetivo = _primer_hijo(elemento, *ruta)
    if objetivo is None or objetivo.text is None:
        return ""
    return objetivo.text.strip()


def _nit_party(party: ET.Element | None) -> tuple[str, str]:
    if party is None:
        return "", ""
    nombre = (
        _texto_ruta(party, "PartyTaxScheme", "RegistrationName")
        or _texto_ruta(party, "PartyLegalEntity", "RegistrationName")
        or _texto_ruta(party, "PartyName", "Name")
    )
    nodo_id = _primer_hijo(party, "PartyTaxScheme", "CompanyID")
    if nodo_id is None:
        nodo_id = _primer_hijo(party, "PartyLegalEntity", "CompanyID")
    if nodo_id is None or not (nodo_id.text or "").strip():
        return nombre, ""
    nit = nodo_id.text.strip()
    dv = (nodo_id.attrib.get("schemeID") or "").strip()
    if dv.isdigit() and len(dv) == 1 and "-" not in nit:
        nit = f"{nit}-{dv}"
    return nombre, nit


def _extraer_invoice_de_attached(raiz: ET.Element) -> ET.Element | None:
    for nodo in raiz.iter():
        if _nombre_local_xml(nodo.tag) != "Description" or not nodo.text:
            continue
        crudo = nodo.text.strip()
        if "<" not in crudo:
            continue
        try:
            embebido = ET.fromstring(crudo.encode("utf-8"))
        except ET.ParseError:
            continue
        if _nombre_local_xml(embebido.tag) in {"Invoice", "CreditNote", "DebitNote"}:
            return embebido
    return None


class ExtractorXml:
    """Lee archivos XML, en especial facturas electrónicas UBL 2.1 de la DIAN."""

    extensiones = (".xml",)

    def admite(self, ruta: str) -> bool:
        return ruta.lower().endswith(self.extensiones)

    def leer(self, ruta: str, con_tablas: bool = True) -> DocumentoLeido:
        documento = DocumentoLeido(nombre=_nombre(ruta), ruta=ruta)
        try:
            with open(ruta, "rb") as archivo:
                crudo = archivo.read()
        except OSError as error:
            documento.error = f"No se pudo leer el XML: {error}"
            return documento

        if not crudo.strip():
            documento.error = "El archivo XML está vacío."
            return documento

        if b"<!ENTITY" in crudo.upper():
            documento.error = "El archivo XML contiene declaraciones de entidades no admitidas."
            return documento

        try:
            raiz = ET.fromstring(crudo)
        except (ET.ParseError, ValueError) as error:
            documento.error = f"No se pudo interpretar el XML: {error}"
            return documento

        tipo_raiz = _nombre_local_xml(raiz.tag)
        documento_ubl = raiz
        tipo_xml = tipo_raiz
        if tipo_raiz == "AttachedDocument":
            embebido = _extraer_invoice_de_attached(raiz)
            if embebido is not None:
                documento_ubl = embebido
                tipo_xml = f"AttachedDocument/{_nombre_local_xml(embebido.tag)}"

        metadatos, lineas_texto, tabla_items = self._extraer_ubl(documento_ubl, tipo_xml)
        documento.metadatos = metadatos
        documento.paginas = ("\n".join(lineas_texto),) if lineas_texto else ()
        documento.tablas = (tabla_items,) if (con_tablas and tabla_items is not None) else ()
        return documento

    def _extraer_ubl(
        self, raiz: ET.Element, tipo_xml: str
    ) -> tuple[dict[str, str], list[str], Tabla | None]:
        tipo_doc = _nombre_local_xml(raiz.tag)
        metadatos: dict[str, str] = {"tipo_xml": tipo_xml}

        if tipo_doc not in {"Invoice", "CreditNote", "DebitNote", "AttachedDocument"}:
            lineas = [
                f"{_nombre_local_xml(el.tag)}: {el.text.strip()}"
                for el in raiz.iter()
                if el.text and el.text.strip()
            ]
            return metadatos, lineas, None

        emisor, nit_emisor = _nit_party(_primer_hijo(raiz, "AccountingSupplierParty", "Party"))
        if not emisor and not nit_emisor:
            emisor, nit_emisor = _nit_party(_primer_hijo(raiz, "SenderParty"))
        adquirente, nit_adquirente = _nit_party(
            _primer_hijo(raiz, "AccountingCustomerParty", "Party")
        )
        if not adquirente and not nit_adquirente:
            adquirente, nit_adquirente = _nit_party(_primer_hijo(raiz, "ReceiverParty"))

        campos = {
            "numero_factura": _texto_ruta(raiz, "ID") or _texto_ruta(raiz, "ParentDocumentID"),
            "fecha_emision": _texto_ruta(raiz, "IssueDate"),
            "hora_emision": _texto_ruta(raiz, "IssueTime"),
            "cufe": _texto_ruta(raiz, "UUID"),
            "moneda": _texto_ruta(raiz, "DocumentCurrencyCode"),
            "referencia_orden": _texto_ruta(raiz, "OrderReference", "ID"),
            "emisor": emisor,
            "nit_emisor": nit_emisor,
            "adquirente": adquirente,
            "nit_adquirente": nit_adquirente,
            "valor_subtotal": _texto_ruta(raiz, "LegalMonetaryTotal", "LineExtensionAmount"),
            "valor_impuestos": _texto_ruta(raiz, "TaxTotal", "TaxAmount"),
            "valor_total": (
                _texto_ruta(raiz, "LegalMonetaryTotal", "PayableAmount")
                or _texto_ruta(raiz, "LegalMonetaryTotal", "TaxInclusiveAmount")
                or _texto_ruta(raiz, "LegalMonetaryTotal", "LineExtensionAmount")
            ),
        }
        for clave, valor in campos.items():
            if valor:
                metadatos[clave] = valor

        etiquetas = (
            ("FACTURA ELECTRÓNICA DE VENTA (UBL DIAN)", ""),
            ("Número de factura", metadatos.get("numero_factura", "")),
            ("Fecha de emisión", metadatos.get("fecha_emision", "")),
            ("CUFE", metadatos.get("cufe", "")),
            ("Emisor", metadatos.get("emisor", "")),
            ("NIT emisor", metadatos.get("nit_emisor", "")),
            ("Adquirente", metadatos.get("adquirente", "")),
            ("NIT adquirente", metadatos.get("nit_adquirente", "")),
            ("Subtotal", metadatos.get("valor_subtotal", "")),
            ("Impuestos", metadatos.get("valor_impuestos", "")),
            ("Valor total", metadatos.get("valor_total", "")),
            ("Moneda", metadatos.get("moneda", "")),
            ("Referencia de orden", metadatos.get("referencia_orden", "")),
        )
        lineas_texto = [etiquetas[0][0]]
        for rotulo, valor in etiquetas[1:]:
            if valor:
                lineas_texto.append(f"{rotulo}: {valor}")

        filas_items: list[Fila] = []
        for linea in _hijos_locales(raiz, "InvoiceLine"):
            filas_items.append(
                (
                    _texto_ruta(linea, "ID"),
                    _texto_ruta(linea, "Item", "Description"),
                    _texto_ruta(linea, "InvoicedQuantity"),
                    _texto_ruta(linea, "Price", "PriceAmount"),
                    _texto_ruta(linea, "LineExtensionAmount"),
                )
            )
            desc = _texto_ruta(linea, "Item", "Description")
            total_linea = _texto_ruta(linea, "LineExtensionAmount")
            if desc:
                lineas_texto.append(f"Ítem: {desc} | Total: {total_linea}")

        tabla = (
            Tabla(
                pagina=1,
                filas=(("Ítem", "Descripción", "Cantidad", "Valor unitario", "Total"), *filas_items),
            )
            if filas_items
            else None
        )
        return metadatos, lineas_texto, tabla


class ExtractorImagen:
    """Registra imágenes (pantallazos o escaneos) y aplica OCR cuando está disponible."""

    extensiones = (".png", ".jpg", ".jpeg")

    def __init__(self, motor_ocr: MotorOcr | None = None) -> None:
        self._motor_ocr: MotorOcr = motor_ocr or MotorOcrCompuesto()

    def admite(self, ruta: str) -> bool:
        return ruta.lower().endswith(self.extensiones)

    def leer(self, ruta: str, con_tablas: bool = True) -> DocumentoLeido:
        documento = DocumentoLeido(nombre=_nombre(ruta), ruta=ruta)
        try:
            from PIL import Image

            with Image.open(ruta) as imagen:
                imagen.verify()
            png = _renderizar_imagen_ocr_png(ruta)
        except Exception as error:  # pragma: no cover - depende del archivo cargado
            documento.error = f"No se pudo leer la imagen: {error}"
            return documento

        documento.metadatos = {
            "es_imagen": "true",
            "paginas_en_imagen": "1",
            "paginas_sin_texto": "1",
        }
        urls_qr = decodificar_qr_imagenes((png,))
        if urls_qr:
            documento.metadatos["urls_qr"] = "\n".join(urls_qr)
        textos = _reconocer_seguro(self._motor_ocr, (png,))
        texto_ocr = textos[0].strip() if textos else ""
        if texto_ocr:
            documento.paginas = (texto_ocr,)
            documento.metadatos["paginas_ocr"] = "1"
            documento.metadatos["ocr_aplicado"] = "true"
            motor_usado = getattr(self._motor_ocr, "ultimo_motor_usado", "") or getattr(
                self._motor_ocr, "nombre_motor", "personalizado"
            )
            if motor_usado:
                documento.metadatos["motor_ocr"] = motor_usado
            documento.error = ""
            return documento

        documento.metadatos["sin_capa_texto"] = "true"
        documento.paginas = ("",)
        documento.error = (
            "Archivo de imagen sin capa de texto. Ábrelo en el visor para copiar sus datos."
        )
        return documento


def _renderizar_imagen_archivo_png(ruta: str) -> bytes:
    from PIL import Image

    with Image.open(ruta) as imagen:
        bufer = io.BytesIO()
        imagen.save(bufer, format="PNG")
        return bufer.getvalue()


def _renderizar_imagen_ocr_png(ruta: str) -> bytes:
    """Prepara una imagen para OCR mejorando resolución y contraste cuando es pequeña."""
    from PIL import Image, ImageEnhance, ImageOps

    with Image.open(ruta) as imagen:
        if imagen.width < 2200 and imagen.width > 0:
            factor = min(3.0, 2400 / imagen.width)
            ancho = max(1, int(round(imagen.width * factor)))
            alto = max(1, int(round(imagen.height * factor)))
            trabajo = imagen.convert("L").resize((ancho, alto), Image.Resampling.LANCZOS)
            trabajo = ImageOps.autocontrast(trabajo)
            trabajo = ImageEnhance.Sharpness(trabajo).enhance(1.5)
        else:
            trabajo = imagen
        bufer = io.BytesIO()
        trabajo.save(bufer, format="PNG")
        return bufer.getvalue()


def _renderizar_paginas_pdf_png(
    ruta: str, paginas: Sequence[int], escala: float = 2.0
) -> tuple[bytes, ...]:
    try:
        import pypdfium2 as pdfium
    except ImportError:  # pragma: no cover - dependencia declarada en requirements
        return ()

    # PDFium (C/C++) no es seguro ante acceso concurrente desde varios hilos.
    with _BLOQUEO_PDFIUM:
        try:
            pdf = pdfium.PdfDocument(ruta)
        except Exception:
            return ()

        imagenes: list[bytes] = []
        try:
            total = len(pdf)
            for pagina in paginas:
                if pagina < 1 or pagina > total:
                    continue
                hoja = pdf[pagina - 1]
                try:
                    bitmap = hoja.render(scale=escala)
                    imagen = bitmap.to_pil()
                    bufer = io.BytesIO()
                    imagen.save(bufer, format="PNG")
                    imagenes.append(bufer.getvalue())
                finally:
                    hoja.close()
        except Exception:
            return ()
        finally:
            pdf.close()
        return tuple(imagenes)


def renderizar_pagina_imagen(ruta: str, pagina: int = 1, escala: float = 2.0) -> bytes:
    """Convierte a PNG una página de un PDF o una imagen del expediente para mostrarla en la web."""
    if not os.path.isfile(ruta):
        raise FileNotFoundError(f"No existe el archivo {os.path.basename(ruta)}.")
    if pagina < 1:
        raise ValueError("El número de página debe ser mayor o igual a 1.")

    nombre = ruta.lower()
    if nombre.endswith(".pdf"):
        import pypdfium2 as pdfium

        with _BLOQUEO_PDFIUM:
            pdf = pdfium.PdfDocument(ruta)
            try:
                total = len(pdf)
                if pagina > total:
                    raise ValueError(
                        f"La página {pagina} no existe; el documento tiene {total} páginas."
                    )
                hoja = pdf[pagina - 1]
                try:
                    bitmap = hoja.render(scale=escala)
                    imagen = bitmap.to_pil()
                    bufer = io.BytesIO()
                    imagen.save(bufer, format="PNG")
                    return bufer.getvalue()
                finally:
                    hoja.close()
            finally:
                pdf.close()

    if nombre.endswith((".png", ".jpg", ".jpeg")):
        if pagina != 1:
            raise ValueError("Una imagen tiene una sola página.")
        return _renderizar_imagen_archivo_png(ruta)

    raise ValueError("Solo se pueden visualizar páginas de archivos PDF o imágenes PNG/JPG.")


EXTRACTORES: tuple[
    ExtractorPdf | ExtractorDocx | ExtractorXlsx | ExtractorXml | ExtractorImagen, ...
] = (
    ExtractorPdf(),
    ExtractorDocx(),
    ExtractorXlsx(),
    ExtractorXml(),
    ExtractorImagen(),
)

_EXTRACTOR_PDF_ALTA_PRECISION = ExtractorPdf(
    motor_ocr=MotorOcrCompuesto((MotorOcrRapid(suavizar_puntos=True), MotorOcrWindows())),
    escala_ocr=2.5,
)
_EXTRACTOR_IMAGEN_ALTA_PRECISION = ExtractorImagen(
    motor_ocr=MotorOcrCompuesto((MotorOcrRapid(suavizar_puntos=True), MotorOcrWindows()))
)


def extractor_para(
    ruta: str,
) -> ExtractorPdf | ExtractorDocx | ExtractorXlsx | ExtractorXml | ExtractorImagen | None:
    """Devuelve el adaptador que sabe leer ese archivo, o ``None`` si no hay ninguno."""
    for extractor in EXTRACTORES:
        if extractor.admite(ruta):
            return extractor
    return None


def leer_documento(
    ruta: str,
    con_tablas: bool = True,
    usar_cache: bool = True,
    alta_precision: bool = False,
) -> DocumentoLeido:
    """Lee un archivo del expediente con el adaptador que corresponda a su extensión.

    La lectura de un expediente completo tarda decenas de segundos y la aplicación la necesita
    dos veces: al cargar los documentos, para clasificarlos, y al analizarlos. El resultado se
    guarda en memoria con la huella del contenido por clave, así que un archivo que no cambió
    no se vuelve a leer y uno que cambió se lee de nuevo.
    """
    extractor = extractor_para(ruta)
    if extractor is None:
        return DocumentoLeido(
            nombre=_nombre(ruta),
            ruta=ruta,
            error="Formato no admitido. Se aceptan PDF, DOCX, XLSX, XML e imágenes PNG/JPG.",
        )
    if alta_precision and isinstance(getattr(extractor, "_motor_ocr", None), MotorOcrCompuesto):
        if isinstance(extractor, ExtractorPdf):
            extractor = _EXTRACTOR_PDF_ALTA_PRECISION
        elif isinstance(extractor, ExtractorImagen):
            extractor = _EXTRACTOR_IMAGEN_ALTA_PRECISION
    huella = huella_contenido(ruta)
    if huella is None:
        return extractor.leer(ruta, con_tablas=con_tablas)
    # La clave es el contenido, no la ruta: el mismo PDF cargado otra vez, o copiado a otra
    # carpeta del almacén, se reutiliza; si cambia un solo byte, se vuelve a leer.
    clave = (huella, _nombre(ruta), con_tablas, alta_precision)
    guardado = _MEMORIA_LECTURAS.get(clave) if usar_cache else None
    if guardado is None and usar_cache and not con_tablas:
        # Una lectura con tablas ya trae todo lo que necesita una sin tablas: el mismo texto y
        # los mismos metadatos. Se reutiliza sin volver a abrir el archivo, y las tablas se
        # quitan porque quien pidió ``con_tablas=False`` no debe recibirlas. Al revés no vale:
        # de una lectura sin tablas no se pueden inventar.
        con_tablas_guardado = _MEMORIA_LECTURAS.get(
            (huella, _nombre(ruta), True, alta_precision)
        )
        if con_tablas_guardado is not None:
            guardado = _copia(con_tablas_guardado)
            guardado.tablas = ()
    if guardado is None:
        guardado = extractor.leer(ruta, con_tablas=con_tablas)
        if len(_MEMORIA_LECTURAS) >= _LIMITE_MEMORIA_LECTURAS:
            _MEMORIA_LECTURAS.pop(next(iter(_MEMORIA_LECTURAS)))
        _MEMORIA_LECTURAS[clave] = guardado
    copia = _copia(guardado)
    copia.ruta = ruta
    return copia


def huella_contenido(ruta: str) -> str | None:
    """SHA-256 del archivo, leído por bloques. ``None`` si no se puede abrir.

    Se calcula entero cada vez, a propósito. Recordarlo por ruta, tamaño y fecha parecía
    gratis, pero Windows actualiza la fecha de modificación con granularidad de milisegundos:
    un archivo reemplazado por otro del mismo tamaño dentro del mismo tick habría devuelto la
    huella anterior, y con ella el texto del documento viejo. Hashear un PDF de dos megabytes
    cuesta un par de milisegundos; equivocarse de documento no tiene precio.
    """
    try:
        with open(ruta, "rb") as archivo:
            resumen = hashlib.sha256()
            while bloque := archivo.read(1024 * 1024):
                resumen.update(bloque)
            return resumen.hexdigest()
    except OSError:
        return None


_LIMITE_MEMORIA_LECTURAS = 300
_MEMORIA_LECTURAS: dict[tuple, DocumentoLeido] = {}


def _copia(documento: DocumentoLeido) -> DocumentoLeido:
    """Copia para que quien la reciba no altere la lectura guardada."""
    return DocumentoLeido(
        nombre=documento.nombre,
        paginas=documento.paginas,
        tablas=documento.tablas,
        ruta=documento.ruta,
        error=documento.error,
        metadatos=dict(documento.metadatos),
    )


def _formatear_celda_excel(valor: object) -> str:
    """Convierte el valor de una celda Excel a texto limpio sin ruido binario."""
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        dec = Decimal(str(round(valor, 4)))
        if dec == dec.to_integral_value():
            return str(int(dec))
        return format(dec.normalize(), "f")
    return str(valor).replace("\n", " ").strip()


def extraer_hojas_excel_solicitud(
    contenido: bytes, nombre_archivo: str
) -> tuple[list[tuple[str, tuple[tuple[str, ...], ...]]], list[str]]:
    """Extrae tablas de solicitudes de materiales desde un libro .xlsx o .xlsm en memoria."""
    nombre_base = os.path.basename(nombre_archivo or "solicitud.xlsx")
    raiz, ext = os.path.splitext(nombre_base)
    ext_baja = ext.lower()
    if ext_baja == ".xls":
        return [], [
            f"{nombre_base}: el formato antiguo .xls no es compatible directamente; "
            "guárdalo como .xlsx o .csv en Excel e intenta de nuevo."
        ]
    if ext_baja not in (".xlsx", ".xlsm"):
        return [], [f"{nombre_base}: extensión no compatible para lectura como Excel."]

    try:
        from openpyxl import load_workbook

        libro = load_workbook(io.BytesIO(contenido), data_only=True)
    except Exception as error:
        return [], [f"{nombre_base}: no se pudo abrir el libro de Excel ({error})."]

    resultados: list[tuple[str, tuple[tuple[str, ...], ...]]] = []
    etiqueta_base = raiz.strip() or "Excel"
    total_hojas = len(libro.worksheets)
    try:
        for hoja in libro.worksheets:
            max_fila = min(hoja.max_row or 0, 5000)
            max_col = min(hoja.max_column or 0, 60)
            if max_fila == 0 or max_col == 0:
                continue
            matriz = [
                [_formatear_celda_excel(valor) for valor in fila]
                for fila in hoja.iter_rows(
                    min_row=1,
                    max_row=max_fila,
                    max_col=max_col,
                    values_only=True,
                )
            ]
            for rango in hoja.merged_cells.ranges:
                if rango.min_row > 40 or rango.min_row > len(matriz) or rango.min_col > max_col:
                    continue
                texto_origen = matriz[rango.min_row - 1][rango.min_col - 1]
                if not texto_origen:
                    continue
                # Solo se replica a la derecha en la primera fila del rango. Copiar
                # valores hacia abajo duplica números, cantidades y precios cuando
                # una solicitud combina celdas para extender una descripción.
                for c in range(rango.min_col + 1, min(rango.max_col, max_col) + 1):
                    if not matriz[rango.min_row - 1][c - 1]:
                        matriz[rango.min_row - 1][c - 1] = texto_origen

            filas_limpias = tuple(
                tuple(fila) for fila in matriz if any(celda.strip() for celda in fila)
            )
            if not filas_limpias:
                continue
            titulo_limpio = (hoja.title or "").strip()
            es_generico = total_hojas == 1 and titulo_limpio.lower() in {
                "hoja1",
                "hoja 1",
                "sheet1",
                "sheet 1",
            }
            etiqueta = (
                etiqueta_base
                if es_generico or not titulo_limpio
                else f"{etiqueta_base} — {titulo_limpio}"
            )
            resultados.append((etiqueta, filas_limpias))
    finally:
        libro.close()

    if not resultados:
        return [], [f"{nombre_base}: el libro de Excel no contiene filas con datos."]
    return resultados, []


def generar_excel_items_modificacion(items: Sequence[ItemModificacion]) -> bytes:
    """Genera un archivo .xlsx con la tabla consolidada de materiales de la modificación."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Materiales"

    encabezados = (
        "ITEM",
        "DESCRIPCIÓN DEL ELEMENTO",
        "UNIDAD DE MEDIDA",
        "CANT. INICIAL",
        "CANT. MODIFICACIÓN",
        "VALOR UNITARIO",
        "SUBTOTAL",
        "ORIGEN / NOTA",
    )
    hoja.append(list(encabezados))
    relleno = PatternFill(start_color="E6ECEF", end_color="E6ECEF", fill_type="solid")
    negrita = Font(bold=True)
    for col_idx in range(1, len(encabezados) + 1):
        celda = hoja.cell(row=1, column=col_idx)
        celda.font = negrita
        celda.fill = relleno
        celda.alignment = Alignment(horizontal="center", vertical="center")

    total = Decimal("0")
    for item in items:
        vu = item.valor_unitario
        sub = (
            item.cantidad_modificada * vu
            if vu is not None
            else (item.subtotal_declarado or Decimal("0"))
        )
        total += sub
        nota = " · ".join(
            parte for parte in (item.origen_solicitud, item.observacion) if parte
        )
        hoja.append(
            [
                int(item.numero),
                item.descripcion,
                item.unidad or "UND",
                float(item.cantidad_inicial),
                float(item.cantidad_modificada),
                float(vu) if vu is not None else None,
                float(sub),
                nota,
            ]
        )
        fila_actual = hoja.max_row
        hoja.cell(row=fila_actual, column=6).number_format = "#,##0"
        hoja.cell(row=fila_actual, column=7).number_format = "#,##0"

    fila_total = hoja.max_row + 1
    hoja.cell(row=fila_total, column=2, value="TOTAL").font = negrita
    celda_total = hoja.cell(row=fila_total, column=7, value=float(total))
    celda_total.font = negrita
    celda_total.number_format = "#,##0"

    anchos = (8, 52, 18, 14, 18, 16, 16, 30)
    for indice, ancho in enumerate(anchos, start=1):
        letra = hoja.cell(row=1, column=indice).column_letter
        hoja.column_dimensions[letra].width = ancho

    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()
