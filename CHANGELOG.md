# Changelog

Todos los cambios relevantes de este proyecto se documentan aquí. El formato sigue
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto usa
[Semantic Versioning](https://semver.org/lang/es/). La política de versionado está en `AGENTS.md`.

## [Sin publicar]

## [1.5.1] - 2026-12-27

### Corregido
- El briefing ya acepta la fuente Antigravity (agy): `GET /api/briefing?source=agy` devolvía 400 "Fuente desconocida". Su coste cuenta también en la vista de todas las fuentes.

## [1.5.0] - 2026-12-26

### Añadido
- Nueva fuente: Antigravity CLI (agy). Muestra tokens de entrada, salida y caché por proyecto, y coste estimado con las tarifas oficiales de Gemini para los modelos conocidos.
- Tarifas de Gemini (Helium, Hydrogen, Neon, Carbon) en la tabla de precios, para estimar el coste de Antigravity CLI.

### Corregido
- El impacto de una recomendación de patrón se mide por sesiones: qué parte de las sesiones del periodo repite el patrón. Antes se medían los tokens de sesión completa, así que una sesión larga con un prompt suelto inflaba el impacto.
- Las descripciones que redacta el LLM ya no citan cifras de sesiones, días o tokens (esas se muestran aparte y envejecían). Las frases que las citan se descartan al recibir la respuesta.
- El LLM ya no asume ramas ni herramientas concretas que no aparecen en los prompts, y no añade líneas `Co-Authored-By` a los commits de sus borradores.
- Las señales de concentración de coste usan histéresis: aparecen al superar el 75 % del gasto del mes y solo se resuelven al bajar del 65 %, para que no oscilen de un día para otro.
- Los tokens de una señal de concentración son los de ese proyecto, no los de toda la fuente.
- Las recomendaciones ya no guardan ni envían al LLM hosts de nube con la IP en el nombre (`ip-10-…`) ni el prompt de shell `[usuario@host`. Se limpian también las evidencias ya guardadas.
- La alerta de pico de coste solo aparece mientras el día cae en los últimos 7 días, y las alertas aplicadas se resuelven cuando dejan de dispararse.
- La sincronización diaria de precios espera a que haya resolución DNS antes de consultar la página oficial. Antes fallaba al arrancar o despertar el equipo, cuando la red aún no estaba lista.
- El coste de `gpt-5.5` estaba a la mitad de la tarifa oficial. Corregido a 5 / 30 USD por millón (entrada / salida). Se añade `gpt-5.6-terra`, que usa Codex y antes no tenía tarifa.

## [1.4.0] - 2026-11-30

### Añadido
- Sincronización diaria de precios con la página oficial de Anthropic (06:30). Si Anthropic publica un modelo nuevo, se añade solo a la tabla de precios; si cambia una tarifa, se actualiza. Si la página no se puede leer o un precio cambia de forma no plausible, no se toca nada. Se puede lanzar a mano con `python3 -m collectors.sync_pricing --online` (vista previa) o con `--write` (aplicar).
- La tabla de precios admite tarifa de prompts largos: Claude Haiku 5.5 cobra más por encima de 100.000 tokens de prompt. La migración añade columnas nuevas a `history.db` sin tocar los datos existentes.

### Cambiado
- Precios de Claude actualizados a la tarifa oficial: Opus 5, Sonnet 5 y Fable 5. Se añaden Haiku 5.5, Sonnet 5.5 y Opus 5.5, que antes no tenían precio y sumaban coste cero.

### Corregido
- El coste de Claude Haiku 5.5 se calculaba como cero, así que los meses con ese modelo mostraban un gasto API muy bajo y el veredicto suscripción frente a API salía mal.
- Un modelo cuyo nombre contiene otro nombre con precio (p. ej. `claude-sonnet-5-5` frente a `claude-sonnet-5`) usa ahora el precio de la coincidencia más específica.

## [1.3.0] - 2026-11-20

### Añadido
- Varias cuentas de suscripción de Claude Code: cada cuenta tiene su costo mensual, su fecha de inicio y su propio veredicto suscripción frente a API. Se configuran en Ajustes, en "Cuentas de suscripción", con rutas absolutas y una única cuenta por defecto; una configuración inválida se rechaza sin escribir nada.
- El Inicio, Proyectos y Sesiones permiten elegir una cuenta concreta; "Claude Code (todas)" suma todas las cuentas y el histórico guarda cada una por separado.
- La cuenta por defecto no se puede cambiar una vez guardada (ni su ubicación), para no mezclar su histórico con el de otra cuenta. Ajustes y Recomendaciones usan el plan de la cuenta por defecto, y ROI muestra solo esa cuenta.
- El motor de recomendaciones puede usar modelos de OpenRouter a través de Hermes. Por defecto usa Claude Haiku 5.5 y DeepSeek V4 Flash como respaldo; cada llamada tiene un tope de 0,05 USD.

### Corregido
- El briefing espera a que el servidor libere la base de datos en vez de fallar cuando ambos escriben a la vez.
- Si el servidor no responde en 15 segundos, la interfaz muestra un error en vez de quedarse en blanco.
- Las recomendaciones dejan de salir de mensajes internos de la herramienta (marcadores entre corchetes, interrupciones y órdenes automáticas de condensado) y de los secretos con prefijo `Bearer`.
- El motor no propone avisos de costo sin importancia: un pico de menos de 1 $ o "un proyecto concentra el 100 %" cuando solo hay uno.
- Las recomendaciones no salen de una URL pegada ni de un secreto redactado: un prompt sin texto útil no entra al clustering.
- Con una respuesta válida del LLM, un grupo sin recomendación ya no se rellena con el texto crudo del cluster.
- El motor ya no se lee a sí mismo: los prompts que envía a Hermes no cuentan como uso del usuario.
- El motor analiza los últimos 90 días de prompts en vez de 30.

## [1.2.0] - 2026-10-01

### Añadido
- `install.sh` ahora lo hace todo: compila el frontend si falta o está desactualizado, recarga systemd, activa los timers y el servidor (y lo reinicia para cargar la versión nueva). Nuevas opciones `-y`/`--yes` (instala el servidor sin preguntar) y `--sin-activar` (solo genera las unidades).

## [1.1.0] - 2026-10-01

### Añadido
- Vista Oficina (`/oficina`): cada sesión reciente es un personaje pixel-art que se sienta a trabajar, lee, ejecuta comandos o espera según lo que hace en ese momento.
- Actividad en vivo de Claude Code, OpenCode y Hermes: nuevo endpoint `GET /api/activity` y evento `activity` en `/api/stream` (estado por sesión: pensando, usando una herramienta, esperando o en pausa; sin textos ni argumentos).

### Corregido
- Las fechas de las sesiones de OpenCode: la última actividad es la real (antes mostraba el inicio de la sesión) y las duraciones se calculan bien.

## [1.0.0] - 2026-09-29

Primera versión estable.

### Añadido
- Colectores aislados para Claude Code, Codex, OpenCode, Hermes Agent y OpenRouter. Una fuente ausente se omite sin romper el dashboard.
- `history.db` (SQLite) con rollups diarios que conservan el histórico más allá de la retención de cada proveedor, y la tabla de precios gestionada con `collectors/sync_pricing.py`.
- CLI `main.py` con tabla combinada, `--json`, `--html` y `--briefing`.
- `server.py` con API en vivo y SSE, y el frontend (Vite, React, TypeScript, shadcn/ui) con las vistas Inicio, Actividad, Gasto y ROI, Proyectos, Recomendaciones y Configuración.
- Motor de recomendaciones: lectura y redacción local de prompts, clustering, LLM opcional (Hermes free o `claude -p`) con heurística de respaldo, señales de costo y timer diario de systemd.
- Raíces de cliente configurables (modos `cliente` y `plano`) y onboarding en `/bienvenida`.

[Sin publicar]: https://github.com/jruedadev/ai-monitor/compare/v1.5.1...HEAD
[1.5.1]: https://github.com/jruedadev/ai-monitor/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/jruedadev/ai-monitor/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/jruedadev/ai-monitor/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/jruedadev/ai-monitor/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/jruedadev/ai-monitor/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/jruedadev/ai-monitor/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/jruedadev/ai-monitor/releases/tag/v1.0.0
