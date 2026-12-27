# Fuente Antigravity CLI (`agy`)

- **Fecha:** 2026-12-26
- **Versión objetivo:** 1.5.0 (MINOR) — desde 1.4.0
- **Estado:** aprobado; plan en `docs/superpowers/plans/2026-12-26-agy-fuente.md`
- **Contexto:** el autor usa la CLI de Antigravity (`agy` 1.6.4) con su cuenta de Google. Hoy ai-monitor no ve su uso. La CLI deja los datos de cada conversación en disco, así que el uso puede leerse en local, igual que Claude Code, Codex o Hermes. Antes se descartó Antigravity porque no había rastro local; ese supuesto ya no se cumple.

## 1. Objetivo y criterios de éxito

Añadir `agy` como fuente de uso, con el mismo contrato que el resto de colectores de proyecto: tokens de entrada, salida y caché por proyecto, sesiones y días, visibles en el dashboard y en el histórico.

Criterios de éxito:
1. Con el histórico de `agy` de esta máquina, `collect()` devuelve un proyecto por directorio de trabajo, con `input`, `output` y `cache_read` iguales a la suma de los `PLANNER_RESPONSE` de sus conversaciones.
2. Los totales de `output` cuadran con los campos de `gen_metadata` que se usaron para validar el mapeo (ver §4.2) en todas las conversaciones verificadas.
3. `cost` se calcula con las tarifas oficiales de §4.4 para los modelos que tienen tarifa. Un paso con modelo sin tarifa (sufijo `tiered`, Argon u otro desconocido) suma 0 y marca `cost_incomplete = true` en su proyecto. No se inventa ningún precio.
4. Si `~/.gemini/antigravity-cli/` no existe, o falta una tabla, o un archivo está corrupto, el colector devuelve `{}` y el resto del dashboard no cambia.
5. Ningún dato de conversación (texto de prompts, respuestas, argumentos de herramientas) sale del colector ni se guarda en `history.db`.

## 2. Principios de diseño

- **Mismo contrato que los demás colectores.** `collect(...) -> dict[str, dict]` indexado por la ruta real del proyecto, con la forma de `collectors/codex.py`. `main.combine_projects()` no necesita lógica específica.
- **Fuente primaria: `transcript.jsonl`.** Cada conversación tiene `brain/<id>/.system_generated/logs/transcript.jsonl`, con una fila `type == "PLANNER_RESPONSE"` por llamada al modelo y los tokens ya en JSON (`input_tokens`, `cache_read_tokens`, `output_tokens`, `model`, `created_at`). No se decodifican los blobs protobuf de `conversations/<id>.db`.
- **Proyecto desde `conversation_summaries.db`.** La columna `workspace_uris` (JSON, por ejemplo `["file:///home/.../proyecto"]`) da el directorio. Si falta, se usa el campo `workspace` de la última línea de `history.jsonl` para ese `conversationId`. Si tampoco existe, el proyecto es `unknown`.
- **Solo lectura.** Todas las bases se abren con `sqlite3.connect("file:<ruta>?mode=ro", uri=True)`. `agy` mantiene WAL y sesiones activas; el colector no debe escribir ni crear nada.
- **Coste por tarifa oficial.** `agy` no guarda precio. Las tarifas de §4.4 son las de los mismos identificadores de API que usa `agy` (`gemini-helium`, `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon`), tomadas de la página oficial de precios. El colector calcula el coste con `pricing.cost_of` tras normalizar el modelo (§4.4). Lo que no tiene tarifa queda con `cost_incomplete`, igual que en Codex.

## 3. Enfoques considerados

| Enfoque | Pros | Contras | Decisión |
|---|---|---|---|
| Decodificar `gen_metadata` y `steps` (protobuf) | Funciona aunque falte el transcript | Campos sin esquema oficial; validado solo por pruebas controladas; frágil ante cambios de versión | Descartado como fuente primaria. Queda como plan B si `transcript.jsonl` desaparece |
| Leer `transcript.jsonl` y `conversation_summaries.db` | JSON legible; tokens por paso; proyecto explícito | Formato interno de `agy`; puede cambiar | **Elegido.** Se toleran claves ausentes y líneas corruptas |
| Usar `agy usage` | Oficial | Solo da cuota semanal de Gemini (97% restante en la prueba), no tokens por conversación | Descartado |

