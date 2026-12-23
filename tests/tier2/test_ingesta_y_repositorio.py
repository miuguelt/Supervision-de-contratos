"""Tier 2 — ingesta de documentos y persistencia del histórico.

Las pruebas de PostgreSQL se ejecutan contra la base local ``127.0.0.1:5434``, que es la
fuente autoritativa del equipo. Si no responde —por ejemplo, porque falta la credencial en
``.env``— se omiten con el motivo a la vista, nunca se sustituye por un doble: una prueba de
persistencia contra un objeto en memoria no prueba la persistencia.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.adaptadores.repositorio_memoria import RepositorioMemoria
from app.adaptadores.repositorio_postgres import ConfiguracionPostgres, RepositorioPostgres
from app.dominio.modelos import (
    Certeza,
    Hallazgo,
    InformeSupervision,
    Perspectiva,
    Severidad,
    TipoDocumento,
)
from app.puertos.repositorio import AnalisisGuardado, RepositorioNoDisponible
from app.servicios.ingesta import Expedientes, clasificar_documentos, nombre_seguro

pytestmark = pytest.mark.tier2

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CARPETA_MUESTRA = os.path.join(RAIZ, "doc")


# --------------------------------------------------------------------------------------
# Ingesta
# --------------------------------------------------------------------------------------


def test_el_nombre_de_archivo_no_puede_salirse_de_la_carpeta() -> None:
    assert nombre_seguro("../../etc/passwd") == "passwd"
    assert nombre_seguro("C:\\temp\\informe final.pdf") == "informe final.pdf"
    assert nombre_seguro("ataque|<>:?.pdf") == "ataque_.pdf"
    assert nombre_seguro("   ") == "documento"


def test_guardar_y_listar_los_archivos_del_expediente(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()

    expedientes.guardar(identificador, "estudio.pdf", b"%PDF-1.4 contenido")
    expedientes.guardar(identificador, "nota.txt", b"no admitido")

    archivos = expedientes.archivos(identificador)
    assert len(archivos) == 1
    assert archivos[0].endswith("estudio.pdf")


def test_salidas_generadas_no_contaminan_archivos_del_expediente(tmp_path) -> None:
    from app.servicios.ingesta import CARPETA_SALIDAS, rutas_admitidas

    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    expedientes.guardar(identificador, "estudio.pdf", b"%PDF-1.4 contenido")

    # Simula un subdirectorio cuyo nombre termina en una extensión admitida y reportes generados.
    os.makedirs(os.path.join(expedientes.ruta(identificador), "carpeta_falsa.pdf"))
    ruta_informe = expedientes.ruta_salida(identificador, "Informe de supervision 032.docx")
    with open(ruta_informe, "wb") as archivo:
        archivo.write(b"PK\x03\x04informe")

    assert os.path.dirname(ruta_informe).endswith(CARPETA_SALIDAS)
    archivos = expedientes.archivos(identificador)
    assert [os.path.basename(ruta) for ruta in archivos] == ["estudio.pdf"]
    admitidas = rutas_admitidas(expedientes.ruta(identificador))
    assert [os.path.basename(ruta) for ruta in admitidas] == ["estudio.pdf"]


def test_copiar_la_carpeta_de_ejemplo(tmp_path) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    from app.servicios.ingesta import rutas_admitidas

    esperados = len(rutas_admitidas(CARPETA_MUESTRA))
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()

    copiados = expedientes.copiar_carpeta(identificador, CARPETA_MUESTRA)

    assert len(copiados) == esperados >= 21
    assert len(expedientes.archivos(identificador)) == esperados


def test_extraer_zip_seguro_admite_documentos_y_bloquea_zip_slip(tmp_path) -> None:
    import io
    import zipfile

    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()

    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as zf:
        zf.writestr("subcarpeta/factura.xml", "<Invoice />")
        zf.writestr("subcarpeta/ignorado.exe", "binario")
        zf.writestr("__MACOSX/._factura.xml", "basura")
    guardados = expedientes.extraer_zip(identificador, bufer.getvalue())
    assert len(guardados) == 1
    assert guardados[0].endswith("factura.xml")

    malicioso = io.BytesIO()
    with zipfile.ZipFile(malicioso, "w") as zf:
        zf.writestr("../../fuera.pdf", b"%PDF-1.4")
    with pytest.raises(ValueError, match="Ruta transversal"):
        expedientes.extraer_zip(identificador, malicioso.getvalue())

    absoluto = io.BytesIO()
    with zipfile.ZipFile(absoluto, "w") as zf:
        zf.writestr("/etc/passwd.pdf", b"%PDF-1.4")
    with pytest.raises(ValueError, match="Ruta no permitida"):
        expedientes.extraer_zip(identificador, absoluto.getvalue())

    with pytest.raises(ValueError, match="dañado"):
        expedientes.extraer_zip(identificador, b"no es un zip")


def test_extraer_zip_respeta_limites_de_archivos_y_tamano(tmp_path, monkeypatch) -> None:
    import io
    import zipfile
    from app.servicios import ingesta

    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()

    muchos = io.BytesIO()
    with zipfile.ZipFile(muchos, "w") as zf:
        for idx in range(ingesta.MAX_ARCHIVOS_ZIP + 1):
            zf.writestr(f"doc_{idx}.xml", "<Invoice/>")
    with pytest.raises(ValueError, match="máximo"):
        expedientes.extraer_zip(identificador, muchos.getvalue())

    monkeypatch.setattr(ingesta, "MAX_BYTES_ZIP", 10)
    pesado = io.BytesIO()
    with zipfile.ZipFile(pesado, "w") as zf:
        zf.writestr("grande.xml", "<Invoice>contenido mayor a diez bytes</Invoice>")
    with pytest.raises(ValueError, match="descomprimidos"):
        expedientes.extraer_zip(identificador, pesado.getvalue())


def test_extraer_rar_seguro_admite_documentos_y_valida_errores(tmp_path, monkeypatch) -> None:
    import io
    import rarfile
    from dataclasses import dataclass
    from app.servicios import ingesta

    @dataclass
    class EntradaRarFalsa:
        filename: str
        contenido: bytes = b""
        directorio: bool = False
        protegida: bool = False
        file_size: int | None = None

        def is_dir(self) -> bool:
            return self.directorio

        def needs_password(self) -> bool:
            return self.protegida

        def __post_init__(self) -> None:
            if self.file_size is None:
                self.file_size = len(self.contenido)

    class RarFalso:
        def __init__(self, entradas: list[EntradaRarFalsa]) -> None:
            self._entradas = entradas

        def __enter__(self) -> "RarFalso":
            return self

        def __exit__(self, *_args) -> None:
            return None

        def infolist(self) -> list[EntradaRarFalsa]:
            return self._entradas

        def open(self, info: EntradaRarFalsa, _modo: str = "r") -> io.BytesIO:
            return io.BytesIO(info.contenido)

    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    monkeypatch.setattr(ingesta, "_configurar_herramienta_rar", lambda: None)

    # 1. Caso exitoso con subcarpeta, archivo ignorado y __MACOSX
    entradas_ok = [
        EntradaRarFalsa("subcarpeta", directorio=True),
        EntradaRarFalsa("subcarpeta/factura.xml", b"<Invoice />"),
        EntradaRarFalsa("subcarpeta/script.exe", b"MZ"),
        EntradaRarFalsa("__MACOSX/._factura.xml", b"basura"),
    ]
    monkeypatch.setattr(rarfile, "RarFile", lambda _buf: RarFalso(entradas_ok))
    guardados = expedientes.guardar_carga(identificador, "expediente.rar", b"Rar!\x1a\x07\x00")
    assert len(guardados) == 1
    assert guardados[0].endswith("factura.xml")

    # 2. Path traversal (rar-slip)
    monkeypatch.setattr(
        rarfile,
        "RarFile",
        lambda _buf: RarFalso([EntradaRarFalsa("../../fuera.pdf", b"%PDF-1.4")]),
    )
    with pytest.raises(ValueError, match="Ruta transversal"):
        expedientes.extraer_rar(identificador, b"Rar!")

    # 3. Protegido con contraseña
    monkeypatch.setattr(
        rarfile,
        "RarFile",
        lambda _buf: RarFalso([EntradaRarFalsa("secreto.pdf", b"%PDF", protegida=True)]),
    )
    with pytest.raises(ValueError, match="contraseña"):
        expedientes.extraer_rar(identificador, b"Rar!")

    # 4. Límite de bytes descomprimidos
    monkeypatch.setattr(ingesta, "MAX_BYTES_COMPRIMIDO", 10)
    monkeypatch.setattr(
        rarfile,
        "RarFile",
        lambda _buf: RarFalso([EntradaRarFalsa("grande.xml", b"<Invoice>muy grande</Invoice>")]),
    )
    with pytest.raises(ValueError, match="descomprimidos"):
        expedientes.extraer_rar(identificador, b"Rar!")

    # 5. Archivo dañado y herramienta ausente
    def _fallar_danado(_buf):
        raise rarfile.BadRarFile("corrupto")

    monkeypatch.setattr(rarfile, "RarFile", _fallar_danado)
    with pytest.raises(ValueError, match="dañado"):
        expedientes.extraer_rar(identificador, b"no es rar")

    def _fallar_herramienta(_buf):
        raise rarfile.RarCannotExec("sin herramienta")

    monkeypatch.setattr(rarfile, "RarFile", _fallar_herramienta)
    with pytest.raises(ValueError, match="herramienta de extracción RAR"):
        expedientes.extraer_rar(identificador, b"Rar!")


def test_agregar_archivos_a_expediente_existente_evita_colisiones(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    expedientes.guardar_carga(identificador, "soporte.xml", b"<Invoice>1</Invoice>")

    agregados = expedientes.agregar_archivos(
        identificador,
        [("soporte.xml", b"<Invoice>2</Invoice>"), ("vacio.xml", b""), ("raro.txt", b"hola")],
    )
    assert len(agregados.guardados) == 1
    assert agregados.guardados[0].endswith("soporte (2).xml")
    assert [(v.nombre, v.existente) for v in agregados.versiones] == [("soporte.xml", "soporte (2).xml")]
    assert agregados.rechazados == ("vacio.xml", "raro.txt")
    assert len(expedientes.archivos(identificador)) == 2

    with pytest.raises(FileNotFoundError):
        expedientes.agregar_archivos("inexistente", [("a.xml", b"<a/>")])


def test_eliminar_un_expediente(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    expedientes.guardar(identificador, "a.pdf", b"x")

    assert expedientes.eliminar(identificador) is True
    assert expedientes.eliminar(identificador) is False
    assert expedientes.archivos(identificador) == ()


def test_eliminar_archivo_puntual_de_expediente(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    expedientes.guardar(identificador, "uno.pdf", b"1")
    expedientes.guardar(identificador, "dos.pdf", b"2")

    assert expedientes.eliminar_archivo(identificador, "uno.pdf") is True
    assert expedientes.eliminar_archivo(identificador, "uno.pdf") is False
    assert expedientes.eliminar_archivo("inexistente", "dos.pdf") is False
    assert [os.path.basename(r) for r in expedientes.archivos(identificador)] == ["dos.pdf"]


def test_un_archivo_ilegible_queda_como_desconocido(tmp_path) -> None:
    ruta = tmp_path / "roto.pdf"
    ruta.write_bytes(b"esto no es un PDF")

    clasificados = clasificar_documentos((str(ruta),))

    assert clasificados[0].tipo is TipoDocumento.DESCONOCIDO
    assert clasificados[0].documento.error


def test_el_tipo_elegido_por_el_usuario_manda(tmp_path) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    ruta = os.path.join(CARPETA_MUESTRA, "10. CDP_8526.pdf")

    clasificados = clasificar_documentos((ruta,), {"10. CDP_8526.pdf": "poliza"})

    assert clasificados[0].tipo is TipoDocumento.POLIZA
    assert clasificados[0].tipo_confirmado_por_usuario is True


def test_un_tipo_invalido_no_sustituye_la_deteccion(tmp_path) -> None:
    if not os.path.isdir(CARPETA_MUESTRA):
        pytest.skip("No está la carpeta doc con el expediente de muestra.")
    ruta = os.path.join(CARPETA_MUESTRA, "10. CDP_8526.pdf")

    clasificados = clasificar_documentos((ruta,), {"10. CDP_8526.pdf": "inventado"})

    assert clasificados[0].tipo is TipoDocumento.CDP
    assert clasificados[0].tipo_confirmado_por_usuario is False


# --------------------------------------------------------------------------------------
# Repositorios
# --------------------------------------------------------------------------------------


def analisis_de_prueba(expediente, identificador: str = "") -> AnalisisGuardado:
    ahora = datetime.now(timezone.utc)
    return AnalisisGuardado(
        identificador=identificador,
        numero_proceso=expediente.numero_proceso,
        objeto=expediente.objeto,
        creado=ahora,
        actualizado=ahora,
        expediente=expediente,
        informe=InformeSupervision(),
        hallazgos=(
            Hallazgo(
                regla="PR-04",
                perspectiva=Perspectiva.PRECIOS,
                severidad=Severidad.ALTA,
                titulo="Promedio declarado distinto del real",
                descripcion="El ítem 2 promedia con la cotización menor.",
                recomendacion="Corregir el promedio.",
                certeza=Certeza.VERIFICADO,
            ),
        ),
        sintesis="Expediente con un defecto de precio.",
        metadatos={"carpeta": "abc123"},
    )


@pytest.fixture(params=["memoria", "sqlite", "postgres"])
def repositorio(request, tmp_path):
    """Ejecuta las mismas pruebas contra los tres repositorios."""
    if request.param == "memoria":
        yield RepositorioMemoria()
        return
    if request.param == "sqlite":
        from app.adaptadores.repositorio_sqlite import RepositorioSqlite

        repo = RepositorioSqlite(str(tmp_path / "pruebas.db"))
        repo.preparar()
        yield repo
        return
    postgres = RepositorioPostgres(ConfiguracionPostgres(base="supervision_contratos_pruebas"))
    try:
        postgres.preparar()
    except RepositorioNoDisponible as error:
        if os.environ.get("PRUEBAS_EXIGEN_POSTGRES"):
            raise
        pytest.skip(f"PostgreSQL 127.0.0.1:5434 no disponible: {error}")
    _limpiar(postgres)
    yield postgres
    _limpiar(postgres)


def _limpiar(postgres: RepositorioPostgres) -> None:
    with postgres._conectar() as conexion:
        conexion.execute(
            "TRUNCATE analisis, item_precio, usuarios, perfiles_supervisor, registro_auditoria"
        )
        conexion.commit()


def test_un_identificador_desconocido_no_existe_y_no_es_un_error(repositorio) -> None:
    """PostgreSQL rechaza lo que no es un UUID: un enlace mal copiado respondía 500."""
    assert repositorio.obtener("enlace-mal-copiado") is None
    assert repositorio.eliminar("enlace-mal-copiado") is False
    assert repositorio.obtener_usuario("enlace-mal-copiado") is None


@pytest.mark.parametrize("repositorio", ["postgres"], indirect=True)
def test_el_respaldo_de_postgres_trae_todos_los_contratos_y_las_cuentas(
    repositorio, expediente_minimo, tmp_path
) -> None:
    from app.dominio.tramite_pago import PerfilSupervisor
    from app.puertos.autenticacion import EventoAuditoria
    from app.servicios.respaldos import ServicioRespaldos

    ana = repositorio.crear_usuario_local(correo="ana@x.co", nombre="Ana", clave_hash="huella-ana")
    luis = repositorio.crear_usuario_local(correo="luis@x.co", nombre="Luis", clave_hash="huella-luis")
    repositorio.guardar_perfil_supervisor(ana.identificador, PerfilSupervisor(nombre="Ana Ruiz"))
    repositorio.registrar_auditoria(
        EventoAuditoria(
            identificador=str(uuid.uuid4()), usuario_id=ana.identificador, accion="eliminar",
            recurso_tipo="analisis", recurso_id="x", propietario_id="", detalle="",
            creado=datetime.now(timezone.utc),
        )
    )
    de_luis = analisis_de_prueba(expediente_minimo)
    de_luis.usuario_id = luis.identificador
    clave = repositorio.guardar(de_luis)
    with repositorio._conectar() as conexion:
        conexion.execute(
            """
            INSERT INTO analisis (id, usuario_id, numero_proceso, expediente, informe)
            SELECT gen_random_uuid(), usuario_id, 'CARGA-' || n, expediente, informe
              FROM analisis, generate_series(1, 510) AS n
            """
        )
        conexion.commit()

    expedientes = Expedientes(raiz=str(tmp_path / "almacen"))
    servicio = ServicioRespaldos(raiz=str(tmp_path / "respaldos"))
    assert servicio.sincronizar(repositorio, expedientes)["total_contratos"] == 511
    copiados = json.loads((tmp_path / "respaldos" / "actual" / "analisis.json").read_bytes())
    assert len(copiados) == 511

    with repositorio._conectar() as conexion:
        conexion.execute("DELETE FROM analisis WHERE numero_proceso LIKE 'CARGA-%'")
        conexion.commit()
    servicio.sincronizar(repositorio, expedientes, crear_instantanea_zip=True)
    paquete = next((tmp_path / "respaldos" / "instantaneas").glob("*.zip")).read_bytes()

    _limpiar(repositorio)
    # Luis volvió a registrarse antes de restaurar: sus contratos quedan en la cuenta que usa hoy.
    luis_nuevo = repositorio.crear_usuario_local(
        correo="Luis@x.co", nombre="Luis", clave_hash="huella-nueva"
    )
    assert servicio.restaurar_zip(paquete, repositorio, expedientes)["contratos_restaurados"] == 1

    assert repositorio.obtener(clave).usuario_id == luis_nuevo.identificador
    assert repositorio.obtener_clave_hash_usuario(luis_nuevo.identificador) == "huella-nueva"
    assert repositorio.obtener_usuario(ana.identificador).correo == "ana@x.co"
    assert repositorio.obtener_clave_hash_usuario(ana.identificador) == "huella-ana"
    assert repositorio.obtener_perfil_supervisor(ana.identificador).nombre == "Ana Ruiz"
    assert [e.accion for e in repositorio.listar_auditoria()] == ["eliminar"]


def test_avisa_si_la_copia_supera_lo_que_se_puede_restaurar(
    expediente_minimo, tmp_path, monkeypatch
) -> None:
    from app.servicios import respaldos as modulo

    memoria = RepositorioMemoria()
    memoria.guardar(analisis_de_prueba(expediente_minimo))
    servicio = modulo.ServicioRespaldos(raiz=str(tmp_path / "respaldos"))
    expedientes = Expedientes(raiz=str(tmp_path / "almacen"))
    assert servicio.sincronizar(memoria, expedientes)["excede_limite_restauracion"] is False
    monkeypatch.setattr(modulo, "MAX_BYTES_RESPALDO", 10)
    assert servicio.estado()["excede_limite_restauracion"] is True


def test_guardar_y_recuperar_un_analisis(repositorio, expediente_minimo) -> None:
    clave = repositorio.guardar(analisis_de_prueba(expediente_minimo))

    recuperado = repositorio.obtener(clave)

    assert recuperado is not None
    assert recuperado.numero_proceso == "MC-RS-CGAO-032-2026"
    assert recuperado.expediente.presupuesto_oficial == Decimal("12139050")
    assert recuperado.hallazgos[0].regla == "PR-04"
    assert recuperado.hallazgos[0].severidad is Severidad.ALTA
    assert recuperado.sintesis.startswith("Expediente")


def test_guardar_dos_veces_el_mismo_proceso_no_duplica(repositorio, expediente_minimo) -> None:
    primera = repositorio.guardar(analisis_de_prueba(expediente_minimo))
    segunda = repositorio.guardar(analisis_de_prueba(expediente_minimo))

    assert primera == segunda
    assert len(repositorio.listar()) == 1


def test_el_listado_resume_los_hallazgos_altos(repositorio, expediente_minimo) -> None:
    from app.dominio.modelos import DocumentoExpediente

    expediente_minimo.documentos = (
        DocumentoExpediente(nombre="10. CDP_8526.pdf", tipo=TipoDocumento.CDP, paginas=2),
        DocumentoExpediente(nombre="Contrato.pdf", tipo=TipoDocumento.CONTRATO, paginas=5),
    )
    repositorio.guardar(analisis_de_prueba(expediente_minimo))

    filas = repositorio.listar()

    assert filas[0].hallazgos_altos == 1
    assert filas[0].valor_adjudicado == Decimal("10318193")
    assert filas[0].objeto.startswith("Contratar")
    assert filas[0].total_documentos == 2
    assert filas[0].carpeta == "abc123"
    assert filas[0].documentos[0]["nombre"] == "10. CDP_8526.pdf"
    assert filas[0].documentos[0]["tipo"] == "cdp"
    assert filas[0].campos_pendientes >= 1


def test_eliminar_un_analisis(repositorio, expediente_minimo) -> None:
    clave = repositorio.guardar(analisis_de_prueba(expediente_minimo))

    assert repositorio.eliminar(clave) is True
    assert repositorio.obtener(clave) is None
    assert repositorio.eliminar(clave) is False


def test_obtener_un_analisis_inexistente(repositorio) -> None:
    assert repositorio.obtener("00000000-0000-0000-0000-000000000000") is None


def test_los_precios_historicos_se_pueden_consultar(repositorio, expediente_minimo) -> None:
    from app.dominio.modelos import Cotizacion, ItemPrecio

    expediente_minimo.items = (
        ItemPrecio(
            numero=1,
            descripcion="Balón de voleibol profesional tamaño oficial",
            unidad="UND",
            cantidad=Decimal(2),
            cotizaciones=(Cotizacion("GyG", Decimal("430000")),),
            promedio_declarado=Decimal("440000"),
        ),
    )
    repositorio.guardar(analisis_de_prueba(expediente_minimo))

    encontrados = repositorio.precios_historicos("balón voleibol profesional")

    assert encontrados
    assert encontrados[0].valor == Decimal("440000")
    assert repositorio.precios_historicos("de la y") == ()


def test_el_repositorio_de_memoria_conserva_la_fecha_de_creacion(expediente_minimo) -> None:
    memoria = RepositorioMemoria()
    clave = memoria.guardar(analisis_de_prueba(expediente_minimo))
    creado = memoria.obtener(clave).creado

    memoria.guardar(analisis_de_prueba(expediente_minimo, identificador=clave))

    assert memoria.obtener(clave).creado == creado
    assert memoria.obtener(clave).actualizado >= creado


def test_el_repositorio_de_memoria_calcula_sin_cotizaciones(expediente_minimo) -> None:
    from app.dominio.modelos import ItemPrecio

    memoria = RepositorioMemoria()
    expediente_minimo.items = (ItemPrecio(numero=1, descripcion="Malla sin precio registrado"),)
    memoria.guardar(analisis_de_prueba(expediente_minimo))

    assert memoria.precios_historicos("malla sin precio") == ()


def test_postgres_informa_cuando_no_puede_conectar() -> None:
    repositorio = RepositorioPostgres(ConfiguracionPostgres(puerto=1))
    assert repositorio.disponible() is False
    with pytest.raises(RepositorioNoDisponible):
        repositorio.obtener("x")


def test_la_cadena_de_conexion_incluye_la_clave_solo_si_existe() -> None:
    sin_clave = ConfiguracionPostgres()
    con_clave = ConfiguracionPostgres(clave="secreta")
    assert "password" not in sin_clave.conninfo()
    assert "password=secreta" in con_clave.conninfo()
    assert "dbname=postgres" in con_clave.conninfo("postgres")


def test_sqlite_persiste_entre_instancias_y_soporta_backup_y_carpeta(
    tmp_path, expediente_minimo
) -> None:
    from app.adaptadores.repositorio_sqlite import RepositorioSqlite

    ruta_db = str(tmp_path / "datos" / "supervision.db")
    repo1 = RepositorioSqlite(ruta_db)
    repo1.preparar()
    assert repo1.disponible() is True

    clave = repo1.guardar(analisis_de_prueba(expediente_minimo))
    repo1.actualizar_carpeta("abc123", "MC-RS-CGAO-032-2026__abc123")

    # Nueva instancia simula reinicio completo de la aplicación.
    repo2 = RepositorioSqlite(ruta_db)
    recuperado = repo2.obtener_por_carpeta("MC-RS-CGAO-032-2026__abc123")
    assert recuperado is not None
    assert recuperado.identificador == clave

    ruta_copia = str(tmp_path / "copia.db")
    repo2.copia_seguridad_en(ruta_copia)
    repo2.eliminar(clave)
    assert repo2.obtener(clave) is None

    repo2.restaurar_desde(ruta_copia)
    assert repo2.obtener(clave) is not None


def test_organizar_carpeta_y_respaldos_verificados(tmp_path, expediente_minimo) -> None:
    import io
    import zipfile

    from app.adaptadores.repositorio_sqlite import RepositorioSqlite
    from app.servicios.respaldos import ServicioRespaldos

    almacen = tmp_path / "almacen"
    expedientes = Expedientes(raiz=str(almacen))
    exp_id = expedientes.crear()
    expedientes.guardar_carga(exp_id, "estudio.pdf", b"%PDF-1.4 contenido")

    organizada = expedientes.organizar_carpeta(exp_id, "MC-RS-CGAO-032/2026")
    assert organizada.startswith("MC-RS-CGAO-032-2026__")
    assert expedientes.existe(exp_id)
    assert expedientes.resolver_identificador(exp_id) == organizada
    assert len(expedientes.archivos(exp_id)) == 1
    assert organizada in expedientes.listar_carpetas()

    repo = RepositorioSqlite(str(tmp_path / "datos" / "supervision.db"))
    repo.preparar()
    analisis = analisis_de_prueba(expediente_minimo)
    analisis.metadatos["carpeta"] = organizada
    clave = repo.guardar(analisis)

    respaldos = ServicioRespaldos(raiz=str(tmp_path / "respaldos"), max_instantaneas=2)
    for _ in range(3):
        estado = respaldos.sincronizar(repo, expedientes, crear_instantanea_zip=True)
    assert estado["disponible"] is True
    assert len(estado["instantaneas"]) == 2

    zip_proyecto = respaldos.exportar_zip_proyecto(repo, expedientes)
    zip_contrato = respaldos.exportar_zip_contrato(
        repo.obtener(clave), expedientes.ruta(organizada)
    )

    # Limpia base y almacén, luego restaura desde el paquete del proyecto.
    repo.eliminar(clave)
    expedientes.eliminar(organizada)
    assert repo.listar() == ()
    assert expedientes.listar_carpetas() == ()

    resultado_proy = respaldos.restaurar_zip(zip_proyecto, repo, expedientes)
    assert resultado_proy["tipo"] == "proyecto"
    assert resultado_proy["contratos_restaurados"] == 1
    assert len(expedientes.archivos(organizada)) == 1

    # Restaura un contrato individual sobre un almacén limpio.
    repo.eliminar(clave)
    expedientes.eliminar(organizada)
    resultado_cto = respaldos.restaurar_zip(zip_contrato, repo, expedientes)
    assert resultado_cto["tipo"] == "contrato"
    assert repo.obtener(resultado_cto["analisis"]) is not None

    # Detecta manipulación de archivo frente a su huella SHA-256.
    bufer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zip_contrato), "r") as orig:
        with zipfile.ZipFile(bufer, "w") as alterado:
            for item in orig.infolist():
                datos = orig.read(item.filename)
                if item.filename.endswith("estudio.pdf"):
                    datos = b"%PDF-1.4 alterado"
                alterado.writestr(item.filename, datos)
    with pytest.raises(ValueError, match="SHA-256"):
        respaldos.restaurar_zip(bufer.getvalue(), repo, expedientes)


def test_el_respaldo_no_copia_los_temporales_ni_muere_si_un_archivo_desaparece(
    tmp_path, expediente_minimo
) -> None:
    """La copia caliente recorre el almacén vivo, que cambia mientras se copia.

    «guardar_inventario» escribe un «.tmp» y lo renombra enseguida, así que el recorrido podía
    listar un archivo que ya no estaba al abrirlo y «POST /api/respaldos/crear» respondía 500.
    El manifiesto y el paquete .zip ya saltaban los «.tmp»; la copia del árbol, no.
    """
    from app.adaptadores.repositorio_sqlite import RepositorioSqlite
    from app.servicios.respaldos import ServicioRespaldos, _copiar_si_cambia

    almacen = tmp_path / "almacen"
    expedientes = Expedientes(raiz=str(almacen))
    exp_id = expedientes.crear()
    expedientes.guardar_carga(exp_id, "estudio.pdf", b"%PDF-1.4 contenido")
    carpeta = expedientes.organizar_carpeta(exp_id, "MC-RS-CGAO-077/2026")

    repo = RepositorioSqlite(str(tmp_path / "datos" / "supervision.db"))
    repo.preparar()
    analisis = analisis_de_prueba(expediente_minimo)
    analisis.metadatos["carpeta"] = carpeta
    repo.guardar(analisis)

    # Un temporal a medio escribir, como el que deja el inventario de documentos.
    salidas = os.path.join(expedientes.ruta(carpeta), "salidas")
    os.makedirs(salidas, exist_ok=True)
    temporal = os.path.join(salidas, "inventario-documentos.json.4242.deadbeef.tmp")
    with open(temporal, "w", encoding="utf-8") as archivo:
        archivo.write("{}")

    respaldos = ServicioRespaldos(raiz=str(tmp_path / "respaldos"), max_instantaneas=2)
    estado = respaldos.sincronizar(repo, expedientes, crear_instantanea_zip=False)

    assert estado["disponible"] is True
    copiados = {
        os.path.relpath(os.path.join(raiz, nombre), respaldos.carpeta_actual).replace("\\", "/")
        for raiz, _, nombres in os.walk(respaldos.carpeta_actual)
        for nombre in nombres
    }
    assert not [c for c in copiados if c.endswith(".tmp")], copiados
    assert any(c.endswith("estudio.pdf") for c in copiados), copiados

    # El archivo que desaparece entre el recorrido y la copia se omite, no rompe el respaldo.
    destino = str(tmp_path / "copia" / "se-borro-en-el-camino.pdf")
    _copiar_si_cambia(str(almacen / "se-borro-en-el-camino.pdf"), destino)
    assert not os.path.exists(destino)


def test_respaldos_y_sqlite_cubren_bordes_y_errores(tmp_path, expediente_minimo) -> None:
    import io
    import json
    import sqlite3
    import zipfile

    from app.adaptadores.repositorio_sqlite import RepositorioSqlite
    from app.servicios.respaldos import ServicioRespaldos

    # Errores de SQLite y rutas vacías / corruptas
    repo_malo = RepositorioSqlite(str(tmp_path))  # apunta a un directorio, no a un archivo
    assert repo_malo.disponible() is False
    with pytest.raises(RepositorioNoDisponible):
        repo_malo.preparar()

    ruta_db = str(tmp_path / "datos" / "supervision.db")
    repo = RepositorioSqlite(ruta_db)
    repo.preparar()
    assert repo.obtener_por_carpeta("") is None
    assert repo.obtener_por_carpeta("inexistente") is None
    repo.actualizar_carpeta("", "otra")
    repo.actualizar_carpeta("a", "a")

    with pytest.raises(FileNotFoundError):
        repo.restaurar_desde(str(tmp_path / "no_existe.db"))

    corrupta = tmp_path / "corrupta.db"
    corrupta.write_bytes(b"esto no es sqlite")
    with pytest.raises(sqlite3.DatabaseError):
        repo.restaurar_desde(str(corrupta))

    # Respaldo con Memoria (rama analisis.json), IPC, plantilla y errores ZIP
    memoria = RepositorioMemoria()
    expedientes = Expedientes(raiz=str(tmp_path / "almacen"))
    carpeta = expedientes.crear()
    expedientes.guardar(carpeta, "cdp.pdf", b"%PDF-1.4")
    analisis = analisis_de_prueba(expediente_minimo)
    analisis.metadatos["carpeta"] = carpeta
    memoria.guardar(analisis)

    plantilla = tmp_path / "plantilla.docx"
    plantilla.write_bytes(b"PK\x03\x04plantilla")
    ipc = tmp_path / "ipc.csv"
    ipc.write_text("periodo,indice\n2026-01,100\n", encoding="utf-8")

    respaldos = ServicioRespaldos(raiz=str(tmp_path / "respaldos"))
    assert respaldos.estado()["disponible"] is False

    estado = respaldos.sincronizar(
        memoria,
        expedientes,
        ruta_plantilla=str(plantilla),
        ruta_ipc=str(ipc),
        crear_instantanea_zip=True,
    )
    assert estado["disponible"] is True
    # Segunda sincronización reutiliza archivos idénticos y limpia carpetas eliminadas.
    carpeta_extra = expedientes.crear()
    expedientes.guardar(carpeta_extra, "extra.pdf", b"%PDF-1.4")
    respaldos.sincronizar(memoria, expedientes)
    expedientes.eliminar(carpeta_extra)
    respaldos.sincronizar(memoria, expedientes)

    zip_mem = respaldos.exportar_zip_proyecto(
        memoria, expedientes, ruta_plantilla=str(plantilla), ruta_ipc=str(ipc)
    )
    memoria_dest = RepositorioMemoria()
    res_mem = respaldos.restaurar_zip(zip_mem, memoria_dest, Expedientes(raiz=str(tmp_path / "alm2")))
    assert res_mem["tipo"] == "proyecto"
    assert res_mem["contratos_restaurados"] == 1

    # Errores de validación al restaurar ZIP
    with pytest.raises(ValueError, match="vacío"):
        respaldos.restaurar_zip(b"", repo, expedientes)
    with pytest.raises(ValueError, match="ZIP válido"):
        respaldos.restaurar_zip(b"no-zip", repo, expedientes)

    for nombre_malo, patron in (
        ("../fuera.txt", "transversal"),
        ("/etc/passwd", "no permitida"),
    ):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(nombre_malo, "x")
        with pytest.raises(ValueError, match=patron):
            respaldos.restaurar_zip(buf.getvalue(), repo, expedientes)

    buf_sin_tipo = io.BytesIO()
    with zipfile.ZipFile(buf_sin_tipo, "w") as zf:
        zf.writestr("otro.txt", "hola")
    with pytest.raises(ValueError, match="no contiene un respaldo reconocido"):
        respaldos.restaurar_zip(buf_sin_tipo.getvalue(), repo, expedientes)

    buf_manifiesto_roto = io.BytesIO()
    with zipfile.ZipFile(buf_manifiesto_roto, "w") as zf:
        zf.writestr("manifiesto.json", "{no valido")
    with pytest.raises(ValueError, match="manifiesto"):
        respaldos.restaurar_zip(buf_manifiesto_roto.getvalue(), repo, expedientes)

    buf_faltante = io.BytesIO()
    with zipfile.ZipFile(buf_faltante, "w") as zf:
        zf.writestr(
            "manifiesto.json",
            json.dumps({"archivos": [{"ruta": "ausente.pdf", "sha256": "abc"}]}),
        )
    with pytest.raises(ValueError, match="Falta el archivo"):
        respaldos.restaurar_zip(buf_faltante.getvalue(), repo, expedientes)

    buf_contrato_roto = io.BytesIO()
    with zipfile.ZipFile(buf_contrato_roto, "w") as zf:
        zf.writestr("contrato.json", "{roto")
    with pytest.raises(ValueError, match="contrato.json"):
        respaldos.restaurar_zip(buf_contrato_roto.getvalue(), repo, expedientes)


# --------------------------------------------------------------------------------------
# Memoria de la Sección 7: almacén de soportes y persistencia de la bitácora
# --------------------------------------------------------------------------------------


def _bitacora_de_prueba():
    """Bitácora con un asiento, su advertencia y su archivo fuente."""
    from datetime import date

    from app.dominio.bitacora_modificaciones import registrar
    from app.dominio.modelos import (
        AccionBitacora,
        AdvertenciaModificacion,
        BitacoraModificaciones,
        CategoriaAdvertencia,
        EstadoAdvertencia,
        FacturaExpediente,
        FuenteModificacion,
        TipoFuenteModificacion,
        TipoModificacion,
    )

    advertencia = AdvertenciaModificacion(
        codigo="FACTURA-EXCEDE-VALOR",
        categoria=CategoriaAdvertencia.FACTURACION,
        severidad=Severidad.ALTA,
        mensaje="La facturación radicada supera el valor vigente del contrato.",
        estado=EstadoAdvertencia.ACEPTADA,
        nota_supervisor="Corresponde a otro contrato; ya se devolvió.",
        registrada=datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc),
    )
    return registrar(
        BitacoraModificaciones(),
        AccionBitacora.SOPORTE_AGREGADO,
        datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc),
        resumen="Se registró una factura de la modificación.",
        tipo=TipoModificacion.ADICION_VALOR,
        valor_modificacion=Decimal("935000"),
        advertencias=(advertencia,),
        fuentes=(
            FuenteModificacion(
                nombre="Factura FE-9001.xml",
                tipo=TipoFuenteModificacion.FACTURA,
                sha256="c" * 64,
                bytes=840,
                cargada=datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc),
                ruta_relativa="modificacion/Factura FE-9001.xml",
            ),
        ),
        facturas=(
            FacturaExpediente(
                numero="FE-9001", fecha=date(2026, 12, 5), valor=Decimal("99000000")
            ),
        ),
    )


def test_los_soportes_de_la_modificacion_no_entran_al_expediente(tmp_path) -> None:
    from app.servicios.ingesta import CARPETA_MODIFICACION, rutas_admitidas

    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()
    expedientes.guardar(identificador, "estudio.pdf", b"%PDF-1.4 contenido")

    relativa = expedientes.guardar_fuente_modificacion(
        identificador, "Solicitud materiales.xlsx", b"PK\x03\x04 libro"
    )
    assert relativa == os.path.join(CARPETA_MODIFICACION, "Solicitud materiales.xlsx")

    # El soporte queda guardado y localizable, pero fuera de la clasificación del contrato.
    guardados = expedientes.fuentes_modificacion(identificador)
    assert [os.path.basename(r) for r in guardados] == ["Solicitud materiales.xlsx"]
    assert [os.path.basename(r) for r in expedientes.archivos(identificador)] == [
        "estudio.pdf"
    ]
    admitidas = rutas_admitidas(expedientes.ruta(identificador))
    assert [os.path.basename(r) for r in admitidas] == ["estudio.pdf"]


def test_el_soporte_de_la_modificacion_no_se_sale_de_su_carpeta(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()

    relativa = expedientes.guardar_fuente_modificacion(
        identificador, "../../factura.pdf", b"%PDF-1.4 factura"
    )
    assert relativa.endswith("factura.pdf")
    ruta = os.path.join(expedientes.ruta(identificador), relativa)
    assert os.path.isfile(ruta)

    # Dos archivos con el mismo nombre no se sobrescriben.
    segunda = expedientes.guardar_fuente_modificacion(
        identificador, "factura.pdf", b"%PDF-1.4 otra"
    )
    assert segunda != relativa
    assert len(expedientes.fuentes_modificacion(identificador)) == 2


def test_un_soporte_vacio_o_de_otro_formato_no_se_guarda(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path))
    identificador = expedientes.crear()

    assert expedientes.guardar_fuente_modificacion(identificador, "vacio.pdf", b"") == ""
    assert (
        expedientes.guardar_fuente_modificacion(identificador, "nota.rtf", b"texto") == ""
    )
    assert expedientes.fuentes_modificacion(identificador) == ()


def test_sqlite_conserva_la_bitacora_y_agrega_la_columna_a_una_base_anterior(
    tmp_path, expediente_minimo
) -> None:
    import sqlite3

    from app.adaptadores.repositorio_sqlite import RepositorioSqlite

    ruta_db = str(tmp_path / "datos" / "supervision.db")
    repo = RepositorioSqlite(ruta_db)
    repo.preparar()

    # Simula una base creada antes de que existiera la bitácora.
    with sqlite3.connect(ruta_db) as conexion:
        conexion.execute("ALTER TABLE analisis DROP COLUMN bitacora")
        columnas = {
            fila[1] for fila in conexion.execute("PRAGMA table_info(analisis)").fetchall()
        }
    assert "bitacora" not in columnas

    repo.preparar()
    with sqlite3.connect(ruta_db) as conexion:
        columnas = {
            fila[1] for fila in conexion.execute("PRAGMA table_info(analisis)").fetchall()
        }
    assert "bitacora" in columnas

    analisis = analisis_de_prueba(expediente_minimo)
    analisis.bitacora = _bitacora_de_prueba()
    clave = repo.guardar(analisis)

    recuperado = RepositorioSqlite(ruta_db).obtener(clave)
    assert recuperado is not None
    assert len(recuperado.bitacora.asientos) == 1
    asiento = recuperado.bitacora.asientos[0]
    assert asiento.huella == analisis.bitacora.asientos[0].huella
    advertencia = recuperado.bitacora.advertencias[0]
    assert advertencia.estado.value == "aceptada"
    assert advertencia.nota_supervisor.startswith("Corresponde a otro contrato")
    assert recuperado.bitacora.fuentes[0].sha256 == "c" * 64


def test_la_bitacora_sobrevive_al_respaldo_y_a_la_restauracion(
    tmp_path, expediente_minimo
) -> None:
    from app.adaptadores.repositorio_sqlite import RepositorioSqlite
    from app.dominio.bitacora_modificaciones import verificar
    from app.servicios.respaldos import ServicioRespaldos

    ruta_db = str(tmp_path / "datos" / "supervision.db")
    repo = RepositorioSqlite(ruta_db)
    repo.preparar()
    analisis = analisis_de_prueba(expediente_minimo)
    analisis.bitacora = _bitacora_de_prueba()
    clave = repo.guardar(analisis)

    servicio = ServicioRespaldos(raiz=str(tmp_path / "respaldos"))
    paquete = servicio.exportar_zip_contrato(repo.obtener(clave))

    otra_db = str(tmp_path / "otros" / "supervision.db")
    repo_destino = RepositorioSqlite(otra_db)
    repo_destino.preparar()
    servicio.restaurar_zip(
        paquete, repo_destino, Expedientes(raiz=str(tmp_path / "almacen2"))
    )

    restaurado = repo_destino.obtener(clave)
    assert restaurado is not None
    assert len(restaurado.bitacora.asientos) == 1
    assert verificar(restaurado.bitacora) == ()
    assert restaurado.bitacora.advertencias[0].codigo == "FACTURA-EXCEDE-VALOR"


def test_contar_listar_completo_tamano_huerfanas_y_manifiesto_incremental(
    tmp_path, expediente_minimo, monkeypatch
) -> None:
    import json
    import stat

    from app.adaptadores.repositorio_sqlite import RepositorioSqlite
    from app.servicios import respaldos as mod_respaldos

    almacen = tmp_path / "almacen"
    expedientes = Expedientes(raiz=str(almacen))
    exp_activo = expedientes.crear()
    ruta_pdf = expedientes.guardar_carga(exp_activo, "estudio.pdf", b"%PDF-1.4 contenido")
    # Archivo con atributo solo lectura no debe impedir la eliminación en Windows.
    exp_ro = expedientes.crear()
    ruta_ro = expedientes.guardar_carga(exp_ro, "bloqueado.pdf", b"%PDF-1.4 solo lectura")
    os.chmod(ruta_ro[0], stat.S_IREAD)
    assert expedientes.eliminar(exp_ro) is True
    assert not expedientes.existe(exp_ro)

    exp_huerfana = expedientes.crear()
    expedientes.guardar_carga(exp_huerfana, "residual.xml", b"<Invoice/>")
    assert expedientes.tamano_carpeta(exp_activo) == len(b"%PDF-1.4 contenido")
    assert expedientes.tamano_carpeta("inexistente") == 0

    huerfanas = expedientes.carpetas_huerfanas({exp_activo})
    assert [h["carpeta"] for h in huerfanas] == [exp_huerfana]
    assert huerfanas[0]["archivos"] == 1

    repo = RepositorioSqlite(str(tmp_path / "datos" / "supervision.db"))
    repo.preparar()
    for indice in range(55):
        item = analisis_de_prueba(expediente_minimo)
        item.numero_proceso = f"PROC-{indice:03d}"
        item.metadatos["carpeta"] = exp_activo if indice == 0 else ""
        repo.guardar(item)

    assert repo.contar() == 55
    assert len(repo.listar()) == 50
    assert len(repo.listar(limite=0)) == 55

    memoria = RepositorioMemoria()
    m1 = analisis_de_prueba(expediente_minimo)
    m1.numero_proceso = "MEM-1"
    m2 = analisis_de_prueba(expediente_minimo)
    m2.numero_proceso = "MEM-2"
    memoria.guardar(m1)
    memoria.guardar(m2)
    assert memoria.contar() == 2
    assert len(memoria.listar(limite=0)) == 2

    servicio = mod_respaldos.ServicioRespaldos(raiz=str(tmp_path / "respaldos"))
    servicio.sincronizar(repo, expedientes)
    ruta_manifiesto = os.path.join(servicio.carpeta_actual, "manifiesto.json")
    with open(ruta_manifiesto, encoding="utf-8") as archivo:
        manifiesto = json.load(archivo)
    assert manifiesto["total_contratos"] == 55
    assert any("mtime_ns" in entry for entry in manifiesto["archivos"])

    # En la segunda sincronización sin cambios, los archivos del expediente no se rehashean.
    llamadas: list[str] = []
    original_sha = mod_respaldos.sha256_archivo

    def contar_sha(ruta: str) -> str:
        llamadas.append(os.path.basename(ruta))
        return original_sha(ruta)

    monkeypatch.setattr(mod_respaldos, "sha256_archivo", contar_sha)
    servicio.sincronizar(repo, expedientes)
    assert "estudio.pdf" not in llamadas
    assert "supervision.db" in llamadas
    assert os.path.isfile(ruta_pdf[0])


def test_eliminar_y_limpiar_fuentes_modificacion_no_toca_expediente_principal(tmp_path) -> None:
    expedientes = Expedientes(raiz=str(tmp_path / "almacen"))
    carpeta = expedientes.crear()
    expedientes.guardar_carga(carpeta, "contrato.pdf", b"%PDF-1.4 principal")
    rel_1 = expedientes.guardar_fuente_modificacion(carpeta, "soporte_1.pdf", b"%PDF-1.4 uno")
    rel_2 = expedientes.guardar_fuente_modificacion(carpeta, "soporte_2.xlsx", b"PK\x03\x04 dos")

    assert rel_1.endswith("soporte_1.pdf")
    assert rel_2.endswith("soporte_2.xlsx")
    assert len(expedientes.fuentes_modificacion(carpeta)) == 2

    # No permite eliminar archivos del expediente principal ni con traversal
    assert expedientes.eliminar_fuente_modificacion(carpeta, "../fuentes/contrato.pdf") == ""
    assert expedientes.eliminar_fuente_modificacion(carpeta, "contrato.pdf") == ""
    assert len(expedientes.archivos(carpeta)) == 1

    # Elimina solo el soporte indicado
    assert expedientes.eliminar_fuente_modificacion(carpeta, rel_1) == "soporte_1.pdf"
    assert [os.path.basename(r) for r in expedientes.fuentes_modificacion(carpeta)] == [
        "soporte_2.xlsx"
    ]

    # Limpia los soportes restantes sin afectar el contrato principal
    assert expedientes.limpiar_fuentes_modificacion(carpeta) == ("soporte_2.xlsx",)
    assert expedientes.fuentes_modificacion(carpeta) == ()
    assert len(expedientes.archivos(carpeta)) == 1


def test_sqlite_agrega_usuario_id_e_indice_a_una_base_anterior(tmp_path) -> None:
    import sqlite3

    from app.adaptadores.repositorio_sqlite import RepositorioSqlite

    ruta_db = str(tmp_path / "datos" / "supervision.db")
    os.makedirs(os.path.dirname(ruta_db), exist_ok=True)
    with sqlite3.connect(ruta_db) as conexion:
        conexion.execute(
            """
            CREATE TABLE analisis (
                id TEXT PRIMARY KEY,
                numero_proceso TEXT NOT NULL DEFAULT '',
                objeto TEXT NOT NULL DEFAULT '',
                estado TEXT NOT NULL DEFAULT 'analizado',
                carpeta TEXT NOT NULL DEFAULT '',
                creado TEXT NOT NULL,
                actualizado TEXT NOT NULL,
                valor_adjudicado TEXT,
                expediente TEXT NOT NULL,
                informe TEXT NOT NULL,
                hallazgos TEXT NOT NULL DEFAULT '[]',
                sintesis TEXT NOT NULL DEFAULT '',
                metadatos TEXT NOT NULL DEFAULT '{}'
            )
            """
        )

    repo = RepositorioSqlite(ruta_db)
    repo.preparar()

    with sqlite3.connect(ruta_db) as conexion:
        columnas = {
            fila[1] for fila in conexion.execute("PRAGMA table_info(analisis)").fetchall()
        }
        indices = {
            fila[1] for fila in conexion.execute("PRAGMA index_list(analisis)").fetchall()
        }
    assert {"usuario_id", "bitacora"}.issubset(columnas)
    assert "analisis_usuario_idx" in indices


def test_configuracion_postgres_desde_database_url(monkeypatch) -> None:
    from urllib.parse import quote

    from app import config

    clave = "cl@ve 1"
    cfg = ConfiguracionPostgres.desde_url(
        f"postgresql://app_user:{quote(clave)}@postgres-coolify:5432/supervision_prod?sslmode=require"
    )
    assert cfg.host == "postgres-coolify"
    assert cfg.puerto == 5432
    assert cfg.base == "supervision_prod"
    assert cfg.usuario == "app_user"
    assert cfg.clave == clave
    conninfo = cfg.conninfo()
    assert "host=postgres-coolify" in conninfo
    assert "port=5432" in conninfo
    assert "dbname=supervision_prod" in conninfo
    assert "user=app_user" in conninfo
    assert "sslmode=require" in conninfo

    cfg_postgres = ConfiguracionPostgres.desde_url("postgres://pg/otra_base")
    assert cfg_postgres.puerto == 5432
    assert cfg_postgres.base == "otra_base"

    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@db-ext:5433/contratos")
    monkeypatch.delenv("SUPERVISION_MOTOR_BD", raising=False)
    cargada = config.cargar()
    assert cargada.motor_bd == "postgres"
    assert cargada.postgres().host == "db-ext"
    assert cargada.postgres().puerto == 5433
    assert cargada.postgres().base == "contratos"

    for invalida in ("", "mysql://u:p@host/db", "postgresql:///sin_host"):
        with pytest.raises(ValueError):
            ConfiguracionPostgres.desde_url(invalida)

