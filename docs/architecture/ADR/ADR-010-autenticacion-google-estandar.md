# ADR-010: Autenticación estándar con Google OAuth 2.0 + PKCE y vinculación segura

- **Estado:** Aceptada
- **Fecha:** 2026-12-06
- **Ámbito:** `_projects/Supervision de contratos` (referencia para el estándar transversal en `_core/DEVBRAIN_GOOGLE_AUTH_STANDARD.md`)

## Contexto

Los usuarios de las aplicaciones del ecosistema (incluida **Supervisión de contratos CGAO**) necesitan crear su cuenta e iniciar sesión con el menor número posible de pasos y sin tener que recordar contraseñas nuevas. El proyecto ya contaba con un adaptador básico de Google OAuth 2.0 (`app/adaptadores/autenticacion_google.py`) y rutas `/api/auth/google/*`, pero presentaba tres brechas frente a una experiencia fluida y reutilizable:

1. El botón de Google aparecía como una acción secundaria dentro de la pestaña de inicio de sesión, sin explicar que también crea automáticamente la cuenta en el primer acceso.
2. Si un usuario había creado primero una cuenta local (correo y contraseña) y luego intentaba ingresar con Google usando el mismo correo verificado, el repositorio insertaba un registro duplicado en lugar de vincular su identidad y conservar sus expedientes, rol y aceptación de Ley 1581.
3. Si el usuario cancelaba en la pantalla de Google (`error=access_denied`) o ocurría un conflicto de identidad, el callback devolvía JSON `400` en crudo en lugar de regresarlo a la interfaz con un aviso claro.

## Decisión

Se adopta la siguiente arquitectura como estándar para **Supervisión de contratos** y referencia para todas las aplicaciones de DevBrain:

1. **Google OAuth 2.0 + PKCE (S256) directo en cada aplicación:** No se despliega un servidor SSO intermedio. Cada aplicación maneja su propio flujo Authorization Code + PKCE hacia Google (`openid email` — solicitando únicamente el correo verificado, sin `profile` ni foto) y emite su propia cookie de sesión firmada (`HMAC-SHA256`, `HttpOnly`, `SameSite=Lax`, `Secure` bajo HTTPS). La `redirect_uri` se autoderiva desde Coolify/Traefik (`X-Forwarded-Proto` + `Host` / `SUPERVISION_URL_PUBLICA`), por lo que en Coolify solo hace falta configurar `CLIENT_ID`, `CLIENT_SECRET` y el correo administrador.
2. **Un proyecto en Google Cloud con un Cliente OAuth por aplicación:** Se mantiene una única pantalla de consentimiento en Google Cloud Console y se crea un par `Client ID` / `Client Secret` separado por cada aplicación, aislando secretos y URLs de redirección (`Redirect URIs`).
3. **Google como protagonista en un clic + respaldo local:** En el modal de acceso (`#modal-acceso`), el botón **«Continuar con Google»** se ubica arriba como vía principal tanto para crear cuenta nueva como para iniciar sesión. Debajo de un divisor (`o usa tu correo`) permanecen las pestañas locales como respaldo para entornos sin configuración Google o sin conectividad.
4. **Acceso abierto y asignación sencilla de administrador (`ADMIN_EMAIL`):** No se impone filtro de dominio en código; cualquier cuenta Google con `email_verified = true` crea su cuenta automáticamente con rol base `supervisor`. Si su correo figura en `ADMIN_EMAIL` (o en `SUPERVISION_CORREOS_COORDINACION`, separados por coma), recibe automáticamente el rol de administración (`coordinacion`) **solo al entrar con Google**, que es quien verifica que el correo le pertenece. El registro y el ingreso con contraseña no consultan la lista (cambio del 2026-12-23): una cuenta local nace como `supervisor` y otra persona de coordinación puede ascenderla desde el panel de usuarios. La lista no degrada a los administradores promovidos desde el panel de usuarios.
5. **Vinculación automática segura por correo verificado:**
   - En `registrar_o_actualizar_usuario` (SQLite, PostgreSQL y Memoria), primero se busca por `google_sub`.
   - Si no existe por `google_sub`, se busca por `lower(correo)`. Si existe una cuenta local (`google_sub` con prefijo `local:`), se vincula automáticamente asignando el `google_sub` real, actualizando `origen = 'google'` y conservando `id`, nombre previo (si ya tenía), rol (`coordinacion` nunca se degrada), aceptación de política Ley 1581 y expedientes.
   - Al vincular se borra la contraseña local y dejan de valer las sesiones abiertas con ella (la cookie firmada lleva el origen de la cuenta). Así, quien haya registrado antes un correo ajeno pierde la entrada cuando llega su dueño. Desde ese momento la cuenta solo entra con Google.
   - Si el correo ya pertenece a otro `google_sub` real distinto, se rechaza la operación con error y el callback redirige a `/?auth_error=cuenta_conflicto`.
   - Toda vinculación automática deja registro inalterable en `registro_auditoria` con `accion = "vincular_google"` seguido de `inicio_sesion`.
6. **Manejo amigable de cancelaciones y errores OAuth:** Ante `error` enviado por Google (`access_denied`, etc.) o conflicto de cuenta, `/api/auth/google/callback` limpia la cookie efímera `supervision_oauth_estado` y redirige con `302` a `/?auth_error=...`. El frontend lee el parámetro, limpia la URL con `history.replaceState` y muestra el aviso dentro del modal. (La validación estricta de `state` anti-CSRF y presencia de `code` sigue devolviendo `HTTP 400`).

