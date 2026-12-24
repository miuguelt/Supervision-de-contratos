"""Repositorio en memoria.

Es el respaldo cuando PostgreSQL no está disponible: la aplicación sigue analizando y
generando informes, pero el histórico se pierde al cerrar el servidor. La interfaz lo avisa,
porque un histórico que desaparece sin decirlo sería peor que no tenerlo.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal

from app.dominio.destino_carga import (
    CandidatoFusion,
    elegir_principal_fusion,
    proceso_comparable,
)
from app.dominio.normalizacion import sin_tildes
from app.dominio.tramite_pago import PerfilSupervisor
from app.puertos.autenticacion import EventoAuditoria, RolUsuario, Usuario
from app.puertos.repositorio import (
    AnalisisGuardado,
    CacheLecturaDocumento,
    ColaboradorContrato,
    ConflictoVersion,
    EntradaIndiceDocumento,
    PrecioHistorico,
    ResultadoMigracionDuplicados,
    ResumenAnalisis,
    SolicitudAccesoContrato,
)


class RepositorioMemoria:
    """Almacena los análisis del proceso en ejecución."""

    def __init__(self) -> None:
        self._analisis: dict[str, AnalisisGuardado] = {}
        self._archivados: set[str] = set()
        self._colaboradores: dict[tuple[str, str], ColaboradorContrato] = {}
        self._solicitudes: dict[str, SolicitudAccesoContrato] = {}
        self._indice_docs: dict[tuple[str, str], EntradaIndiceDocumento] = {}
        self._cache_lectura: dict[tuple[str, int], CacheLecturaDocumento] = {}
        self._usuarios: dict[str, Usuario] = {}
        self._claves_usuarios: dict[str, str] = {}
        self._auditoria: list[EventoAuditoria] = []
        self._perfiles_supervisor: dict[str, PerfilSupervisor] = {}

    def preparar(self) -> None:
        """No hay esquema que crear."""

    def disponible(self) -> bool:
        return True

    def guardar(self, analisis: AnalisisGuardado, version_esperada: int | None = None) -> str:
        identificador = analisis.identificador
        if not identificador and analisis.numero_proceso:
            identificador = next(
                (
                    clave
                    for clave, guardado in self._analisis.items()
                    if clave not in self._archivados
                    and guardado.numero_proceso == analisis.numero_proceso
                ),
                "",
            )
        if not identificador:
            identificador = str(uuid.uuid4())

        ahora = datetime.now(timezone.utc)
        anterior = self._analisis.get(identificador)
        if anterior is not None:
            version_actual = int(anterior.version or 1)
            if version_esperada is not None and version_actual != int(version_esperada):
                raise ConflictoVersion(identificador, version_actual, int(version_esperada))
            analisis.version = version_actual + 1
            analisis.usuario_id = anterior.usuario_id or analisis.usuario_id
        else:
            analisis.version = 1
        analisis.identificador = identificador
        analisis.creado = anterior.creado if anterior else ahora
        analisis.actualizado = ahora
        self._analisis[identificador] = analisis
        return identificador

    def obtener(self, identificador: str) -> AnalisisGuardado | None:
        return self._analisis.get(identificador)

    def obtener_por_carpeta(self, carpeta: str) -> AnalisisGuardado | None:
        if not carpeta:
            return None
        coincidencias = [
            a
            for a in self._analisis.values()
            if str(a.metadatos.get("carpeta") or "") == carpeta
        ]
        if not coincidencias:
            return None
        coincidencias.sort(key=lambda a: a.actualizado, reverse=True)
        return coincidencias[0]

    def obtener_por_token_entrega(self, token: str) -> AnalisisGuardado | None:
        limpio = token.strip()
        if not limpio:
            return None
        for analisis in self._analisis.values():
            if (
                analisis.verificacion_entrega.enlace_publico_activo
                and analisis.verificacion_entrega.token_publico == limpio
            ):
                return analisis
        return None

    def contar(self) -> int:
        return sum(1 for k in self._analisis if k not in self._archivados)

    def listar(
        self, limite: int = 50, usuario_id: str | None = None
    ) -> tuple[ResumenAnalisis, ...]:
        activos = [a for k, a in self._analisis.items() if k not in self._archivados]
        valores = (
            [
                a
                for a in activos
                if a.usuario_id == usuario_id or (a.identificador, usuario_id) in self._colaboradores
            ]
            if usuario_id is not None
            else activos
        )
        ordenados = sorted(valores, key=lambda a: a.actualizado, reverse=True)
        if limite > 0:
            ordenados = ordenados[:limite]
        resumenes: list[ResumenAnalisis] = []
        for a in ordenados:
            documentos = tuple(
                {"nombre": d.nombre, "tipo": d.tipo.value}
                for d in a.expediente.documentos
            )
            numero_contrato = a.informe.numero_contrato.valor.strip()
            contratista = (
                a.informe.contratista.valor.strip()
                or a.expediente.adjudicatario.strip()
            )
            estado = str(a.metadatos.get("estado") or "analizado")
            pendientes = len(a.informe.pendientes()) if estado != "cargado" else 0
            resumenes.append(
                ResumenAnalisis(
                    identificador=a.identificador,
                    numero_proceso=a.numero_proceso,
                    objeto=a.objeto,
                    actualizado=a.actualizado,
                    hallazgos_altos=sum(1 for h in a.hallazgos if h.severidad.value == "alta"),
                    valor_adjudicado=a.expediente.valor_adjudicado,
                    numero_contrato=numero_contrato,
                    contratista=contratista,
                    total_documentos=len(documentos),
                    documentos=documentos,
                    campos_pendientes=pendientes,
                    carpeta=a.metadatos.get("carpeta", ""),
                    estado=estado,
                    usuario_id=a.usuario_id,
                    version=int(a.version or 1),
                    rol_acceso=(
                        "propietario"
                        if usuario_id is None or a.usuario_id == usuario_id
                        else "colaborador"
                    ),
                    total_colaboradores=1
                    + sum(1 for aid, _ in self._colaboradores if aid == a.identificador),
                )
            )
        return tuple(resumenes)

    def eliminar(self, identificador: str) -> bool:
        return self._analisis.pop(identificador, None) is not None

    def precios_historicos(
        self, descripcion: str, limite: int = 20
    ) -> tuple[PrecioHistorico, ...]:
        claves = {
            p for p in sin_tildes(descripcion).lower().split() if len(p) > 3
        }
        if not claves:
            return ()
        encontrados: list[PrecioHistorico] = []
        for analisis in self._analisis.values():
            for item in analisis.expediente.items:
                texto = sin_tildes(item.descripcion).lower()
                if not any(clave in texto for clave in claves):
                    continue
                valor = item.promedio_declarado
                if valor is None and item.cotizaciones:
                    valor = sum((c.valor for c in item.cotizaciones), Decimal(0)) / Decimal(
                        len(item.cotizaciones)
                    )
                if valor is None:
                    continue
                encontrados.append(
                    PrecioHistorico(
                        numero_proceso=analisis.numero_proceso,
                        descripcion=item.descripcion,
                        unidad=item.unidad,
                        cantidad=item.cantidad,
                        valor=valor,
                        fecha=analisis.actualizado,
                    )
                )
        encontrados.sort(key=lambda p: p.fecha, reverse=True)
        return tuple(encontrados[:limite])

    def registrar_o_actualizar_usuario(
        self,
        *,
        google_sub: str,
        correo: str,
        nombre: str,
        rol_predeterminado: RolUsuario = "supervisor",
    ) -> Usuario:
        correo_norm = correo.strip().lower()
        ahora = datetime.now(timezone.utc)
        existente = next(
            (u for u in self._usuarios.values() if u.google_sub == google_sub),
            None,
        )
        if existente is not None:
            rol_final: RolUsuario = (
                "coordinacion"
                if rol_predeterminado == "coordinacion" or existente.rol == "coordinacion"
                else "supervisor"
            )
            nombre_previo = existente.nombre.strip()
            nombre_limpio = nombre.strip()
            nombre_final = (
                nombre_previo
                if nombre_previo and (not nombre_limpio or nombre_limpio.lower() == correo_norm)
                else (nombre_limpio or nombre_previo or correo_norm)
            )
            actualizado = Usuario(
                identificador=existente.identificador,
                google_sub=google_sub,
                correo=correo_norm,
                nombre=nombre_final,
                rol=rol_final,
                creado=existente.creado,
                ultimo_acceso=ahora,
                acepto_datos_en=existente.acepto_datos_en,
                version_politica=existente.version_politica,
                origen=existente.origen,
            )
            self._usuarios[actualizado.identificador] = actualizado
            return actualizado

        por_correo = next(
            (u for u in self._usuarios.values() if u.correo.strip().lower() == correo_norm),
            None,
        )
        if por_correo is not None:
            if not por_correo.google_sub.startswith("local:"):
                raise ValueError("El correo ya está asociado a otra cuenta de Google.")
            rol_final = (
                "coordinacion"
                if rol_predeterminado == "coordinacion" or por_correo.rol == "coordinacion"
                else "supervisor"
            )
            nombre_previo = por_correo.nombre.strip()
            nombre_limpio = nombre.strip()
            nombre_final = (
                nombre_previo
                if nombre_previo and (not nombre_limpio or nombre_limpio.lower() == correo_norm)
                else (nombre_limpio or nombre_previo or correo_norm)
            )
            vinculado = Usuario(
                identificador=por_correo.identificador,
                google_sub=google_sub,
                correo=correo_norm,
                nombre=nombre_final,
                rol=rol_final,
                creado=por_correo.creado,
                ultimo_acceso=ahora,
                acepto_datos_en=por_correo.acepto_datos_en,
                version_politica=por_correo.version_politica,
                origen="google",
            )
            self._usuarios[vinculado.identificador] = vinculado
            self._claves_usuarios.pop(vinculado.identificador, None)
            return vinculado

        nuevo = Usuario(
            identificador=str(uuid.uuid4()),
            google_sub=google_sub,
            correo=correo_norm,
            nombre=nombre,
            rol=rol_predeterminado,
            creado=ahora,
            ultimo_acceso=ahora,
            origen="google",
        )
        self._usuarios[nuevo.identificador] = nuevo
        return nuevo

    def obtener_usuario(self, usuario_id: str) -> Usuario | None:
        return self._usuarios.get(usuario_id)

    def crear_usuario_local(
        self,
        *,
        correo: str,
        nombre: str,
        clave_hash: str,
        rol: RolUsuario = "supervisor",
        acepto_datos_en: datetime | None = None,
        version_politica: str = "",
    ) -> Usuario:
        correo_norm = correo.strip().lower()
        if any(u.correo.strip().lower() == correo_norm for u in self._usuarios.values()):
            raise ValueError("Ya existe una cuenta registrada con ese correo electrónico.")
        ahora = datetime.now(timezone.utc)
        nuevo_id = str(uuid.uuid4())
        nuevo = Usuario(
            identificador=nuevo_id,
            google_sub=f"local:{nuevo_id}",
            correo=correo_norm,
            nombre=nombre.strip(),
            rol=rol,
            creado=ahora,
            ultimo_acceso=ahora,
            acepto_datos_en=acepto_datos_en,
            version_politica=version_politica,
            origen="local",
        )
        self._usuarios[nuevo_id] = nuevo
        self._claves_usuarios[nuevo_id] = clave_hash
        return nuevo

    def obtener_usuario_por_correo(self, correo: str) -> Usuario | None:
        correo_norm = correo.strip().lower()
        return next(
            (u for u in self._usuarios.values() if u.correo.strip().lower() == correo_norm),
            None,
        )

    def obtener_clave_hash_usuario(self, usuario_id: str) -> str:
        return self._claves_usuarios.get(usuario_id, "")

    def registrar_ultimo_acceso(self, usuario_id: str, fecha: datetime) -> Usuario | None:
        existente = self._usuarios.get(usuario_id)
        if existente is None:
            return None
        actualizado = Usuario(
            identificador=existente.identificador,
            google_sub=existente.google_sub,
            correo=existente.correo,
            nombre=existente.nombre,
            rol=existente.rol,
            creado=existente.creado,
            ultimo_acceso=fecha,
            acepto_datos_en=existente.acepto_datos_en,
            version_politica=existente.version_politica,
            origen=existente.origen,
        )
        self._usuarios[usuario_id] = actualizado
        return actualizado

    def listar_usuarios(self, limite: int = 200) -> tuple[Usuario, ...]:
        ordenados = sorted(self._usuarios.values(), key=lambda u: u.creado, reverse=True)
        return tuple(ordenados[:limite]) if limite > 0 else tuple(ordenados)

    def actualizar_rol_usuario(self, usuario_id: str, rol: RolUsuario) -> Usuario | None:
        existente = self._usuarios.get(usuario_id)
        if existente is None:
            return None
        actualizado = Usuario(
            identificador=existente.identificador,
            google_sub=existente.google_sub,
            correo=existente.correo,
            nombre=existente.nombre,
            rol=rol,
            creado=existente.creado,
            ultimo_acceso=existente.ultimo_acceso,
            acepto_datos_en=existente.acepto_datos_en,
            version_politica=existente.version_politica,
            origen=existente.origen,
        )
        self._usuarios[usuario_id] = actualizado
        return actualizado

    def registrar_aceptacion_datos(
        self,
        usuario_id: str,
        version_politica: str,
        fecha: datetime,
    ) -> Usuario | None:
        existente = self._usuarios.get(usuario_id)
        if existente is None:
            return None
        actualizado = Usuario(
            identificador=existente.identificador,
            google_sub=existente.google_sub,
            correo=existente.correo,
            nombre=existente.nombre,
            rol=existente.rol,
            creado=existente.creado,
            ultimo_acceso=existente.ultimo_acceso,
            acepto_datos_en=fecha,
            version_politica=version_politica,
            origen=existente.origen,
        )
        self._usuarios[usuario_id] = actualizado
        return actualizado

    def registrar_auditoria(self, evento: EventoAuditoria) -> None:
        self._auditoria.append(evento)

    def listar_auditoria(self, limite: int = 100) -> tuple[EventoAuditoria, ...]:
        ordenados = sorted(self._auditoria, key=lambda e: e.creado, reverse=True)
        return tuple(ordenados[:limite]) if limite > 0 else tuple(ordenados)

    def obtener_perfil_supervisor(self, usuario_id: str) -> PerfilSupervisor | None:
        clave = (usuario_id or "__local__").strip() or "__local__"
        return self._perfiles_supervisor.get(clave)

    def guardar_perfil_supervisor(
        self, usuario_id: str, perfil: PerfilSupervisor
    ) -> PerfilSupervisor:
        clave = (usuario_id or "__local__").strip() or "__local__"
        self._perfiles_supervisor[clave] = perfil
        return perfil

    def agregar_colaborador(
        self,
        *,
        analisis_id: str,
        usuario_id: str,
        rol: str = "colaborador",
        origen_vinculo: str = "automatico_sha256",
        agregado_por: str = "",
    ) -> ColaboradorContrato:
        clave = (analisis_id, usuario_id)
        existente = self._colaboradores.get(clave)
        ahora = datetime.now(timezone.utc)
        u = self._usuarios.get(usuario_id)
        colab = ColaboradorContrato(
            analisis_id=analisis_id,
            usuario_id=usuario_id,
            rol=rol,
            origen_vinculo=existente.origen_vinculo if existente else origen_vinculo,
            agregado_por=existente.agregado_por if existente else agregado_por,
            creado=existente.creado if existente else ahora,
            correo=u.correo if u else "",
            nombre=u.nombre if u else "",
        )
        self._colaboradores[clave] = colab
        return colab

    def listar_colaboradores(self, analisis_id: str) -> tuple[ColaboradorContrato, ...]:
        items = [c for (aid, _), c in self._colaboradores.items() if aid == analisis_id]
        items.sort(key=lambda c: c.creado)
        return tuple(items)

    def retirar_colaborador(self, analisis_id: str, usuario_id: str) -> bool:
        return self._colaboradores.pop((analisis_id, usuario_id), None) is not None

    def usuario_tiene_acceso(self, analisis_id: str, usuario_id: str) -> bool:
        analisis = self._analisis.get(analisis_id)
        if analisis is None or analisis_id in self._archivados or not usuario_id:
            return False
        return (
            analisis.usuario_id == usuario_id
            or (analisis_id, usuario_id) in self._colaboradores
        )

    def crear_solicitud_acceso(
        self,
        *,
        analisis_id: str,
        solicitante_id: str,
        evidencia_resumen: str,
        documentos_coincidentes: int,
    ) -> SolicitudAccesoContrato:
        for s in self._solicitudes.values():
            if (
                s.analisis_id == analisis_id
                and s.solicitante_id == solicitante_id
                and s.estado == "pendiente"
            ):
                return s
        a = self._analisis.get(analisis_id)
        u = self._usuarios.get(solicitante_id)
        solicitud = SolicitudAccesoContrato(
            identificador=str(uuid.uuid4()),
            analisis_id=analisis_id,
            solicitante_id=solicitante_id,
            estado="pendiente",
            evidencia_resumen=evidencia_resumen,
            documentos_coincidentes=documentos_coincidentes,
            creado=datetime.now(timezone.utc),
            numero_proceso=a.numero_proceso if a else "",
            solicitante_correo=u.correo if u else "",
            solicitante_nombre=u.nombre if u else "",
        )
        self._solicitudes[solicitud.identificador] = solicitud
        return solicitud

    def listar_solicitudes_acceso(
        self,
        usuario_id: str,
        es_coordinacion: bool = False,
        solo_pendientes: bool = True,
    ) -> tuple[SolicitudAccesoContrato, ...]:
        salida: list[SolicitudAccesoContrato] = []
        for s in self._solicitudes.values():
            if solo_pendientes and s.estado != "pendiente":
                continue
            a = self._analisis.get(s.analisis_id)
            if not es_coordinacion and (a is None or a.usuario_id != usuario_id):
                continue
            u = self._usuarios.get(s.solicitante_id)
            salida.append(
                SolicitudAccesoContrato(
                    identificador=s.identificador,
                    analisis_id=s.analisis_id,
                    solicitante_id=s.solicitante_id,
                    estado=s.estado,
                    evidencia_resumen=s.evidencia_resumen,
                    documentos_coincidentes=s.documentos_coincidentes,
                    creado=s.creado,
                    revisado_por=s.revisado_por,
                    revisado_en=s.revisado_en,
                    numero_proceso=a.numero_proceso if a else s.numero_proceso,
                    solicitante_correo=u.correo if u else s.solicitante_correo,
                    solicitante_nombre=u.nombre if u else s.solicitante_nombre,
                )
            )
        salida.sort(key=lambda s: s.creado, reverse=True)
        return tuple(salida)

    def resolver_solicitud_acceso(
        self,
        solicitud_id: str,
        estado: str,
        revisado_por: str,
    ) -> SolicitudAccesoContrato | None:
        s = self._solicitudes.get(solicitud_id)
        if s is None or s.estado != "pendiente" or estado not in {"aprobada", "rechazada"}:
            return None
        actualizada = SolicitudAccesoContrato(
            identificador=s.identificador,
            analisis_id=s.analisis_id,
            solicitante_id=s.solicitante_id,
            estado=estado,
            evidencia_resumen=s.evidencia_resumen,
            documentos_coincidentes=s.documentos_coincidentes,
            creado=s.creado,
            revisado_por=revisado_por,
            revisado_en=datetime.now(timezone.utc),
            numero_proceso=s.numero_proceso,
            solicitante_correo=s.solicitante_correo,
            solicitante_nombre=s.solicitante_nombre,
        )
        self._solicitudes[solicitud_id] = actualizada
        if estado == "aprobada":
            self.agregar_colaborador(
                analisis_id=s.analisis_id,
                usuario_id=s.solicitante_id,
                rol="colaborador",
                origen_vinculo="solicitud_aprobada",
                agregado_por=revisado_por,
            )
        return actualizada

    def registrar_documentos_indice(
        self, analisis_id: str, entradas: Sequence[EntradaIndiceDocumento]
    ) -> None:
        for e in entradas:
            clave = (analisis_id, e.sha256.lower())
            previa = self._indice_docs.get(clave)
            tipo = (
                e.tipo_documento
                if e.tipo_documento != "desconocido" or previa is None
                else previa.tipo_documento
            )
            self._indice_docs[clave] = EntradaIndiceDocumento(
                analisis_id=analisis_id,
                sha256=e.sha256.lower(),
                nombre_archivo=e.nombre_archivo,
                ruta_relativa=e.ruta_relativa,
                tamano_bytes=e.tamano_bytes,
                tipo_documento=tipo,
                subido_por=e.subido_por,
                creado=previa.creado if previa else datetime.now(timezone.utc),
            )

    def buscar_contratos_por_sha256(
        self, hashes: Sequence[str], numero_proceso: str = ""
    ) -> tuple[dict[str, object], ...]:
        conjunto = {h.strip().lower() for h in hashes if h and h.strip()}
        proceso = proceso_comparable(numero_proceso)
        if not conjunto and not proceso:
            return ()
        salida: list[dict[str, object]] = []
        for aid, a in self._analisis.items():
            if aid in self._archivados:
                continue
            existentes = {h for (doc_aid, h) in self._indice_docs if doc_aid == aid}
            coincidentes = sorted(conjunto & existentes)
            mismo_proceso = bool(proceso and proceso_comparable(a.numero_proceso) == proceso)
            if not mismo_proceso and not coincidentes:
                continue
            salida.append(
                {
                    "identificador": aid,
                    "usuario_id": a.usuario_id,
                    "numero_proceso": a.numero_proceso,
                    "actualizado": a.actualizado,
                    "total_documentos_contrato": len(existentes),
                    "coincidencias": len(coincidentes),
                    "hashes_coincidentes": coincidentes,
                }
            )
        return tuple(salida)

    def obtener_cache_lectura(
        self, sha256: str, version_extractor: int
    ) -> CacheLecturaDocumento | None:
        return self._cache_lectura.get((sha256.lower(), int(version_extractor)))

    def guardar_cache_lectura(self, entrada: CacheLecturaDocumento) -> None:
        self._cache_lectura[(entrada.sha256.lower(), int(entrada.version_extractor))] = entrada

    def fusionar_duplicados(self) -> ResultadoMigracionDuplicados:
        from collections import defaultdict

        grupos: dict[str, list[AnalisisGuardado]] = defaultdict(list)
        for aid, a in self._analisis.items():
            if aid in self._archivados or not a.numero_proceso:
                continue
            clave = proceso_comparable(a.numero_proceso)
            if clave:
                grupos[clave].append(a)
        detalles: list[dict[str, str]] = []
        duplicados = 0
        ahora = datetime.now(timezone.utc)
        grupos_dup = {k: v for k, v in grupos.items() if len(v) > 1}
        for clave_proc, grupo in grupos_dup.items():
            candidatos = [
                CandidatoFusion(
                    identificador=a.identificador,
                    campos_informe_llenos=len(a.informe.obligaciones),
                    total_documentos=len(a.expediente.documentos),
                    tiene_trabajo_propio=(
                        str(a.metadatos.get("estado") or "") not in ("", "cargado")
                        or bool(a.bitacora.asientos or a.bitacora.advertencias or a.bitacora.fuentes)
                        or bool(
                            a.verificacion_entrega.elementos
                            or a.verificacion_entrega.recibidas
                            or a.verificacion_entrega.token_publico
                            or a.verificacion_entrega.enlace_publico_activo
                            or a.verificacion_entrega.cerrada
                        )
                        or bool(
                            a.gestion_pagos.tramites
                            or a.gestion_pagos.validaciones_prefactura
                            or a.gestion_pagos.siif_registrado_supervisor
                        )
                    ),
                    actualizado=a.actualizado,
                    tiene_edicion_guardada=(
                        str(a.metadatos.get("estado") or "") == "informe_guardado"
                        or bool(a.bitacora.asientos or a.bitacora.advertencias or a.bitacora.fuentes)
                        or bool(
                            a.gestion_pagos.tramites
                            or a.gestion_pagos.validaciones_prefactura
                            or a.gestion_pagos.siif_registrado_supervisor
                        )
                        or bool(
                            a.verificacion_entrega.recibidas
                            or a.verificacion_entrega.token_publico
                            or a.verificacion_entrega.enlace_publico_activo
                            or a.verificacion_entrega.cerrada
                        )
                    ),
                )
                for a in grupo
            ]
            principal_id = elegir_principal_fusion(candidatos)
            principal = next(a for a in grupo if a.identificador == principal_id)
            for dup in grupo:
                if dup.identificador == principal_id:
                    continue
                if dup.usuario_id and dup.usuario_id != principal.usuario_id:
                    self.agregar_colaborador(
                        analisis_id=principal_id,
                        usuario_id=dup.usuario_id,
                        origen_vinculo="migracion_duplicado",
                        agregado_por="sistema",
                    )
                for colab in self.listar_colaboradores(dup.identificador):
                    self.agregar_colaborador(
                        analisis_id=principal_id,
                        usuario_id=colab.usuario_id,
                        rol=colab.rol,
                        origen_vinculo="migracion_duplicado",
                        agregado_por=colab.agregado_por,
                    )
                for (aid, h), ent in list(self._indice_docs.items()):
                    if aid == dup.identificador and (principal_id, h) not in self._indice_docs:
                        self._indice_docs[(principal_id, h)] = EntradaIndiceDocumento(
                            analisis_id=principal_id,
                            sha256=h,
                            nombre_archivo=ent.nombre_archivo,
                            ruta_relativa=ent.ruta_relativa,
                            tamano_bytes=ent.tamano_bytes,
                            tipo_documento=ent.tipo_documento,
                            subido_por=ent.subido_por,
                            creado=ent.creado,
                        )
                self._archivados.add(dup.identificador)
                self.registrar_auditoria(
                    EventoAuditoria(
                        identificador=str(uuid.uuid4()),
                        usuario_id="sistema",
                        accion="fusionar_duplicado",
                        recurso_tipo="analisis",
                        recurso_id=dup.identificador,
                        propietario_id=principal.usuario_id,
                        detalle=f"Duplicado de {clave_proc} fusionado en {principal_id}.",
                        creado=ahora,
                    )
                )
                duplicados += 1
                detalles.append(
                    {
                        "numero_proceso": clave_proc,
                        "principal_id": principal_id,
                        "archivado_id": dup.identificador,
                    }
                )
        return ResultadoMigracionDuplicados(
            grupos_procesados=len(grupos_dup),
            duplicados_archivados=duplicados,
            detalles=tuple(detalles),
        )
