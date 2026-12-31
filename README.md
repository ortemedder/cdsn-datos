# cdsn-datos
«Estado de Caballeros de Sion en el BGS, para el Panel Elite»

`anarquicos.json`: sistemas anárquicos a ≤30 ly de los que controla CDSN. Lo calcula `tools/anarquicos.py` (EDSM) una vez al día con GitHub Actions (`.github/workflows/anarquicos.yml`).

`overlaps.txt`: overlaps de hotspots de minería (Platino, Painita, LTD; de edtools.cc), fijo, una línea `mineral | sistema | anillo | quién`. El script diario les pone coordenadas y guarda en `anarquicos.json` los que hay a ≤20 ly de cada sistema de CDSN (resistencia de la web).

## Parte del día (IA)
`tools/cronica.py` + `.github/workflows/cronica.yml` (arranca cada vez que el escucha sube `faccion.json`; el script decide si toca). Con «envio» T sale un parte 2 h después de cada tick (AM si es antes de las 15:00, PM si no), un AM de respaldo a las 08:00 si no hubo parte en 20 h y un SITREP FLASH si hay algo muy grave en un bastión. Espera en el mismo trabajo a que llegue; si llega roto o perdido lo pide otra vez, una sola. Prepara los datos «todo, pero limpio» (tablas, #N sistemas, @N facciones, tope en `cronica_config.json`), envía un lote a la Batch API de Claude cuando toca y guarda el parte en `cronica_ia.json`; la web lo publica al llegar o a la hora de `publicar`. Los ajustes están explicados en `cronica_config.json` («_ayuda»). Necesita el secreto `ANTHROPIC_API_KEY`. A mano: Actions > cronica > Run workflow (contar = medir tokens gratis, forzar = enviar ya, especial = SITREP ESPECIAL).

## Alertas
`tools/alertas.py` + `.github/workflows/alertas.yml`: calcula `alertas.json` (lo leen la web, el radar y el parte) cada vez que cambia `faccion.json` o una lista a mano. En `operaciones.txt` y `ordenes.txt`, «hasta DD/MM» sin año es la fecha más cercana al día en que se escribe la línea; para más de 6 meses, poner el año (DD/MM/AAAA). Una operación sin fecha dura 7 días. El campo `eddn` dice cuántos mensajes de toda la red han llegado desde la subida anterior (`n`, en `min` minutos) y el último dato en que llegaban (`ult`).

## Histórico común
`tools/evolucion.py` (dentro de `alertas.yml`) apunta en `evolucion.json` un resumen por día (UTC): sistemas (`n`), controlados (`c`) y alertas (`a`, sin las expansiones leves que van juntas). Es la gráfica de la pestaña Evolución de la web, igual para todos. Los días del 25/11/2026 al 31/12/2026 se recuperaron del historial de git; antes de esa fecha el escucha aún estaba descubriendo los sistemas y la cuenta no vale. Las alertas empiezan el 27/11/2026.

## Radar de la pantalla
`tools/radar.py` (dentro de `alertas.yml`) escribe `radar.txt`, un resumen de unos 70 KB para el radar ESP32 (repo `radar-cdsn`, v3.9 o posterior): todos los sistemas con las alertas de `alertas.json`, los que hay que visitar, los cambios desde el último tick, el titular del SITREP y la señal de la sonda. El formato está explicado al principio del script. En `radar_config.json` se cambian las horas de pantalla en negro sin instalar nada en el radar.

## Cuaderno de campo y excursión de la semana
`tools/codice.py` suma en `codice.json` los hallazgos del códice que trae `faccion.json` (que solo guarda los 30 últimos). Va dentro de `alertas.yml`. La web los enseña en 🌿 Cuaderno de campo.

`excursiones.txt`: un lugar por semana para 🔭 La excursión de la semana, escrito a mano. El formato está explicado al principio del archivo.
