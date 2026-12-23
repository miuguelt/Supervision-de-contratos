"""Repositorio en memoria.

Es el respaldo cuando PostgreSQL no está disponible: la aplicación sigue analizando y
generando informes, pero el histórico se pierde al cerrar el servidor. La interfaz lo avisa,
porque un histórico que desaparece sin decirlo sería peor que no tenerlo.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from app.dominio.normalizacion import sin_tildes
from app.dominio.tramite_pago import PerfilSupervisor
from app.puertos.autenticacion import EventoAuditoria, RolUsuario, Usuario
from app.puertos.repositorio import AnalisisGuardado, PrecioHistorico, ResumenAnalisis


class RepositorioMemoria:
    """Almacena los análisis del proceso en ejecución."""

    def __init__(self) -> None:
        self._analisis: dict[str, AnalisisGuardado] = {}
        self._usuarios: dict[str, Usuario] = {}
        self._claves_usuarios: dict[str, str] = {}
        self._auditoria: list[EventoAuditoria] = []
        self._perfiles_supervisor: dict[str, PerfilSupervisor] = {}

    def preparar(self) -> None:
        """No hay esquema que crear."""

    def disponible(self) -> bool:
        return True

    def guardar(self, analisis: AnalisisGuardado) -> str:
        identificador = analisis.identificador
        if not identificador and analisis.numero_proceso:
            identificador = next(
                (
                    clave
                    for clave, guardado in self._analisis.items()
                    if guardado.numero_proceso == analisis.numero_proceso
                    and guardado.usuario_id == analisis.usuario_id
                ),
                "",
            )
        if not identificador:
            identificador = str(uuid.uuid4())

        ahora = datetime.now(timezone.utc)
        anterior = self._analisis.get(identificador)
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
        return len(self._analisis)

    def listar(
        self, limite: int = 50, usuario_id: str | None = None
    ) -> tuple[ResumenAnalisis, ...]:
        valores = (
            [a for a in self._analisis.values() if a.usuario_id == usuario_id]
            if usuario_id is not None
            else list(self._analisis.values())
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