## 4. Modelo de datos

### 4.1 Fuentes en disco (solo lectura)

| Fuente | Qué aporta |
|---|---|
| `brain/<id>/.system_generated/logs/transcript.jsonl` | Tokens por paso: `input_tokens`, `cache_read_tokens`, `output_tokens`, `model`, `created_at` |
| `conversation_summaries.db`, tabla `conversation_summaries` | `conversation_id`, `title`, `workspace_uris`, `parent_conversation_id`, `status`, `step_count` |
| `history.jsonl` | `workspace` y `timestamp` por prompt, con `conversationId`. Solo como respaldo del proyecto |

### 4.2 Validación del mapeo

El mapeo de `transcript.jsonl` se comprobó contra los blobs protobuf de `conversations/<id>.db` (campo `f1.f4` de `gen_metadata`):

- Las 20 filas `PLANNER_RESPONSE` de las conversaciones de esta máquina coinciden con `f2` (entrada) y `f3` (salida) del paso correspondiente: 20 de 20.
- En los 14 pasos con `f9` y `f10`, `f3 == f9 + f10`.
- Una fila de ejemplo (`input 5289`, `cache_read 11794`, `output 290`) coincide con `f2`, `f5` y `f3`. Esto confirma que `f5` es caché de lectura.

La validación es sobre esta máquina. El test de aceptación del plan debe repetirla con un fixture de `transcript.jsonl` (ver §11).

### 4.3 Salida del colector

Cada proyecto sigue la forma común:

```python
{
    "input": int,          # suma de input_tokens
    "output": int,         # suma de output_tokens
    "cache_read": int,     # suma de cache_read_tokens
    "cache_write": 0,      # agy no reporta escritura de caché
    "total_tokens": int,   # input + output + cache_read + cache_write (igual que claude_code, opencode y hermes)
    "cost": float,         # suma de pasos con tarifa (§4.4), redondeada a 4 decimales como codex
    "cost_incomplete": bool,  # True si algún paso no tiene tarifa
    "messages": int,       # filas PLANNER_RESPONSE
    "session_count": int,  # conversaciones con al menos una fila
    "by_day": {"YYYY-MM-DD": {"tokens": int, "cost": float}},
    "sessions_detail": [
        {"session_id", "tokens", "cost", "title", "first_ts", "last_ts", "cwd", "date"}
    ],
}
```

- `created_at` ya viene en ISO 8601 UTC (`2026-12-27T00:56:27Z`). `date` y `by_day` usan la parte de fecha en UTC.
- `title` viene de `conversation_summaries.title` y puede estar vacío.
- Los modelos se guardan solo como dato interno para contar por modelo si hace falta; no cambian el contrato.

### 4.4 Tarifas (USD por millón de tokens)

Tarifas estándar de la página oficial de precios de la API de Gemini (`https://aistudio.google.com/docs/pricing`), consultada el 2026-12-26. Cada sección de la página tiene su propio identificador de API:

| id de API (`pricing.py`) | Entrada | Salida (incluye thinking) | Cache de lectura |
|---|---|---|---|
| `gemini-helium` | 1.50 | 7.50 | 0.075 |
| `gemini-4-hydrogen` | 1.50 | 7.50 | 0.075 |
| `gemini-4-neon` | 3.00 | 15.00 | 0.15 |
| `gemini-4-carbon` | 4.00 | 20.00 | 0.20 |

