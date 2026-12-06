# Sistema de diseño — Supervisión de contratos CGAO

## Dirección visual: Brisa nórdica (descanso visual)

Interfaz sobria, luminosa y de alta legibilidad para sesiones prolongadas de lectura jurídica y financiera.

### Paleta de colores (tokens canónicos)

- **Fondo general:** `#f4f7f9` (`--fondo`)
- **Superficie de tarjetas y barra lateral:** `#ffffff` (`--superficie`)
- **Superficie alterna y encabezados secundarios:** `#eef3f6` (`--superficie-alterna`)
- **Bordes sutiles:** `#d3dee5` (`--borde`)
- **Texto principal:** `#1f2a33` (`--tinta`)
- **Texto secundario:** `#4d5d6b` (`--tinta-suave`)
- **Acento institucional frío:** `#1f6f8b` (`--acento`) y `#15536a` (`--acento-fuerte`)
- **Semántica de hallazgos y estado:**
  - Alta / alerta crítica: `#9b2c2c` sobre `#fdecec`
  - Media / advertencia: `#8a5a12` sobre `#fdf4e3`
  - Informativa / cumplida: `#2f6b4f` sobre `#ecf6f0`
  - Borrador sugerido: `#fff8d6` (amarillo suave) y aviso SIGA heredado en turquesa

## Arquitectura de disposición

- **Escritorio (`>= 64rem`):** marco de aplicación con **barra lateral izquierda fija y colapsable** (`aside.barra-lateral`) para marca, navegación por pasos (`Dashboard` y pasos `1` al `5`) y utilidades (`Sistema`, `Respaldos`, `Guía y ejemplos`), más **cabecera superior limpia** con píldora del contrato activo, buscador rápido y botón `+ Nuevo`.
- **Móvil y tableta (`< 64rem`):** la barra lateral funciona como cajón deslizable con velo de fondo y restauración de foco.

## Regla de ancho, composición y legibilidad (Regla 7.4)

- Toda prosa (`.prosa`, `p`, `li`, `dd`, `legend`, `caption`) ocupa el `100 %` del ancho interno disponible de su región (`inline-size: 100%`, `max-inline-size: 100%`, `min-inline-size: 0`).
- La justificación (`text-align: justify; text-align-last: start`) se activa mediante consultas de contenedor (`@container (min-inline-size: 40rem)`) según el ancho real de la región, nunca del ancho de pantalla.
- División silábica desactivada (`hyphens: none`), envoltura natural (`white-space: normal; word-break: normal`) y cero truncamiento de texto natural.
- Tablas amplias contenidas en `.tabla-contenedor` con desplazamiento horizontal propio.

## Contratos de estabilidad (Pruebas Tier 4)

- Todos los identificadores y atributos `data-vista-destino`, `data-bloque-tab` y `aria-*` cubiertos por las pruebas Playwright Tier 4 permanecen estables ante mejoras visuales.