## Guía paso a paso: Google Cloud Console y Coolify

### 1. Configurar el proyecto base en Google Cloud Console (una sola vez)
1. Ingresa a [Google Cloud Console](https://console.cloud.google.com/) y crea (o selecciona) el proyecto unificado para tus aplicaciones (por ejemplo, `DevBrain-Auth-Apps`).
2. Ve a **Google Auth Platform → Branding / OAuth consent screen**:
   - Tipo de usuario: **External** (para permitir cualquier cuenta Google con correo verificado).
   - Nombre de la aplicación / soporte / correo de contacto.
   - Scopes mínimos obligatorios: `openid` y `email` (no solicites `profile` ni scopes sensibles/restringidos).
   - Publica la app en **Production** (en modo *Testing*, solo entran correos agregados manualmente a *Test users* y los tokens de prueba expiran rápido).

### 2. Crear el Cliente OAuth de esta aplicación
1. En **Google Auth Platform → Clients → Create Client**:
   - Tipo de aplicación: **Web application**.
   - Nombre: `Supervision de contratos CGAO`.
2. En **Authorized redirect URIs**, registra exactamente:
   - Desarrollo local Windows: `http://127.0.0.1:8065/api/auth/google/callback` (y `http://localhost:8065/api/auth/google/callback` si abres el navegador con `localhost`).
   - Producción en VPS/Coolify: `https://<tu-dominio>/api/auth/google/callback`.
3. Copia el `Client ID` y el `Client Secret` generados.

### 3. Configurar variables de entorno (nunca en Git)
En local (`.env` ignorado por Git o Windows Credential Manager):
```env
SUPERVISION_AUTH_OBLIGATORIA=false
SUPERVISION_COOKIE_SEGURA=false
SUPERVISION_SESION_SECRETO=<cadena-aleatoria-larga>
SUPERVISION_GOOGLE_CLIENT_ID=<tu-client-id>.apps.googleusercontent.com
SUPERVISION_GOOGLE_CLIENT_SECRET=<tu-client-secret>
SUPERVISION_GOOGLE_REDIRECT_URI=http://127.0.0.1:8065/api/auth/google/callback
```

En producción (Coolify → **Environment Variables** del servicio), configuración mínima recomendada:
```env
SUPERVISION_AUTH_OBLIGATORIA=true
SUPERVISION_COOKIE_SEGURA=true
SUPERVISION_SESION_SECRETO=<secreto-criptografico-64-caracteres>
SUPERVISION_GOOGLE_CLIENT_ID=<tu-client-id>.apps.googleusercontent.com
SUPERVISION_GOOGLE_CLIENT_SECRET=<tu-client-secret>
ADMIN_EMAIL=<correo-admin@gmail.com>
```

> **Autoderivación detrás de Coolify/Traefik:** La aplicación lee automáticamente `X-Forwarded-Proto` y `X-Forwarded-Host`/`Host` para construir `https://<tu-dominio>/api/auth/google/callback` sin obligarte a escribir `SUPERVISION_URL_PUBLICA` ni `SUPERVISION_GOOGLE_REDIRECT_URI` (aunque ambas siguen disponibles si deseas fijarlas manualmente).

### 4. Pruebas locales rápidas por roles (`SUPERVISION_DEV_AUTH`)

Para probar los distintos roles y el aislamiento entre usuarios en tu PC sin vincular una cuenta de Google, activa en `.env` local (nunca en Coolify):

```env
SUPERVISION_AUTH_OBLIGATORIA=true
SUPERVISION_COOKIE_SEGURA=false
SUPERVISION_DEV_AUTH=true
```

Esto habilita el selector rápido en la barra superior (`Modo local`) y dentro del modal de acceso para cambiar en un clic entre **Supervisor A**, **Supervisor B** y **Coordinación**, emitiendo cookies de sesión reales contra `POST /api/auth/dev/ingresar`.

Por seguridad, la configuración aplica **cuádruple candado + fail-fast**:
1. Apagado por defecto (`SUPERVISION_DEV_AUTH=false`).
2. Si `SUPERVISION_DEV_AUTH=true` coincide con `SUPERVISION_COOKIE_SEGURA=true`, `SUPERVISION_URL_PUBLICA` externa/`https://`, `COOLIFY_APP_ID`, entorno de producción o `/.dockerenv`, el servidor falla al arrancar (`RuntimeError`).
3. El endpoint exige origen loopback (`127.0.0.1`/`::1`/`localhost`) sin `X-Forwarded-For` externo; en otro caso responde `404`.
4. `docker-compose.yml` fija explícitamente `SUPERVISION_DEV_AUTH: "false"`.

## Consecuencias

- **A favor:**
  - Registro e inicio de sesión en un solo clic sin contraseñas nuevas que recordar.
  - Migración transparente de usuarios locales hacia Google sin pérdida de expedientes ni permisos.
  - Cero infraestructura adicional de identidad (sin servidores SSO que mantener o actualizar).
  - Contrato replicable en cualquier aplicación Python o Node.js del ecosistema siguiendo `_core/DEVBRAIN_GOOGLE_AUTH_STANDARD.md`.
- **En contra:**
  - Cada nueva aplicación requiere crear su propio Cliente OAuth en el proyecto de Google Cloud y registrar sus `Redirect URIs`.
  - Si el usuario cambia su correo principal en su cuenta de Google Workspace, su identidad se sigue reconociendo por `google_sub` (estable), pero el correo mostrado se actualiza al último devuelto por Google.