- **Fuera de alcance:** tarifas Flex/Batch y Priority de la misma página, y la tarifa por encima de 200K tokens de entrada (no comprobada). `cache_write` no tiene tarifa para estos ids en la página leída; `agy` no reporta escritura de caché, así que no afecta.
- **Normalización del modelo:** el id de `transcript.jsonl` lleva el nivel de esfuerzo pegado (`gemini-helium-medium`, `gemini-4-neon-xhigh`). Antes de consultar la tarifa se quita el sufijo `-low`, `-medium`, `-high` o `-xhigh`. El nivel no cambia la tarifa por token: el razonamiento se cobra como salida, a la misma tarifa (documentación de `agy`, `models.md`).
- **Sin tarifa:** cualquier id que sobreviva a la normalización y no esté en la tabla (incluidos los `-tiered-*`, cuyo significado no está verificado, y `gemini-4-argon`, sin precio público) suma 0 y marca `cost_incomplete`.
- **Carga:** las cuatro filas se añaden a `_DEFAULT_SNAPSHOT` de `pricing.py` y se aplican a la tabla `pricing` de `history.db` con `python3 -m collectors.sync_pricing --write`. No se editan filas a mano.
- **Vigencia:** tarifas fechadas el 2026-12-26. No se ha encontrado fecha de cambio para estos cuatro ids. Revisar antes de 2027.

## 5. Backend

### 5.1 Recolección (`main.py`)

- Nuevo `collectors/agy.py` con `collect(base_dir=None, db_path=None) -> dict`. `base_dir` por defecto es `~/.gemini/antigravity-cli`. `db_path` se pasa a `pricing.cost_of` (tabla `pricing` de `history.db`), como en `codex.py`.
- `main.collect_all()` añade `sources["agy"] = agy.collect()`.
- `PROJECT_SOURCES` gana `"agy"`, para que entre en la vista combinada por proyecto.

### 5.2 Histórico (`history.py`)

- `record_snapshot` añade `"agy"` a `source_names`. Las filas nuevas usan `source = "agy"`. No hay cambio de esquema.

### 5.3 Briefing y cuentas

- `agy` se trata como fuente sin cuentas adicionales en esta versión. No entra en `accounts.py` ni en el veredicto suscripción/API: ese veredicto es por cuenta y esta versión no añade cuentas de `agy`.
- `briefing.py` no cambia; la fuente aparece en el briefing solo si ya tiene filas en `history.db`.

### 5.4 Degradación

- Si falta `base_dir`, devuelve `{}`.
- Si `conversation_summaries.db` no se puede abrir, usa solo `transcript.jsonl` y `unknown` como proyecto.
- Línea JSON corrupta o sin `type`: se salta.
- Fila `PLANNER_RESPONSE` sin `input_tokens` o `output_tokens`: se salta y no cuenta en `messages`.
- Nunca propaga `sqlite3.Error` ni `OSError`.

### 5.5 Frontend

`agy` debe aparecer como pestaña de fuente con su nombre, sin cambios en el resto de vistas. Requisitos concretos:
- Identidad visual en `frontend/src/lib/sources.ts`: un color nuevo `--viz-*` (no existe `--viz-green`; los cinco existentes ya están asignados) definido en los tres bloques de `frontend/src/index.css` (modo claro, modo oscuro y `@theme`), y un icono de `lucide-react` distinto de `Sparkles`, que usa Claude Code.
- Etiqueta de pestaña en `dashboard/template.py` (`TAB_LABELS`), para que `main.py --html` muestre "Antigravity" y no la clave cruda.
- Las listas de fuentes de los demás módulos del frontend se detallan en el plan.

## 6. Impacto de versión

- **Partes de la API pública (`AGENTS.md`):**
  - *HTTP:* las respuestas de `/api/usage` y `/api/history` ganan una clave `agy` (adición). Las demás fuentes no cambian de forma.
  - *Datos persistidos:* `history.db` no cambia de esquema. Aparece un nuevo valor de `source` (`agy`). Las filas existentes no se tocan.
  - *Configuración e instalación:* ninguna. No se necesita variable de entorno ni archivo nuevo.
  - *CLI y URLs:* sin cambios. `main.py --json` incluye `agy` como fuente nueva.
- **Incremento: MINOR.** Es funcionalidad nueva y compatible hacia atrás: un usuario sin `agy` no ve diferencias.
- **No es PATCH:** añade una fuente y una clave nueva en la salida.
- **No es MAJOR:** no se borra ni reinterpreta ningún dato.
- **Changelog:** `### Añadido` bajo `[Sin publicar]`, escrito para el usuario: "Nueva fuente: Antigravity CLI (`agy`). Muestra tokens de entrada, salida y caché por proyecto, y coste estimado con las tarifas oficiales de Gemini para los modelos conocidos."

## 7. Frontend

Ver §5.5. Ningún componente nuevo: solo la entrada de la fuente en los lugares donde ya aparecen `codex`, `opencode` y `hermes`. Se confirma con un inventario de esos lugares en el plan.

## 8. No objetivos

- Tarifas Flex/Batch, Priority y por encima de 200K tokens (§4.4).
- Verificar el significado de los ids `-tiered-*` y la disponibilidad de Argon. Hasta entonces suman 0 con `cost_incomplete`.
- Cuentas múltiples de `agy` (`accounts.py`). Se deja para una spec posterior.
- Detección en vivo (`live/agy.py`) y prompts para recomendaciones (`recommend/prompts/agy.py`). Son specs separadas y dependen de esta.
- Decodificación de `conversations/<id>.db`. Solo se mantiene como plan B documentado.
- Subagentes como sesiones separadas. Se cuentan como conversaciones normales, con `parent_conversation_id` solo en `sessions_detail` si el plan lo decide.

## 9. Anti-objetivos

- No escribir en `~/.gemini/antigravity-cli/` ni en ninguna base de `agy`.
- No asignar a `agy` precios de modelos de otro proveedor ni de un modelo público con nombre distinto. Solo se usan las tarifas de §4.4, que son las de los mismos ids de API que usa `agy`. Cualquier otra equivalencia requiere enmendar esta spec.
- No guardar en `history.db` ni en logs el texto de prompts, respuestas, argumentos o salidas de herramientas.
- No llamar a `agy` desde el colector (ni `agy usage`, ni `agy conversations list`): el colector solo lee disco.

## 10. Restricciones

- Solo biblioteca estándar de Python (`sqlite3`, `json`, `os`, `datetime`).
- Ruta por `os.path.expanduser("~/.gemini/antigravity-cli")`, sin rutas del autor en el código (`CLAUDE.md`, portabilidad).
- `history.db` no se poda: el colector no añade lógica de borrado.
- El colector no toca `main.py` más allá de la línea de registro y la constante `PROJECT_SOURCES`.

## 11. Criterios de aceptación

1. `tests/test_agy.py` con fixtures sintéticos: conversación con dos filas `PLANNER_RESPONSE`, una sin `output_tokens`, una línea JSON corrupta; el proyecto sale con los totales correctos y la fila incompleta no cuenta.
2. Test de degradación: directorio inexistente → `{}`; `conversation_summaries.db` ilegible → proyecto `unknown` con los tokens intactos.
3. Test de solo lectura: la base se abre en `mode=ro` (se comprueba que un `INSERT` falla).
4. Validación manual con los datos reales de esta máquina: la suma de `output` por conversación coincide con la suma de `f3` de `gen_metadata` (método de §4.2) en las conversaciones de prueba.
5. `python3 -m unittest discover -s tests -v` pasa completo, incluido `tests/test_version.py` con `VERSION` y changelog en 1.5.0.
6. `main.py --json` contiene la clave `agy` y `history.db` registra `source = "agy"` tras una ejecución.
7. Tarifas: un paso con `gemini-helium-medium` (o `-xhigh`, etc.) se cobra con la tarifa de `gemini-helium`; un paso con `gemini-4-hydrogen-tiered-high` o `gemini-4-argon` suma 0 y marca `cost_incomplete`. Las cuatro filas de §4.4 existen en la tabla `pricing` tras `sync_pricing --write`.

## 12. Lo que queda para el constructor

- Decidir si las conversaciones de prueba creadas durante la investigación (con `workspace` en `scratchpad/agy-test`) se excluyen del colector o se borran de `agy` por el usuario. La spec no las excluye por nombre, para no meter lógica de prueba en el colector.
- Confirmar al escribir el plan el inventario de frontend (§5.5 y §7).
- Plan posterior en `docs/superpowers/plans/` con la versión 1.5.0 en su cabecera y la tarea final "Release v1.5.0".
